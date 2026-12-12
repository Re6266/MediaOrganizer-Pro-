from collections import defaultdict
from contextlib import closing
from datetime import datetime, timedelta, timezone

from database import (
    get_connection,
    create_photo_group,
    add_photo_to_group
)

# F08 补强：连拍判定的默认时间窗（秒）。
# 同一连拍/同场景抓拍通常在几十秒内完成；超过该时间窗即使画面相近，
# 也更可能是不同时间的同地点再拍，不应仅凭 pHash 并为一组。
DEFAULT_BURST_TIME_GAP_SECONDS = 30.0
# 本地项目运行于中国（UTC+8）；当两张照片一张带时区、一张不带时区时，
# 不带时区的拍摄时间按东八区解释后再比较。
_LOCAL_TIMEZONE = timezone(timedelta(hours=8))


def parse_capture_time(value):
    """把 media.capture_time 文本解析为 datetime；无法解析时返回 None。

    兼容 '2026-12-01 10:00:00'（空格分隔）与带偏移的
    '2026-12-01 10:00:00+08:00' 两种入库格式。
    """
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def capture_time_gap_seconds(time_a, time_b):
    """返回两个拍摄时间的间隔秒数（非负）；任一无法比较时返回 None。"""
    parsed_a = parse_capture_time(time_a)
    parsed_b = parse_capture_time(time_b)
    if parsed_a is None or parsed_b is None:
        return None

    if parsed_a.tzinfo is None and parsed_b.tzinfo is not None:
        parsed_a = parsed_a.replace(tzinfo=_LOCAL_TIMEZONE)
    elif parsed_b.tzinfo is None and parsed_a.tzinfo is not None:
        parsed_b = parsed_b.replace(tzinfo=_LOCAL_TIMEZONE)

    return abs((parsed_a - parsed_b).total_seconds())


def judge_burst_pair(
    distance,
    time_a,
    time_b,
    phash_threshold=15,
    max_time_gap=DEFAULT_BURST_TIME_GAP_SECONDS,
):
    """判定一对 pHash 相近图片是否属于同一连拍/同场景组。

    返回 (is_burst, reason)：
      - ("phash_far", ...)：pHash 距离已超过阈值，根本不是相近画面；
      - ("time_gap", gap)：画面相近但拍摄时间超出时间窗，不并组；
      - ("phash_and_time", gap)：画面相近且时间接近，并组；
      - ("phash_only_time_missing", None)：缺少拍摄时间，
        回退为仅按 pHash 并组（界面会提示该组缺少时间证据）。
    """
    if distance is None or int(distance) > int(phash_threshold):
        return False, "phash_far"

    gap = capture_time_gap_seconds(time_a, time_b)
    if gap is None:
        return True, "phash_only_time_missing"
    if gap > float(max_time_gap):
        return False, "time_gap"
    return True, "phash_and_time"


def _row_identity(row):
    """从 media 行中取出稳定标识，兼容 dict / sqlite3.Row。"""
    path = row["file_path"]
    media_id = row["id"] if "id" in row.keys() else None
    return str(path), media_id


def group_burst_candidates(
    similar_pairs,
    media_rows,
    phash_threshold=15,
    max_time_gap=DEFAULT_BURST_TIME_GAP_SECONDS,
):
    """F08 补强：结合 pHash 与 capture_time 的连拍/同场景分组。

    参数：
      similar_pairs：similarity_detector 产出的相近对（含 path1/path2/distance）；
      media_rows：media 表记录（需含 id、file_path、capture_time）；
      phash_threshold：pHash 汉明距离阈值（第 7 周起统一默认 15）；
      max_time_gap：连拍时间窗（秒）。
    返回：[{"members": [路径...], "media_ids": [...],
            "evidence": {路径: reason}, "has_time_evidence": bool}]
    只有画面相近且（有时间证据时）时间接近的照片才会并为一组。
    """
    time_by_path = {}
    for row in media_rows:
        path, _ = _row_identity(row)
        time_by_path[path] = row["capture_time"] if "capture_time" in row.keys() else None

    union_find = UnionFind(list(time_by_path.keys()))
    evidence = defaultdict(dict)

    for pair in similar_pairs:
        path1 = pair.get("path1", pair.get("image1"))
        path2 = pair.get("path2", pair.get("image2"))
        if path1 is None or path2 is None:
            continue
        path1, path2 = str(path1), str(path2)
        if path1 not in time_by_path or path2 not in time_by_path:
            continue

        is_burst, reason = judge_burst_pair(
            pair.get("distance"),
            time_by_path[path1],
            time_by_path[path2],
            phash_threshold=phash_threshold,
            max_time_gap=max_time_gap,
        )
        if is_burst:
            union_find.union(path1, path2)
            evidence[path1][path2] = reason
            evidence[path2][path1] = reason

    groups = defaultdict(list)
    for path in time_by_path:
        groups[union_find.find(path)].append(path)

    result = []
    for members in groups.values():
        if len(members) < 2:
            continue
        member_evidence = {}
        has_time_evidence = False
        path_to_id = dict(_row_identity(row) for row in media_rows)
        for member in members:
            reasons = [reason for reason in evidence.get(member, {}).values()]
            primary_reason = reasons[0] if reasons else "phash_only_time_missing"
            member_evidence[member] = primary_reason
            if primary_reason == "phash_and_time":
                has_time_evidence = True
        result.append(
            {
                "members": sorted(members),
                "media_ids": [path_to_id.get(member) for member in sorted(members)],
                "evidence": member_evidence,
                "has_time_evidence": has_time_evidence,
            }
        )
    return sorted(result, key=lambda item: item["members"][0])


class UnionFind:

    def __init__(self, items):

        self.parent = {
            item: item for item in items
        }

    def find(self, item):

        if self.parent[item] != item:

            self.parent[item] = self.find(
                self.parent[item]
            )

        return self.parent[item]

    def union(self, a, b):

        root_a = self.find(a)

        root_b = self.find(b)

        if root_a != root_b:

            self.parent[root_b] = root_a


def group_similar_images(similar_pairs):
    """
    使用并查集将相似图片归为一组
    """

    parent = {}

    def find(x):
        if x not in parent:
            parent[x] = x

        if parent[x] != x:
            parent[x] = find(parent[x])

        return parent[x]

    def union(x, y):
        root_x = find(x)
        root_y = find(y)

        if root_x != root_y:
            parent[root_y] = root_x

    # 合并相似图片
    for pair in similar_pairs:

        path1 = pair.get("path1", pair.get("image1"))
        path2 = pair.get("path2", pair.get("image2"))

        if path1 is None or path2 is None:
            continue

        union(path1, path2)

    # 整理分组
    groups = {}

    for item in parent:
        root = find(item)

        if root not in groups:
            groups[root] = []

        groups[root].append(item)

    return [
        group
        for group in groups.values()
        if len(group) >= 2
    ]


def save_groups_to_database(groups, group_type="similar"):
    """
    将相似图片分组结果保存到原有 SQLite 数据库
    """

    saved_count = 0

    for index, group in enumerate(groups, start=1):

        group_name = f"{group_type}_group_{index}"

        group_id = create_photo_group(
            group_name,
            group_type
        )

        for image_path in group:

            # sqlite 连接的 with 只负责提交/回滚，不会关闭连接；
            # 这里在循环里，不关会每张图漏一个连接，Windows 下还会占住库文件锁。
            with closing(get_connection()) as conn:

                row = conn.execute(
                    "SELECT id FROM media WHERE file_path = ?",
                    (str(image_path),)
                ).fetchone()

            if row:

                add_photo_to_group(
                    group_id,
                    row["id"],
                    group_type
                )

        saved_count += 1

    return saved_count