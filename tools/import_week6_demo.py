"""准备并导入第 6 周选片对比演示素材到项目本地数据库。

用途：
1. 基于仓库真实照片 ``test_images/ybw1.jpg`` 在 ``demo-media/同场景选片对比/`` 中确定性生成
   三张同场景受控对照样本（清晰原图、对焦模糊、整体偏暗），用于验证第 6 周 F15 选片评分；
2. 将素材及 ``test_images/ybw1.jpg``、``test_images/ybw2.jpg``（``真实人像合照`` 组）
   以当前机器的本地绝对路径幂等写入 ``data/organizer.db``；
3. 若现有数据库中存在指向临时 ``scratch/same_scene_demo`` 的旧路径，自动切换为项目内
   ``demo-media/同场景选片对比/`` 路径，不依赖任何个人临时目录，也不修改原有真实照片路径。

用法（换机或重新初始化演示库时可执行）：
    python tools/import_week6_demo.py
"""

from __future__ import annotations

import argparse
from contextlib import closing
import hashlib
from pathlib import Path
import sys

from PIL import Image, ImageEnhance, ImageFilter, ImageOps

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import database
from modules.quality_scorer import score_group_photos


CONTROLLED_GROUP_NAME = "同场景选片对比"
REAL_PORTRAIT_GROUP_NAME = "真实人像合照"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def ensure_controlled_same_scene_samples(
    source_photo: Path,
    target_dir: Path,
    *,
    force: bool = False,
) -> list[dict]:
    """从真实照片确定性派生清晰 / 模糊 / 偏暗三张受控演示样本。"""
    if not source_photo.is_file():
        raise FileNotFoundError(f"缺少源照片：{source_photo}")

    target_dir.mkdir(parents=True, exist_ok=True)
    specs = [
        ("01_清晰原图.jpg", "sharp"),
        ("02_对焦模糊.jpg", "blur"),
        ("03_整体偏暗.jpg", "dark"),
    ]

    with Image.open(source_photo) as raw_img:
        base = ImageOps.exif_transpose(raw_img).convert("RGB")
        variants = {
            "sharp": base,
            "blur": base.filter(ImageFilter.GaussianBlur(radius=6.0)),
            "dark": ImageEnhance.Brightness(base).enhance(0.32),
        }

        outputs = []
        for fname, kind in specs:
            out_path = (target_dir / fname).resolve()
            if force or not out_path.is_file():
                variants[kind].save(out_path, format="JPEG", quality=92)
            with Image.open(out_path) as check_img:
                w, h = check_img.size
            outputs.append(
                {
                    "file_name": fname,
                    "file_path": str(out_path),
                    "width": int(w),
                    "height": int(h),
                    "file_size": int(out_path.stat().st_size),
                    "file_hash": _sha256_file(out_path),
                }
            )
    return outputs


def _ensure_group(conn, group_name: str, group_type: str) -> int:
    row = conn.execute(
        "SELECT group_id FROM photo_groups WHERE group_name = ? ORDER BY group_id ASC LIMIT 1",
        (group_name,),
    ).fetchone()
    if row is not None:
        return int(row["group_id"])
    cur = conn.execute(
        "INSERT INTO photo_groups (group_name, group_type) VALUES (?, ?)",
        (group_name, group_type),
    )
    return int(cur.lastrowid)


def _upsert_demo_media(conn, entry: dict) -> int:
    """按项目内路径或既有临时路径幂等登记演示文件；绝不覆盖无关真实照片。"""
    new_path = str(Path(entry["file_path"]).resolve())
    row = conn.execute("SELECT id, file_path FROM media WHERE file_path = ?", (new_path,)).fetchone()
    if row is None:
        # 迁移历史指向 scratch/same_scene_demo 的旧演示记录，保留其原有偏好与分组关联
        legacy = conn.execute(
            """
            SELECT id, file_path FROM media
            WHERE file_name = ? AND (file_path LIKE '%scratch%same_scene_demo%' OR file_path LIKE '%same_scene_demo%')
            ORDER BY id ASC LIMIT 1
            """,
            (entry["file_name"],),
        ).fetchone()
        if legacy is not None:
            conn.execute(
                """
                UPDATE media
                SET file_path = ?, file_size = ?, width = ?, height = ?, file_hash = ?
                WHERE id = ?
                """,
                (
                    new_path,
                    entry["file_size"],
                    entry["width"],
                    entry["height"],
                    entry["file_hash"],
                    int(legacy["id"]),
                ),
            )
            return int(legacy["id"])

        cur = conn.execute(
            """
            INSERT INTO media (
                file_path, file_name, file_type, file_size,
                width, height, file_hash, is_generated
            )
            VALUES (?, ?, 'image', ?, ?, ?, ?, 0)
            """,
            (
                new_path,
                entry["file_name"],
                entry["file_size"],
                entry["width"],
                entry["height"],
                entry["file_hash"],
            ),
        )
        return int(cur.lastrowid)

    return int(row["id"])


def _attach_to_group(conn, group_id: int, media_id: int, relation_type: str) -> None:
    exists = conn.execute(
        "SELECT 1 FROM photo_group_items WHERE group_id = ? AND media_id = ?",
        (group_id, media_id),
    ).fetchone()
    if exists is None:
        conn.execute(
            "INSERT INTO photo_group_items (group_id, media_id, relation_type) VALUES (?, ?, ?)",
            (group_id, media_id, relation_type),
        )


def import_demo_groups(*, force_regen: bool = False) -> dict:
    """整理演示素材并写入当前本地数据库。"""
    database.init_database()

    source_ybw1 = (ROOT_DIR / "test_images" / "ybw1.jpg").resolve()
    source_ybw2 = (ROOT_DIR / "test_images" / "ybw2.jpg").resolve()
    controlled_dir = (ROOT_DIR / "demo-media" / CONTROLLED_GROUP_NAME).resolve()

    controlled_entries = ensure_controlled_same_scene_samples(
        source_ybw1,
        controlled_dir,
        force=force_regen,
    )

    real_entries = []
    for p in (source_ybw1, source_ybw2):
        if p.is_file():
            with Image.open(p) as im:
                im_rot = ImageOps.exif_transpose(im)
                w, h = im_rot.size
            real_entries.append(
                {
                    "file_name": p.name,
                    "file_path": str(p),
                    "width": int(w),
                    "height": int(h),
                    "file_size": int(p.stat().st_size),
                    "file_hash": _sha256_file(p),
                }
            )

    with closing(database.get_connection()) as conn:
        conn.isolation_level = None
        conn.execute("BEGIN IMMEDIATE")
        try:
            ctrl_gid = _ensure_group(conn, CONTROLLED_GROUP_NAME, "manual")
            ctrl_ids = []
            for entry in controlled_entries:
                mid = _upsert_demo_media(conn, entry)
                _attach_to_group(conn, ctrl_gid, mid, "manual")
                ctrl_ids.append(mid)

            real_gid = None
            real_ids = []
            if len(real_entries) >= 2:
                real_gid = _ensure_group(conn, REAL_PORTRAIT_GROUP_NAME, "manual")
                for entry in real_entries:
                    mid = _upsert_demo_media(conn, entry)
                    _attach_to_group(conn, real_gid, mid, "manual")
                    real_ids.append(mid)
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise

    # 刷入技术评分，保证页面打开即可查看受控样本对比效果
    ctrl_members = database.get_photo_group_items(ctrl_gid)
    score_group_photos(ctrl_members, force=force_regen)
    if real_gid is not None:
        score_group_photos(database.get_photo_group_items(real_gid), force=False)

    return {
        "controlled_group_id": ctrl_gid,
        "controlled_dir": str(controlled_dir),
        "controlled_media_ids": ctrl_ids,
        "real_group_id": real_gid,
        "real_media_ids": real_ids,
    }


def main():
    parser = argparse.ArgumentParser(description="准备并导入第 6 周选片对比演示素材")
    parser.add_argument("--force", action="store_true", help="重新生成受控样本文件并重算技术分")
    args = parser.parse_args()

    result = import_demo_groups(force_regen=args.force)
    print(f"已整理受控选片演示目录：{result['controlled_dir']}")
    print(f"受控演示组「{CONTROLLED_GROUP_NAME}」group_id={result['controlled_group_id']}，成员={result['controlled_media_ids']}")
    if result["real_group_id"] is not None:
        print(f"真实人像组「{REAL_PORTRAIT_GROUP_NAME}」group_id={result['real_group_id']}，成员={result['real_media_ids']}")


if __name__ == "__main__":
    main()
