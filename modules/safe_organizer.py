"""第 7 周 F17：安全整理与校验。

安全边界（与立项报告 4.4 / 5.4 一致）：
1. 两阶段流程：先 ``build_organization_plan`` 生成整理预览（源路径/目标路径/冲突检查），
   用户确认后才允许 ``execute_plan`` 落盘；确认前不执行任何文件操作。
2. 绝不静默覆盖：目标路径已存在时标记为 ``conflict``，默认跳过；
   可选自动重命名策略，由系统寻找不冲突的新文件名。
3. 第一版不提供自动永久删除：``disposition=delete``（待删）的照片只进入
   “待人工确认清单”，系统不自动删除任何文件。
4. 执行后逐项核对：目标文件存在且 SHA-256 与源文件一致才算成功，
   并为每一项写入 ``operation_logs``；失败不会显示为成功。
5. 移动（move）成功后同步把 ``media.file_path`` 更新为目标绝对路径，
   保持数据库索引与实际文件一致；全程使用 ``Path.resolve()`` 绝对路径。
6. 原始媒体与 AI 合成作品分目录归档（“原始媒体”/“AI合成作品”），避免混淆。
"""

from __future__ import annotations

import csv
import hashlib
import shutil
from contextlib import closing
from datetime import datetime
from io import StringIO
from pathlib import Path

from database import (
    add_operation_log,
    get_connection,
    init_database,
)
from modules.user_preferences import (
    SELECTION_KEEP,
    SELECTION_UNSET,
    set_media_preference,
)

OP_MOVE = "move"
OP_COPY = "copy"
VALID_OPERATIONS = (OP_MOVE, OP_COPY)

ON_CONFLICT_SKIP = "skip"
ON_CONFLICT_RENAME = "rename"
VALID_CONFLICT_STRATEGIES = (ON_CONFLICT_SKIP, ON_CONFLICT_RENAME)

# 计划项状态
STATUS_READY = "ready"
STATUS_CONFLICT = "conflict"
STATUS_SOURCE_MISSING = "source_missing"

# 计划项动作
ACTION_EXECUTE = "execute"
ACTION_REVIEW_ONLY = "review_only"

# 归档子目录
DIR_ORIGINAL = "原始媒体"
DIR_GENERATED = "AI合成作品"


# ==========================
# 基础工具
# ==========================

def calculate_sha256(file_path) -> str | None:
    """计算文件 SHA-256；文件不可读时返回 None。"""
    path = Path(file_path)
    sha256 = hashlib.sha256()
    try:
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                sha256.update(chunk)
        return sha256.hexdigest()
    except OSError:
        return None


def _to_absolute(path) -> Path:
    """统一转换为绝对路径，杜绝相对路径入库。"""
    return Path(path).expanduser().resolve()


def _archive_subdir(is_generated) -> str:
    return DIR_GENERATED if is_generated else DIR_ORIGINAL


def _default_target_root() -> Path:
    """默认归档目录：数据目录下的 archive/。"""
    from config import DATA_DIR

    return Path(DATA_DIR) / "archive"


# ==========================
# 整理候选收集
# ==========================

def collect_organization_entries(scope: str = "all") -> list[dict]:
    """从 media 表组装整理候选，结合照片组 disposition 与用户选片偏好。

    scope：
      - all：全部已索引媒体；
      - pending_delete：照片组内标记为“待删”的成员；
      - keep：照片组内标记为“保留”的成员。
    返回标准化条目（只读，不碰文件）。
    """
    init_database()
    with closing(get_connection()) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS media_dispositions (media_id INTEGER PRIMARY KEY REFERENCES media(id) ON DELETE CASCADE, disposition TEXT NOT NULL)")
        rows = conn.execute(
            """
            SELECT m.id AS media_id, m.file_path, m.file_name,
                   m.file_size, m.is_generated,
                   COALESCE((SELECT d.disposition FROM media_dispositions d WHERE d.media_id=m.id),
                       (SELECT pgi.disposition FROM photo_group_items pgi WHERE pgi.media_id=m.id
                        AND pgi.disposition!='unset' ORDER BY CASE pgi.disposition WHEN 'keep' THEN 0 ELSE 1 END LIMIT 1)) AS disposition,
                   (SELECT up.selection_status FROM user_preferences up
                    WHERE up.media_id = m.id LIMIT 1) AS preference_status
            FROM media m
            ORDER BY m.id
            """
        ).fetchall()

    entries = [dict(row) for row in rows]
    for entry in entries:
        entry["is_generated"] = bool(entry["is_generated"])
        entry["disposition"] = entry["disposition"] or "unset"
        entry["preference_status"] = entry["preference_status"] or "unset"

    if scope == "all":
        return entries
    if scope == "pending_delete":
        return [entry for entry in entries if entry["disposition"] == "delete"]
    if scope == "keep":
        # 兼容旧数据：早期仅把「保留」写入 user_preferences.selection_status，
        # 未同步 disposition；这里在 disposition 未设置时按保留偏好纳入保留范围。
        return [
            entry for entry in entries
            if entry["disposition"] == "keep"
            or (
                entry["disposition"] == "unset"
                and entry["preference_status"] == "keep"
            )
        ]
    raise ValueError(f"不支持的整理范围：{scope}")


def set_media_disposition(media_id, disposition):
    if disposition not in ("unset", "keep", "delete"):
        raise ValueError("无效的处理标记")
    init_database()
    with closing(get_connection()) as conn, conn:
        conn.execute("CREATE TABLE IF NOT EXISTS media_dispositions (media_id INTEGER PRIMARY KEY REFERENCES media(id) ON DELETE CASCADE, disposition TEXT NOT NULL)")
        conn.execute("INSERT INTO media_dispositions VALUES (?,?) ON CONFLICT(media_id) DO UPDATE SET disposition=excluded.disposition", (media_id, disposition))
        conn.execute("UPDATE photo_group_items SET disposition=? WHERE media_id=?", (disposition, media_id))


def get_media_disposition(media_id):
    return next((e["disposition"] for e in collect_organization_entries() if e["media_id"] == media_id), "unset")


def sync_keep_mark(media_id, keep: bool) -> None:
    """同步「保留」标记：同时写入选片偏好与安全整理 disposition。

    重复检测页的「保留最优 / 已保留最优」「一键智能最佳」原先只写选片偏好，
    导致对比弹窗的整理标记和安全整理看不到保留项；这里统一写两处。
    取消保留时仅把 disposition 的 keep 还原为 unset，不覆盖手动标记的待删。
    """
    media_id = int(media_id)
    if keep:
        set_media_preference(media_id, selection_status=SELECTION_KEEP)
        set_media_disposition(media_id, "keep")
        return
    set_media_preference(media_id, selection_status=SELECTION_UNSET)
    if get_media_disposition(media_id) == "keep":
        set_media_disposition(media_id, "unset")


def pending_recycle_preview():
    entries = collect_organization_entries("pending_delete")
    with closing(get_connection()) as conn:
        protected = {r[0] for r in conn.execute("SELECT DISTINCT media_id FROM composition_sources")}
    return [{**e, "source_hash": calculate_sha256(e["file_path"]),
             "protected": e["media_id"] in protected} for e in entries]


def execute_pending_recycle(preview, *, confirmed=False):
    from send2trash import send2trash
    from database import delete_media_by_id
    if not confirmed:
        raise ValueError("请先确认待删清单")
    results = []
    for entry in preview:
        mid, path = entry["media_id"], Path(entry["file_path"])
        try:
            current = next((e for e in collect_organization_entries("pending_delete") if e["media_id"] == mid), None)
            with closing(get_connection()) as conn:
                protected = conn.execute("SELECT 1 FROM composition_sources WHERE media_id=?", (mid,)).fetchone()
            if protected or entry["protected"]:
                raise ValueError("已用于 AI 合成的来源照片受到保护")
            if not current or current["file_path"] != str(path) or not path.is_absolute() or not path.is_file():
                raise ValueError("标记或文件路径已变化")
            if not entry["source_hash"] or calculate_sha256(path) != entry["source_hash"]:
                raise ValueError("文件内容已变化，请重新预览")
            send2trash(str(path))
            delete_media_by_id(mid)
            status, message = "success", "已移入系统回收站"
        except Exception as exc:
            status, message = "failed", str(exc)
        add_operation_log("recycle", str(path), status, message)
        results.append({"文件": entry["file_name"], "状态": status, "说明": message})
    return results


# ==========================
# 阶段一：整理预览（不执行）
# ==========================

def _plan_target_path(target_root: Path, entry: dict) -> Path:
    return (
        target_root
        / _archive_subdir(entry["is_generated"])
        / entry["file_name"]
    )


def build_organization_plan(
    entries: list[dict],
    target_root=None,
    *,
    operation: str = OP_MOVE,
    on_conflict: str = ON_CONFLICT_SKIP,
) -> dict:
    """生成整理预览计划：解析绝对路径、检查目标冲突，不执行任何文件操作。

    entries：``collect_organization_entries`` 返回的条目列表；
    target_root：归档根目录，默认 data/archive；
    operation：move（移动归档）或 copy（复制副本，源文件保留）；
    on_conflict：skip（跳过冲突项）或 rename（自动重命名）。
    """
    if operation not in VALID_OPERATIONS:
        raise ValueError(f"operation 必须是 {VALID_OPERATIONS} 之一")
    if on_conflict not in VALID_CONFLICT_STRATEGIES:
        raise ValueError(f"on_conflict 必须是 {VALID_CONFLICT_STRATEGIES} 之一")

    root = _to_absolute(target_root if target_root is not None else _default_target_root())

    items = []
    # 同一批次内目标路径也可能互相撞名，需要记录已占用的目标路径
    planned_targets: set[Path] = set()

    for entry in entries:
        source_path = _to_absolute(entry["file_path"])
        target_path = _plan_target_path(root, entry)
        is_review_only = entry.get("disposition") == "delete"

        item = {
            "media_id": entry["media_id"],
            "source_path": str(source_path),
            "source_name": entry["file_name"],
            "target_path": str(target_path),
            "is_generated": entry["is_generated"],
            "disposition": entry["disposition"],
            "preference_status": entry.get("preference_status", "unset"),
            "action": ACTION_REVIEW_ONLY if is_review_only else ACTION_EXECUTE,
            "operation": operation,
            "source_size": entry.get("file_size") or 0,
            "source_hash": None,
            "status": STATUS_READY,
        }

        if is_review_only:
            # 待删项不参与执行，仅在清单中列出
            item["status"] = STATUS_READY
        elif not source_path.is_file():
            item["status"] = STATUS_SOURCE_MISSING
        else:
            # 源文件存在即预计算哈希，供执行后核对（含冲突后重命名的情况）
            item["source_hash"] = calculate_sha256(source_path)
            if target_path.exists() or target_path in planned_targets:
                item["status"] = STATUS_CONFLICT
            else:
                planned_targets.add(target_path)

        items.append(item)

    summary = {
        "total": len(items),
        "ready": sum(1 for item in items if item["status"] == STATUS_READY and item["action"] == ACTION_EXECUTE),
        "conflict": sum(1 for item in items if item["status"] == STATUS_CONFLICT),
        "source_missing": sum(1 for item in items if item["status"] == STATUS_SOURCE_MISSING),
        "review_only": sum(1 for item in items if item["action"] == ACTION_REVIEW_ONLY),
    }

    return {
        "target_root": str(root),
        "operation": operation,
        "on_conflict": on_conflict,
        "items": items,
        "summary": summary,
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }


# ==========================
# 清单导出
# ==========================

_PLAN_CSV_COLUMNS = [
    "media_id", "source_name", "source_path", "target_path",
    "operation", "action", "status", "is_generated", "disposition", "source_size",
]
_PLAN_CSV_HEADERS = [
    "媒体ID", "文件名", "源路径", "目标路径", "整理方式", "动作",
    "状态", "是否AI合成", "人工处置", "文件大小(字节)",
]


def export_plan_csv(plan: dict) -> bytes:
    """把整理计划导出为 UTF-8-BOM CSV（Excel 直接打开不乱码）。"""
    buffer = StringIO()
    writer = csv.writer(buffer)
    writer.writerow(_PLAN_CSV_HEADERS)
    for item in plan["items"]:
        writer.writerow([item.get(column, "") for column in _PLAN_CSV_COLUMNS])
    return buffer.getvalue().encode("utf-8-sig")


# ==========================
# 阶段二：确认执行与核对
# ==========================

def _find_non_conflicting_path(target_path: Path) -> Path:
    """在目标文件名上追加序号，直到找到不冲突的路径（a.jpg -> a_1.jpg）。"""
    if not target_path.exists():
        return target_path
    stem, suffix, parent = target_path.stem, target_path.suffix, target_path.parent
    counter = 1
    while True:
        candidate = parent / f"{stem}_{counter}{suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def _update_media_path(media_id, new_path: Path) -> None:
    """移动成功后回写 media 表的新绝对路径。"""
    with closing(get_connection()) as conn, conn:
        conn.execute(
            "UPDATE media SET file_path = ? WHERE id = ?",
            (str(new_path.resolve()), int(media_id)),
        )


def _log(operation_type, target_path, status, description) -> None:
    add_operation_log(operation_type, target_path, status, description)


def execute_plan(plan: dict, *, confirmed: bool = False) -> dict:
    """确认后执行整理计划，逐项核对并写操作日志。

    confirmed 必须为 True（界面上的二次确认），否则拒绝执行。
    返回执行报告，含每项的最终状态与成功/失败/跳过统计。
    """
    if not confirmed:
        raise RuntimeError("整理计划尚未确认，拒绝执行；请先在界面完成预览与二次确认。")

    on_conflict = plan["on_conflict"]
    results = []
    stats = {"success": 0, "failed": 0, "skipped": 0}

    for item in plan["items"]:
        source = Path(item["source_path"])
        target = Path(item["target_path"])
        operation = item["operation"]

        # 1) 待人工确认项：系统不自动删除
        if item["action"] == ACTION_REVIEW_ONLY:
            _log(
                operation,
                item["source_path"],
                "skipped",
                "标记为待删，系统不自动删除，请人工核对后自行处理",
            )
            stats["skipped"] += 1
            results.append({**item, "final_status": "skipped", "final_path": item["source_path"]})
            continue

        # 2) 源文件已不存在
        if item["status"] == STATUS_SOURCE_MISSING or not source.is_file():
            _log(operation, item["source_path"], "failed", "执行前发现源文件不存在")
            stats["failed"] += 1
            results.append({**item, "final_status": "failed", "final_path": None})
            continue

        # 3) 目标冲突处理
        if item["status"] == STATUS_CONFLICT or target.exists():
            if on_conflict == ON_CONFLICT_SKIP:
                _log(
                    operation,
                    item["target_path"],
                    "skipped",
                    "目标路径已存在，为避免覆盖已跳过",
                )
                stats["skipped"] += 1
                results.append({**item, "final_status": "skipped", "final_path": item["target_path"]})
                continue
            target = _find_non_conflicting_path(target)

        # 4) 执行文件操作
        try:
            expected_hash = item.get("source_hash")
            current_hash = calculate_sha256(source)
            if not expected_hash or not current_hash:
                raise RuntimeError("无法核对源文件，请重新生成预览")
            if current_hash != expected_hash:
                raise RuntimeError("源文件在预览后已变化，请重新生成预览")

            target.parent.mkdir(parents=True, exist_ok=True)
            if operation == OP_MOVE:
                shutil.move(str(source), str(target))
            else:
                shutil.copy2(str(source), str(target))

            # 5) 核对：目标存在 + 哈希一致
            if not target.is_file():
                raise RuntimeError("执行后目标文件不存在")
            target_hash = calculate_sha256(target)
            if target_hash != expected_hash:
                raise RuntimeError("执行后校验失败：目标文件与源文件哈希不一致")

            if operation == OP_MOVE:
                _update_media_path(item["media_id"], target)

            _log(
                operation,
                str(target),
                "success",
                f"源：{item['source_path']}；哈希核对一致",
            )
            stats["success"] += 1
            results.append({**item, "final_status": "success", "final_path": str(target.resolve())})
        except (OSError, RuntimeError, shutil.Error) as exc:
            _log(operation, item["source_path"], "failed", f"执行失败：{exc}")
            stats["failed"] += 1
            results.append({**item, "final_status": "failed", "final_path": None})

    return {
        "target_root": plan["target_root"],
        "operation": plan["operation"],
        "results": results,
        "stats": stats,
        "executed_at": datetime.now().isoformat(timespec="seconds"),
    }


# ==========================
# 操作日志查询
# ==========================

def list_operation_logs(limit: int = 200) -> list[dict]:
    """读取最近的文件操作日志，按时间倒序。"""
    init_database()
    with closing(get_connection()) as conn:
        rows = conn.execute(
            """
            SELECT id, operation_type, target_path, status, description, created_at
            FROM operation_logs
            ORDER BY id DESC
            LIMIT ?
            """,
            (int(limit),),
        ).fetchall()
    return [dict(row) for row in rows]
