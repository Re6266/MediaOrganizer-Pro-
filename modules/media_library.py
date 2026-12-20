"""媒体浏览与人工照片组管理的数据访问层。"""

from contextlib import closing
from pathlib import Path

from database import get_connection, init_database


def _has_table(conn, table_name):
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table_name,)
    ).fetchone() is not None


def list_media(keyword="", file_type="全部", folder="", start_date=None, end_date=None):
    """按媒体库页面的条件查询索引，不读取或修改源文件。"""
    init_database()
    clauses, params = ["1=1"], []
    if keyword.strip():
        clauses.append("file_name LIKE ?")
        params.append(f"%{keyword.strip()}%")
    if file_type in ("image", "video"):
        clauses.append("file_type=?")
        params.append(file_type)
    if folder.strip():
        clauses.append("file_path LIKE ?")
        params.append(f"%{folder.strip()}%")
    if start_date:
        clauses.append("COALESCE(capture_time, created_at) >= ?")
        params.append(str(start_date))
    if end_date:
        clauses.append("COALESCE(capture_time, created_at) < date(?, '+1 day')")
        params.append(str(end_date))

    with closing(get_connection()) as conn:
        thumbnails = _thumbnail_map(conn)
        rows = conn.execute(
            "SELECT * FROM media WHERE " + " AND ".join(clauses) +
            " ORDER BY COALESCE(capture_time, created_at) DESC, id DESC", params
        ).fetchall()
    return [dict(row, thumbnail_path=thumbnails.get(row["id"])) for row in rows]


def _thumbnail_map(conn):
    """读取缩略图索引；未生成缩略图时返回空字典。"""
    if not _has_table(conn, "media_thumbnails"):
        return {}
    return {
        row["media_id"]: row["thumbnail_path"]
        for row in conn.execute("SELECT media_id, thumbnail_path FROM media_thumbnails")
    }


def list_detected_groups():
    """读取第三周检测结果；没有结果时返回空列表。"""
    init_database()
    groups = []
    with closing(get_connection()) as conn:
        thumbnails = _thumbnail_map(conn)
        for kind, group_table, item_table in (
            ("完全重复", "duplicate_groups", "duplicate_group_items"),
            ("视觉相似", "similarity_groups", "similarity_group_items"),
        ):
            if not (_has_table(conn, group_table) and _has_table(conn, item_table)):
                continue
            rows = conn.execute(
                f"SELECT g.id AS group_id, m.* FROM {group_table} g "
                f"JOIN {item_table} i ON i.group_id=g.id "
                "JOIN media m ON m.id=i.media_id ORDER BY g.id, m.file_name"
            ).fetchall()
            bucket = {}
            for row in rows:
                bucket.setdefault(row["group_id"], []).append(
                    dict(row, thumbnail_path=thumbnails.get(row["id"]))
                )
            groups.extend({"kind": kind, "group_id": group_id, "members": members}
                          for group_id, members in bucket.items())
    return groups


def list_manual_groups():
    init_database()
    with closing(get_connection()) as conn:
        thumbnails = _thumbnail_map(conn)
        groups = conn.execute(
            "SELECT * FROM photo_groups WHERE group_type != 'dissolved' ORDER BY group_id DESC"
        ).fetchall()
        result = []
        for group in groups:
            members = conn.execute(
                "SELECT m.*, i.relation_type FROM photo_group_items i "
                "JOIN media m ON m.id=i.media_id WHERE i.group_id=? ORDER BY m.file_name",
                (group["group_id"],),
            ).fetchall()
            result.append({"group_id": group["group_id"], "group_name": group["group_name"],
                           "group_type": group["group_type"],
                           "members": [dict(x, thumbnail_path=thumbnails.get(x["id"]))
                                       for x in members]})
    return result


def _recommendation_key(group):
    return group["kind"] + ":" + ",".join(str(x) for x in sorted(
        {int(member["id"]) for member in group["members"]}
    ))


def list_recommended_groups():
    groups = list_detected_groups()
    with closing(get_connection()) as conn:
        if not _has_table(conn, "accepted_recommendations"):
            return groups
        accepted = {row[0] for row in conn.execute("SELECT candidate_key FROM accepted_recommendations")}
    return [group for group in groups if _recommendation_key(group) not in accepted]


def save_recommended_group(group, name, media_ids):
    return create_manual_group(name, media_ids, "review", candidate_key=_recommendation_key(group))


def create_manual_group(name, media_ids, group_type="manual", *, candidate_key=None):
    name = name.strip()
    media_ids = sorted({int(item) for item in media_ids})
    if not name:
        raise ValueError("请输入照片组名称")
    if len(media_ids) < 2:
        raise ValueError("照片组至少需要两张媒体")
    init_database()
    with closing(get_connection()) as conn, conn:
        if candidate_key is not None:
            conn.execute("CREATE TABLE IF NOT EXISTS accepted_recommendations (candidate_key TEXT PRIMARY KEY)")
            if conn.execute("SELECT 1 FROM accepted_recommendations WHERE candidate_key=?", (candidate_key,)).fetchone():
                raise ValueError("该推荐照片组已保存")
            conn.execute("INSERT INTO accepted_recommendations VALUES (?)", (candidate_key,))
        group_id = conn.execute(
            "INSERT INTO photo_groups(group_name, group_type) VALUES (?, ?)", (name, group_type)
        ).lastrowid
        existing = {row["id"] for row in conn.execute(
            "SELECT id FROM media WHERE id IN (" + ",".join("?" * len(media_ids)) + ")", media_ids
        )}
        if len(existing) != len(media_ids):
            raise ValueError("部分媒体记录不存在，请刷新页面后重试")
        conn.executemany(
            "INSERT INTO photo_group_items(group_id, media_id, relation_type) VALUES (?, ?, ?)",
            [(group_id, media_id, "manual") for media_id in media_ids],
        )
    return group_id


def add_group_members(group_id, media_ids):
    media_ids = sorted({int(item) for item in media_ids})
    if not media_ids:
        return 0
    with closing(get_connection()) as conn, conn:
        return sum(conn.execute(
            "INSERT OR IGNORE INTO photo_group_items(group_id, media_id, relation_type) VALUES (?, ?, ?)",
            (group_id, media_id, "manual"),
        ).rowcount for media_id in media_ids)


def remove_group_member(group_id, media_id):
    with closing(get_connection()) as conn, conn:
        return conn.execute(
            "DELETE FROM photo_group_items WHERE group_id=? AND media_id=?", (group_id, media_id)
        ).rowcount


def dissolve_group(group_id):
    """Remove the album from the library while retaining historical composition links."""
    with closing(get_connection()) as conn, conn:
        conn.execute("DELETE FROM photo_group_items WHERE group_id=?", (group_id,))
        conn.execute("UPDATE photo_groups SET group_type='dissolved' WHERE group_id=?", (group_id,))


def recycle_group_preview(group_id):
    with closing(get_connection()) as conn:
        return [dict(row) for row in conn.execute("""
            SELECT m.id, m.file_name, m.file_path,
                EXISTS(SELECT 1 FROM composition_sources s WHERE s.media_id=m.id) AS used_as_source,
                (SELECT COUNT(*) FROM photo_group_items g WHERE g.media_id=m.id AND g.group_id!=?) AS other_groups
            FROM photo_group_items i JOIN media m ON m.id=i.media_id
            WHERE i.group_id=? ORDER BY m.id
        """, (group_id, group_id))]


def recycle_group_files(group_id, expected):
    """Recycle files individually and retain failed members for retry."""
    from send2trash import send2trash
    from database import add_operation_log, delete_media_by_id

    current = recycle_group_preview(group_id)
    if current != expected:
        raise ValueError("照片组已变化，请重新确认")
    if any(item["used_as_source"] for item in current):
        raise ValueError("组内包含已用于合成的原图，请先处理相关作品的来源关系")
    failures = []
    for item in current:
        path = Path(item["file_path"])
        try:
            if not path.is_absolute() or not path.is_file():
                raise ValueError("文件不存在或路径无效")
            send2trash(str(path))
            delete_media_by_id(item["id"])
            add_operation_log("recycle", str(path), "success", "照片组删除：移入系统回收站")
        except Exception as exc:
            failures.append(f"{path}: {exc}")
            add_operation_log("recycle", str(path), "failed", str(exc))
    if not failures:
        dissolve_group(group_id)
    return failures
