"""第 6 周 F15：照片质量评分与智能选片统一入口。

设计说明：
- 复用既有 ``modules/photo_quality.py`` 的技术评分实现（Laplacian 清晰度、曝光、
  分辨率、``media.quality_score`` 写库、文件签名缓存失效、异常文件隔离）与
  ``modules/selection_recommender.py`` 的合成输入角色辅助建议，避免维护两套算法。
- 与 ``modules/user_preferences.py`` 协同：重新评分仅刷新技术分，绝不覆盖用户手动
  设置的收藏、保留、忽略和偏好角色；展示排序时人工设置优先于自动推荐，且允许多张保留。
- 仅读取原图并输出辅助指标，不删除、移动或改写原始文件，也不宣称简单技术分等于审美“最佳”。
"""

from modules.photo_quality import (
    ALGORITHM_VERSION,
    analyze_photo,
    saved_scores,
    score_photos,
)
from modules.selection_recommender import (
    ROLE_BACKGROUND,
    ROLE_BASE,
    ROLE_FACE,
    ROLE_LABELS,
    ROLES,
    recommend_inputs,
)
from modules.user_preferences import (
    SELECTION_IGNORE,
    SELECTION_KEEP,
    SELECTION_UNSET,
    get_global_preferences,
    get_preferences_map,
)

QUALITY_DISCLAIMER = (
    "技术评分综合清晰度（Laplacian 方差 65%）、曝光（25%）与分辨率（10%），"
    "仅作选片辅助参考，不代表表情、构图等审美判断；支持按个人偏好保留多张照片。"
)


def score_group_photos(members, force=False):
    """对照片组内原始照片计算技术质量分并写入 media.quality_score。"""
    return score_photos(members, force=force)


def get_saved_group_scores(members):
    """读取照片组内当前有效的已保存质量分。"""
    return saved_scores(members)


def _metric_sort_key(item, score_priority):
    if score_priority == "sharpness":
        return (-item["sharpness"], -item["score"], item["id"])
    if score_priority == "exposure":
        return (-item["exposure"], -item["score"], item["id"])
    if score_priority == "resolution":
        return (-item["resolution"], -item["score"], item["id"])
    return (-item["score"], item["id"])


def _build_role_recommendations(originals, prefs_map, detect_faces):
    """结合用户「忽略」与「preferred_role」生成角色推荐。

    规则：
    1. 设为「忽略」的照片不参与自动角色推荐；全部忽略时返回空候选与明确提示。
    2. 若用户为某角色明确设置了 ``preferred_role``：
       - 若指定照片可用（未忽略且文件可读），``best[role]`` 优先采用用户指定，
         并标注 ``role_sources[role] = "manual"``；同时保留 ``auto_best[role]`` 供对照；
       - 若指定照片不可用（被设为忽略，或文件缺失/损坏），``best[role]`` 保持 ``None``，
         记录 ``role_sources[role] = "manual_unavailable"`` 并在 ``warnings`` 中明确提示，
         绝不静默替换为其他照片。
    """
    eligible = [
        m
        for m in originals
        if prefs_map.get(int(m["id"]), {}).get("selection_status", SELECTION_UNSET)
        != SELECTION_IGNORE
    ]
    ignored_count = len(originals) - len(eligible)

    if not eligible:
        auto_rec = {
            "photos": [],
            "best": {role: None for role in ROLES},
            "notes": ["本组原始照片已全部设为「忽略」，没有可用于角色推荐的照片。"],
            "errors": [],
            "version": "selection-v1",
        }
    else:
        auto_rec = recommend_inputs(eligible, detect_faces=detect_faces)
        if ignored_count:
            auto_rec["notes"].append(
                f"已排除 {ignored_count} 张设为「忽略」的照片，不参与自动角色推荐。"
            )

    auto_best = dict(auto_rec["best"])
    readable_by_id = {
        int(p["media_id"]): p for p in auto_rec["photos"] if p.get("media_id") is not None
    }
    readable_originals_by_id = {
        int(m["id"]): m for m in eligible if int(m["id"]) in readable_by_id
    }

    effective_best = {}
    manual_overrides = {}
    role_sources = {}
    warnings = []
    notes = list(auto_rec["notes"])

    reference_names = [
        m.get("file_name") or f"#{m['id']}"
        for m in originals
        if prefs_map.get(int(m["id"]), {}).get("preferred_role") == "reference"
    ]
    if reference_names:
        notes.append(
            f"用户将 {'、'.join(reference_names)} 标记为「其他参考」，保留为辅助参考，不覆盖底图/人脸/背景位。"
        )

    for role in ROLES:
        role_label = ROLE_LABELS.get(role, role)
        designated = [
            m
            for m in originals
            if prefs_map.get(int(m["id"]), {}).get("preferred_role") == role
        ]
        if not designated:
            manual_overrides[role] = None
            effective_best[role] = auto_best.get(role)
            role_sources[role] = "auto" if auto_best.get(role) is not None else None
            continue

        usable = []
        unavailable_reasons = []
        for m in designated:
            mid = int(m["id"])
            name = m.get("file_name") or f"#{mid}"
            status = prefs_map.get(mid, {}).get("selection_status", SELECTION_UNSET)
            if status == SELECTION_IGNORE:
                unavailable_reasons.append(f"{name}（已被设为忽略）")
            elif mid not in readable_originals_by_id:
                unavailable_reasons.append(f"{name}（文件缺失或无法读取）")
            else:
                usable.append(readable_by_id[mid])

        if usable:
            # 多张同角色指定时，按保留标记 > 收藏 > 该角色适配分/综合分择优
            def _manual_rank(photo):
                pref = prefs_map.get(int(photo["media_id"]), {})
                is_keep = 1 if pref.get("selection_status") == SELECTION_KEEP else 0
                is_fav = 1 if pref.get("is_favorite") else 0
                role_fit = photo["fit"].get(role)
                fit_val = role_fit if role_fit is not None else -1.0
                return (is_keep, is_fav, fit_val, photo["score"])

            chosen = max(usable, key=_manual_rank)
            manual_overrides[role] = chosen
            effective_best[role] = chosen
            role_sources[role] = "manual"
            if len(usable) > 1:
                notes.append(
                    f"用户为「{role_label}」指定了 {len(usable)} 张照片，已按人工保留/适配度优先采用 {chosen['file_name']}。"
                )
            if role == ROLE_FACE and chosen["fit"].get(ROLE_FACE) is None:
                notes.append(
                    f"「{role_label}」采用用户指定的 {chosen['file_name']}（自动正脸检测未命中框，按人工指定保留）。"
                )
            if unavailable_reasons:
                warnings.append(
                    f"「{role_label}」部分用户指定来源不可用（{'、'.join(unavailable_reasons)}），已改用同角色另一可用指定 {chosen['file_name']}。"
                )
        else:
            manual_overrides[role] = None
            effective_best[role] = None
            role_sources[role] = "manual_unavailable"
            warnings.append(
                f"用户指定的「{role_label}」来源不可用（{'、'.join(unavailable_reasons)}），未静默替换为其他照片，请调整偏好或取消忽略。"
            )

    return {
        "photos": auto_rec["photos"],
        "best": effective_best,
        "auto_best": auto_best,
        "manual_overrides": manual_overrides,
        "role_sources": role_sources,
        "notes": notes,
        "warnings": warnings,
        "errors": auto_rec["errors"],
        "excluded_ignored_count": ignored_count,
        "version": auto_rec["version"],
    }


def build_selection_view(members, *, include_roles=False, detect_faces=None):
    """合并组内质量评分与用户偏好，生成允许多张保留的选片视图。

    排序优先级：人工「保留」 > 「收藏」 > 未忽略的其他照片 > 人工「忽略」；
    同一优先级内按用户偏好的技术指标维度降序排列。
    """
    originals = [
        dict(m)
        for m in members
        if m.get("file_type") == "image" and not m.get("is_generated")
    ]
    global_pref = get_global_preferences()
    score_priority = global_pref["score_priority"]
    prefs_map = get_preferences_map([m["id"] for m in originals if m.get("id") is not None])
    score_by_id = {item["id"]: item for item in saved_scores(originals)}

    role_recommendations = None
    role_by_id = {}
    if include_roles and originals:
        role_recommendations = _build_role_recommendations(originals, prefs_map, detect_faces)
        role_by_id = {
            p["media_id"]: p for p in role_recommendations["photos"] if p.get("media_id") is not None
        }

    items = []
    for member in originals:
        mid = int(member["id"])
        pref = prefs_map.get(mid, {})
        scored = score_by_id.get(mid)
        role_info = role_by_id.get(mid)

        entry = dict(member)
        entry["preference"] = pref
        entry["is_favorite"] = bool(pref.get("is_favorite", False))
        entry["selection_status"] = pref.get("selection_status", SELECTION_UNSET)
        entry["preferred_role"] = pref.get("preferred_role", "")
        entry["preference_note"] = pref.get("preference_note", "")

        if scored is not None:
            entry["has_score"] = True
            entry["score"] = scored["score"]
            entry["sharpness"] = scored["sharpness"]
            entry["exposure"] = scored["exposure"]
            entry["resolution"] = scored["resolution"]
            entry["reasons"] = scored["reasons"]
            entry["analyzed_at"] = scored["analyzed_at"]
        else:
            entry["has_score"] = False
            entry["score"] = float(member.get("quality_score") or -1.0)
            entry["sharpness"] = -1.0
            entry["exposure"] = -1.0
            entry["resolution"] = -1.0
            entry["reasons"] = ["尚未分析或原图已变更"]
            entry["analyzed_at"] = None

        entry["role_fit"] = role_info["fit"] if role_info else None
        entry["role_reasons"] = role_info["reasons"] if role_info else None
        items.append(entry)

    def _sort_key(entry):
        status = entry["selection_status"]
        if status == SELECTION_KEEP:
            tier = 0
        elif entry["is_favorite"] and status != SELECTION_IGNORE:
            tier = 1
        elif status != SELECTION_IGNORE:
            tier = 2
        else:
            tier = 3

        scored_flag = 0 if entry["has_score"] else 1
        metric_key = _metric_sort_key(entry, score_priority)
        return (tier, scored_flag, *metric_key)

    items.sort(key=_sort_key)

    kept_items = [x for x in items if x["selection_status"] == SELECTION_KEEP]
    favorite_items = [x for x in items if x["is_favorite"]]
    ignored_items = [x for x in items if x["selection_status"] == SELECTION_IGNORE]
    active_scored = [
        x for x in items if x["has_score"] and x["selection_status"] != SELECTION_IGNORE
    ]

    recommended = []
    if active_scored:
        top_score = max(x["score"] for x in active_scored)
        # 展示“可保留候选”：最高分以及分差在 5 分以内的近优照片，提示用户可多张保留
        recommended = [x for x in active_scored if (top_score - x["score"]) <= 5.0]

    return {
        "items": items,
        "total_originals": len(originals),
        "scored_count": sum(1 for x in items if x["has_score"]),
        "kept_count": len(kept_items),
        "favorite_count": len(favorite_items),
        "ignored_count": len(ignored_items),
        "recommended_candidates": recommended,
        "role_recommendations": role_recommendations,
        "global_preferences": global_pref,
        "algorithm": ALGORITHM_VERSION,
        "disclaimer": QUALITY_DISCLAIMER,
    }


__all__ = [
    "ALGORITHM_VERSION",
    "QUALITY_DISCLAIMER",
    "analyze_photo",
    "build_selection_view",
    "get_saved_group_scores",
    "recommend_inputs",
    "saved_scores",
    "score_group_photos",
    "score_photos",
]
