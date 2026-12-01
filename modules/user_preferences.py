"""第 6 周 F16：用户选片偏好管理。

设计说明与范围约定：
1. 选片状态按 ``media_id``（即 ``target_key = "media:<id>"``）全局唯一保存：
   - 既可用于原始照片组内选片，也可用于 AI 合成结果（``is_generated=1``）的收藏/保留/忽略；
   - 避免与第 4 周候选组（``similarity_groups``/``duplicate_groups``）和人工组（``photo_groups``）
     两套重叠的组 ID 命名空间冲突；
   - 独立于第 7 周 ``photo_group_items.disposition``，不越界修改第 7 周表结构。
2. 状态关系：
   - ``is_favorite``（收藏）为独立布尔开关，可与 ``keep`` / ``ignore`` / ``unset`` 同时存在；
   - ``selection_status``（选片状态）在 ``unset``、``keep``、``ignore`` 之间互斥；
   - 重复设置通过 ``target_key`` 幂等更新，不会不断插入重复行；
   - 当某张照片的所有人工偏好均恢复默认值时，删除该行以保持数据库与页面同步。
3. 安全边界：
   - 「忽略」仅作为选片状态标记，绝不自动删除、移动或改写原始文件；
   - 重新计算质量分（``quality_scorer`` / ``photo_quality``）不会覆盖这里的人工选择。
"""

from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path

from database import get_connection, init_database

SELECTION_UNSET = "unset"
SELECTION_KEEP = "keep"
SELECTION_IGNORE = "ignore"
VALID_SELECTION_STATUSES = (SELECTION_UNSET, SELECTION_KEEP, SELECTION_IGNORE)
SELECTION_LABELS = {
    SELECTION_UNSET: "未设置",
    SELECTION_KEEP: "保留",
    SELECTION_IGNORE: "忽略",
}

VALID_PREFERRED_ROLES = ("", "base", "face", "background", "reference")
ROLE_DISPLAY_LABELS = {
    "": "未指定",
    "base": "底图",
    "face": "人脸",
    "background": "背景",
    "reference": "其他参考",
}

GLOBAL_TARGET_KEY = "global:default"
VALID_SCORE_PRIORITIES = ("balanced", "sharpness", "exposure", "resolution")
SCORE_PRIORITY_LABELS = {
    "balanced": "综合技术分优先（默认）",
    "sharpness": "清晰度优先（展示排序）",
    "exposure": "曝光表现优先（展示排序）",
    "resolution": "分辨率优先（展示排序）",
}
DEFAULT_GLOBAL_PREFERENCES = {
    "score_priority": "balanced",
    "allow_multi_keep": True,
    "default_note": "",
}


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _media_key(media_id):
    return f"media:{int(media_id)}"


def _default_media_preference(media_id):
    return {
        "media_id": int(media_id),
        "is_favorite": False,
        "selection_status": SELECTION_UNSET,
        "preferred_role": "",
        "preference_note": "",
        "explicit_settings": {},
        "updated_at": None,
        "has_manual_choice": False,
    }


def _row_to_pref(row, media_id=None):
    if row is None:
        return _default_media_preference(media_id)
    try:
        explicit = json.loads(row["explicit_settings"] or "{}")
        if not isinstance(explicit, dict):
            explicit = {}
    except (TypeError, ValueError):
        explicit = {}

    is_favorite = bool(row["is_favorite"])
    status = row["selection_status"] or SELECTION_UNSET
    role = row["preferred_role"] or ""
    note = row["preference_note"] or ""
    has_manual = bool(is_favorite or status != SELECTION_UNSET or role or note or explicit)
    return {
        "media_id": int(row["media_id"]) if row["media_id"] is not None else media_id,
        "is_favorite": is_favorite,
        "selection_status": status,
        "preferred_role": role,
        "preference_note": note,
        "explicit_settings": explicit,
        "updated_at": row["updated_at"],
        "has_manual_choice": has_manual,
    }


def get_media_preference(media_id):
    """读取单张媒体的用户偏好，未设置时返回默认值。"""
    init_database()
    with closing(get_connection()) as conn:
        row = conn.execute(
            "SELECT * FROM user_preferences WHERE target_key = ?",
            (_media_key(media_id),),
        ).fetchone()
    return _row_to_pref(row, int(media_id))


def get_preferences_map(media_ids=None):
    """批量读取媒体偏好字典：{media_id: pref_dict}。"""
    init_database()
    with closing(get_connection()) as conn:
        if media_ids is None:
            rows = conn.execute(
                "SELECT * FROM user_preferences WHERE media_id IS NOT NULL"
            ).fetchall()
            return {int(row["media_id"]): _row_to_pref(row) for row in rows}

        ids = sorted({int(mid) for mid in media_ids})
        if not ids:
            return {}
        placeholders = ",".join("?" * len(ids))
        rows = conn.execute(
            f"SELECT * FROM user_preferences WHERE media_id IN ({placeholders})",
            ids,
        ).fetchall()
        found = {int(row["media_id"]): _row_to_pref(row) for row in rows}
        for mid in ids:
            found.setdefault(mid, _default_media_preference(mid))
        return found


def set_media_preference(
    media_id,
    *,
    is_favorite=None,
    selection_status=None,
    preferred_role=None,
    preference_note=None,
    explicit_settings=None,
):
    """设置或更新单张媒体的偏好（幂等 UPSERT，未传参数保持原值）。"""
    media_id = int(media_id)
    if selection_status is not None and selection_status not in VALID_SELECTION_STATUSES:
        raise ValueError(f"不支持的选片状态：{selection_status}")
    if preferred_role is not None and preferred_role not in VALID_PREFERRED_ROLES:
        raise ValueError(f"不支持的偏好角色：{preferred_role}")
    if explicit_settings is not None and not isinstance(explicit_settings, dict):
        raise ValueError("explicit_settings 必须是字典")

    init_database()
    key = _media_key(media_id)
    with closing(get_connection()) as conn, conn:
        exists = conn.execute("SELECT 1 FROM media WHERE id = ?", (media_id,)).fetchone()
        if exists is None:
            raise ValueError(f"媒体记录不存在（id={media_id}）")

        current_row = conn.execute(
            "SELECT * FROM user_preferences WHERE target_key = ?", (key,)
        ).fetchone()
        current = _row_to_pref(current_row, media_id)

        next_favorite = current["is_favorite"] if is_favorite is None else bool(is_favorite)
        next_status = current["selection_status"] if selection_status is None else selection_status
        next_role = current["preferred_role"] if preferred_role is None else preferred_role
        next_note = (
            current["preference_note"]
            if preference_note is None
            else str(preference_note).strip()
        )
        next_explicit = (
            current["explicit_settings"]
            if explicit_settings is None
            else explicit_settings
        )

        # 全为默认值时删除记录，避免残留空偏好行
        if (
            not next_favorite
            and next_status == SELECTION_UNSET
            and not next_role
            and not next_note
            and not next_explicit
        ):
            conn.execute("DELETE FROM user_preferences WHERE target_key = ?", (key,))
            return _default_media_preference(media_id)

        updated_at = _now_iso()
        conn.execute(
            """
            INSERT INTO user_preferences (
                target_key, media_id, is_favorite, selection_status,
                preferred_role, preference_note, explicit_settings, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(target_key) DO UPDATE SET
                media_id = excluded.media_id,
                is_favorite = excluded.is_favorite,
                selection_status = excluded.selection_status,
                preferred_role = excluded.preferred_role,
                preference_note = excluded.preference_note,
                explicit_settings = excluded.explicit_settings,
                updated_at = excluded.updated_at
            """,
            (
                key,
                media_id,
                int(next_favorite),
                next_status,
                next_role,
                next_note,
                json.dumps(next_explicit, ensure_ascii=False),
                updated_at,
            ),
        )
        saved = conn.execute(
            "SELECT * FROM user_preferences WHERE target_key = ?", (key,)
        ).fetchone()
    return _row_to_pref(saved, media_id)


def toggle_favorite(media_id):
    """切换收藏标记，不影响保留/忽略状态。"""
    current = get_media_preference(media_id)
    return set_media_preference(media_id, is_favorite=not current["is_favorite"])


def set_selection_status(media_id, status):
    """设置互斥选片状态（unset / keep / ignore），保留现有收藏标记。"""
    return set_media_preference(media_id, selection_status=status)


def clear_media_preference(media_id):
    """清除单张媒体的全部偏好设置。"""
    init_database()
    with closing(get_connection()) as conn, conn:
        deleted = conn.execute(
            "DELETE FROM user_preferences WHERE target_key = ?",
            (_media_key(media_id),),
        ).rowcount
    return deleted


def list_preferences(filter_mode="all"):
    """查询已设置偏好的媒体与关联信息。filter_mode: all / favorite / keep / ignore。"""
    init_database()
    clauses = ["up.media_id IS NOT NULL"]
    if filter_mode == "favorite":
        clauses.append("up.is_favorite = 1")
    elif filter_mode == "keep":
        clauses.append("up.selection_status = 'keep'")
    elif filter_mode == "ignore":
        clauses.append("up.selection_status = 'ignore'")
    elif filter_mode != "all":
        raise ValueError(f"不支持的筛选模式：{filter_mode}")

    with closing(get_connection()) as conn:
        has_thumbs = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='media_thumbnails'"
        ).fetchone() is not None
        thumb_join = "LEFT JOIN media_thumbnails mt ON mt.media_id = m.id" if has_thumbs else ""
        thumb_col = "mt.thumbnail_path" if has_thumbs else "NULL AS thumbnail_path"

        has_comps = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='ai_compositions'"
        ).fetchone() is not None
        has_groups = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='photo_groups'"
        ).fetchone() is not None
        comp_join = (
            "LEFT JOIN ai_compositions ac ON ac.composition_id = m.source_composition_id"
            if has_comps else ""
        )
        group_join = (
            "LEFT JOIN photo_groups pg ON pg.group_id = ac.group_id"
            if (has_comps and has_groups) else ""
        )
        comp_cols = (
            "ac.version_no AS composition_version_no, ac.status AS composition_status, ac.mode AS composition_mode"
            if has_comps else "NULL AS composition_version_no, NULL AS composition_status, NULL AS composition_mode"
        )
        group_col = "pg.group_name AS composition_group_name" if (has_comps and has_groups) else "NULL AS composition_group_name"

        rows = conn.execute(
            f"""
            SELECT up.*, m.file_path, m.file_name, m.file_type, m.width, m.height,
                   m.quality_score, m.is_generated, m.source_composition_id,
                   {thumb_col}, {comp_cols}, {group_col}
            FROM user_preferences up
            JOIN media m ON m.id = up.media_id
            {thumb_join}
            {comp_join}
            {group_join}
            WHERE {" AND ".join(clauses)}
            ORDER BY up.updated_at DESC, up.id DESC
            """
        ).fetchall()

    results = []
    for row in rows:
        pref = _row_to_pref(row)
        is_gen = bool(row["is_generated"])
        group_name = row["composition_group_name"]
        version_no = row["composition_version_no"]
        if is_gen and group_name and version_no:
            display_title = f"{group_name} · v{int(version_no)}"
        elif is_gen and version_no:
            display_title = f"合成作品 · v{int(version_no)}"
        else:
            display_title = row["file_name"]

        pref.update(
            {
                "file_path": row["file_path"],
                "file_name": row["file_name"],
                "display_title": display_title,
                "composition_group_name": group_name,
                "composition_version_no": version_no,
                "composition_status": row["composition_status"],
                "file_type": row["file_type"],
                "width": row["width"],
                "height": row["height"],
                "quality_score": row["quality_score"],
                "is_generated": is_gen,
                "source_composition_id": row["source_composition_id"],
                "thumbnail_path": row["thumbnail_path"],
                "file_exists": Path(row["file_path"]).is_file(),
            }
        )
        results.append(pref)
    return results


def get_global_preferences():
    """读取用户明确设置的全局选片偏好。"""
    init_database()
    with closing(get_connection()) as conn:
        row = conn.execute(
            "SELECT explicit_settings, preference_note, updated_at FROM user_preferences WHERE target_key = ?",
            (GLOBAL_TARGET_KEY,),
        ).fetchone()
    if row is None:
        return dict(DEFAULT_GLOBAL_PREFERENCES, updated_at=None)
    try:
        data = json.loads(row["explicit_settings"] or "{}")
        if not isinstance(data, dict):
            data = {}
    except (TypeError, ValueError):
        data = {}

    merged = dict(DEFAULT_GLOBAL_PREFERENCES)
    merged.update(data)
    if merged.get("score_priority") not in VALID_SCORE_PRIORITIES:
        merged["score_priority"] = "balanced"
    # 系统始终支持同时保留多张，避免保存无效开关误导用户
    merged["allow_multi_keep"] = True
    merged["default_note"] = str(row["preference_note"] or merged.get("default_note") or "")
    merged["updated_at"] = row["updated_at"]
    return merged


def save_global_preferences(*, score_priority="balanced", allow_multi_keep=True, default_note=""):
    """保存用户明确设置的全局选片偏好（只影响选片展示，不修改评分或自动删图）。"""
    del allow_multi_keep  # 保留参数签名兼容既有调用；系统固定支持多张保留
    if score_priority not in VALID_SCORE_PRIORITIES:
        raise ValueError(f"不支持的排序偏好：{score_priority}")

    init_database()
    payload = {
        "score_priority": score_priority,
        "allow_multi_keep": True,
        "default_note": str(default_note or "").strip(),
    }
    updated_at = _now_iso()
    with closing(get_connection()) as conn, conn:
        conn.execute(
            """
            INSERT INTO user_preferences (
                target_key, media_id, is_favorite, selection_status,
                preferred_role, preference_note, explicit_settings, updated_at
            )
            VALUES (?, NULL, 0, 'unset', '', ?, ?, ?)
            ON CONFLICT(target_key) DO UPDATE SET
                preference_note = excluded.preference_note,
                explicit_settings = excluded.explicit_settings,
                updated_at = excluded.updated_at
            """,
            (
                GLOBAL_TARGET_KEY,
                payload["default_note"],
                json.dumps(payload, ensure_ascii=False),
                updated_at,
            ),
        )
    return dict(payload, updated_at=updated_at)
