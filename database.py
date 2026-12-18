
import sqlite3
import hashlib
from pathlib import Path
from dataclasses import asdict, is_dataclass

from config import DATABASE_PATH

def calculate_file_hash(file_path):
    """
    使用 SHA-256 计算文件哈希值
    用于检测完全重复的文件
    """
    sha256 = hashlib.sha256()

    try:
        with open(file_path, "rb") as f:
            while True:
                chunk = f.read(4096)

                if not chunk:
                    break

                sha256.update(chunk)

        return sha256.hexdigest()

    except (OSError, IOError):
        return None

def get_connection():
    """获取数据库连接"""
    conn = sqlite3.connect(str(DATABASE_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _get_columns(cursor, table_name):
    """获取指定数据表的字段"""
    cursor.execute(f"PRAGMA table_info({table_name})")
    return {row["name"] for row in cursor.fetchall()}


def init_database():
    """初始化数据库，并兼容旧版 media 表"""

    conn = get_connection()
    cursor = conn.cursor()

    try:
        # 1. 媒体文件表
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS media (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_path TEXT NOT NULL UNIQUE,
                file_name TEXT NOT NULL,
                file_type TEXT NOT NULL,
                file_size INTEGER NOT NULL DEFAULT 0,
                width INTEGER,
                height INTEGER,
                duration REAL,
                capture_time TEXT,
                file_hash TEXT,
                similarity_group TEXT,
                quality_score REAL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 兼容旧版数据库：为 media 表补充新字段
        media_columns = _get_columns(cursor, "media")

        if "is_generated" not in media_columns:
            cursor.execute("""
                ALTER TABLE media
                ADD COLUMN is_generated INTEGER NOT NULL DEFAULT 0
            """)

        if "source_composition_id" not in media_columns:
            cursor.execute("""
                ALTER TABLE media
                ADD COLUMN source_composition_id INTEGER
            """)

        # 2. 照片组表
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS photo_groups (
                group_id INTEGER PRIMARY KEY AUTOINCREMENT,
                group_name TEXT NOT NULL,
                group_type TEXT NOT NULL DEFAULT 'burst',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 3. 照片组成员关联表
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS photo_group_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                group_id INTEGER NOT NULL,
                media_id INTEGER NOT NULL,
                relation_type TEXT DEFAULT 'similar',
                disposition TEXT NOT NULL DEFAULT 'unset',

                FOREIGN KEY (group_id)
                    REFERENCES photo_groups(group_id)
                    ON DELETE CASCADE,

                FOREIGN KEY (media_id)
                    REFERENCES media(id)
                    ON DELETE CASCADE,

                UNIQUE(group_id, media_id)
            )
        """)

        # 兼容旧版数据库：为 photo_group_items 补充第 7 周人工处置标记
        group_item_columns = _get_columns(cursor, "photo_group_items")
        if "disposition" not in group_item_columns:
            cursor.execute("""
                ALTER TABLE photo_group_items
                ADD COLUMN disposition TEXT NOT NULL DEFAULT 'unset'
            """)

        # 4. AI 合成任务表
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS ai_compositions (
                composition_id INTEGER PRIMARY KEY AUTOINCREMENT,
                group_id INTEGER NOT NULL,
                mode TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                output_path TEXT,
                prompt TEXT,
                model_name TEXT,
                error_message TEXT,
                version_no INTEGER NOT NULL DEFAULT 1,
                parent_composition_id INTEGER,
                operation_type TEXT NOT NULL DEFAULT 'fusion',
                user_instruction TEXT NOT NULL DEFAULT '',
                params_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,

                FOREIGN KEY (group_id)
                    REFERENCES photo_groups(group_id),
                FOREIGN KEY (parent_composition_id)
                    REFERENCES ai_compositions(composition_id)
            )
        """)

        # 兼容旧版数据库：为 ai_compositions 补充版本链与结构化参数字段
        comp_columns = _get_columns(cursor, "ai_compositions")
        if "version_no" not in comp_columns:
            cursor.execute("""
                ALTER TABLE ai_compositions
                ADD COLUMN version_no INTEGER NOT NULL DEFAULT 1
            """)
        if "parent_composition_id" not in comp_columns:
            cursor.execute("""
                ALTER TABLE ai_compositions
                ADD COLUMN parent_composition_id INTEGER
            """)
        if "operation_type" not in comp_columns:
            cursor.execute("""
                ALTER TABLE ai_compositions
                ADD COLUMN operation_type TEXT NOT NULL DEFAULT 'fusion'
            """)
        if "user_instruction" not in comp_columns:
            cursor.execute("""
                ALTER TABLE ai_compositions
                ADD COLUMN user_instruction TEXT NOT NULL DEFAULT ''
            """)
        if "params_json" not in comp_columns:
            cursor.execute("""
                ALTER TABLE ai_compositions
                ADD COLUMN params_json TEXT NOT NULL DEFAULT '{}'
            """)

        cursor.execute("""
            UPDATE ai_compositions
            SET version_no = 1
            WHERE version_no IS NULL OR version_no < 1
        """)
        cursor.execute("""
            UPDATE ai_compositions
            SET operation_type = 'fusion'
            WHERE operation_type IS NULL OR operation_type = ''
        """)
        cursor.execute("""
            UPDATE ai_compositions
            SET user_instruction = ''
            WHERE user_instruction IS NULL
        """)
        cursor.execute("""
            UPDATE ai_compositions
            SET params_json = '{}'
            WHERE params_json IS NULL OR params_json = ''
        """)
        cursor.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_ai_compositions_active_parent
            ON ai_compositions(parent_composition_id)
            WHERE parent_composition_id IS NOT NULL AND status != 'failed'
        """)

        # 5. AI 合成来源表
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS composition_sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                composition_id INTEGER NOT NULL,
                media_id INTEGER NOT NULL,
                feature_type TEXT NOT NULL,
                is_selected INTEGER NOT NULL DEFAULT 1,

                FOREIGN KEY (composition_id)
                    REFERENCES ai_compositions(composition_id)
                    ON DELETE CASCADE,

                FOREIGN KEY (media_id)
                    REFERENCES media(id)
            )
        """)

        # 6. 文件操作日志表
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS operation_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                operation_type TEXT NOT NULL,
                target_path TEXT NOT NULL,
                status TEXT NOT NULL,
                description TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 7. 照片技术质量评分明细表（第6周 F15）
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS photo_quality_details (
                media_id INTEGER PRIMARY KEY REFERENCES media(id) ON DELETE CASCADE,
                source_size INTEGER NOT NULL,
                source_mtime_ns INTEGER NOT NULL,
                algorithm TEXT NOT NULL,
                details TEXT NOT NULL,
                analyzed_at TEXT NOT NULL
            )
        """)

        # 8. 用户选片偏好表（第6周 F16）
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS user_preferences (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                target_key TEXT NOT NULL UNIQUE,
                media_id INTEGER UNIQUE,
                is_favorite INTEGER NOT NULL DEFAULT 0,
                selection_status TEXT NOT NULL DEFAULT 'unset',
                preferred_role TEXT NOT NULL DEFAULT '',
                preference_note TEXT NOT NULL DEFAULT '',
                explicit_settings TEXT NOT NULL DEFAULT '{}',
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

                FOREIGN KEY (media_id)
                    REFERENCES media(id)
                    ON DELETE CASCADE
            )
        """)

        conn.commit()
        print("数据库初始化成功！")

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


def insert_media(media):
    """插入媒体记录，兼容 dataclass 和 dict"""

    if is_dataclass(media):
        data = asdict(media)
    else:
        data = dict(media)

    allowed_columns = {
        "file_path", "file_name", "file_type", "file_size",
        "width", "height", "duration", "capture_time",
        "file_hash", "similarity_group", "quality_score",
        "created_at", "is_generated", "source_composition_id"
    }

    data = {
        key: value
        for key, value in data.items()
        if key in allowed_columns and value is not None
    }

    if not data.get("file_path"):
        raise ValueError("媒体文件路径不能为空")

    if not data.get("file_name"):
        raise ValueError("媒体文件名不能为空")

    if not data.get("file_type"):
        raise ValueError("媒体文件类型不能为空")

    columns = list(data.keys())
    placeholders = ", ".join(["?"] * len(columns))
    column_sql = ", ".join(columns)

    sql = f"""
        INSERT OR IGNORE INTO media ({column_sql})
        VALUES ({placeholders})
    """

    conn = get_connection()

    try:
        cursor = conn.cursor()
        cursor.execute(sql, [data[column] for column in columns])
        conn.commit()
        return cursor.lastrowid

    finally:
        conn.close()


def get_all_media():
    """查询所有媒体"""
    conn = get_connection()

    try:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM media ORDER BY id DESC")
        return cursor.fetchall()

    finally:
        conn.close()


def delete_media_by_path(file_path):
    """根据路径删除媒体数据库记录"""
    conn = get_connection()

    try:
        cursor = conn.cursor()
        cursor.execute(
            "DELETE FROM media WHERE file_path = ?",
            (file_path,)
        )
        conn.commit()
        return cursor.rowcount

    finally:
        conn.close()


def delete_media_by_id(media_id):
    """根据 ID 移出单条媒体索引记录（不改动磁盘原文件，兼容所有关联外键）"""
    conn = get_connection()

    try:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM composition_sources WHERE media_id = ?", (media_id,))
        cursor.execute("DELETE FROM media WHERE id = ?", (media_id,))
        deleted = cursor.rowcount
        conn.commit()
        return deleted
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def clear_media_index():
    """清空媒体索引及派生分析记录（不改动磁盘原文件）"""
    conn = get_connection()

    try:
        cursor = conn.cursor()
        existing = {
            row[0]
            for row in cursor.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        cleared = (
            cursor.execute("SELECT COUNT(*) FROM media").fetchone()[0]
            if "media" in existing
            else 0
        )
        for table in (
            "composition_sources",
            "ai_compositions",
            "photo_group_items",
            "photo_groups",
            "duplicate_group_items",
            "duplicate_groups",
            "similarity_group_items",
            "similarity_groups",
            "similarity_pairs",
            "photo_quality_details",
            "media_thumbnails",
            "video_date_metadata",
            "media_scan_state",
            "scan_logs",
        ):
            if table in existing:
                cursor.execute(f"DELETE FROM {table}")
        if "user_preferences" in existing:
            cursor.execute("DELETE FROM user_preferences WHERE media_id IS NOT NULL")
        if "media" in existing:
            cursor.execute("DELETE FROM media")
        conn.commit()
        return cleared
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def create_photo_group(group_name, group_type="burst"):
    """创建照片组"""
    conn = get_connection()

    try:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO photo_groups (group_name, group_type)
            VALUES (?, ?)
        """, (group_name, group_type))

        conn.commit()
        return cursor.lastrowid

    finally:
        conn.close()


def add_photo_to_group(group_id, media_id, relation_type="similar"):
    """将照片加入照片组"""
    conn = get_connection()

    try:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT OR IGNORE INTO photo_group_items
            (group_id, media_id, relation_type)
            VALUES (?, ?, ?)
        """, (group_id, media_id, relation_type))

        conn.commit()
        return cursor.rowcount

    finally:
        conn.close()


def get_photo_group_items(group_id):
    """查询照片组中的所有照片"""
    conn = get_connection()

    try:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT media.*
            FROM media
            INNER JOIN photo_group_items
                ON media.id = photo_group_items.media_id
            WHERE photo_group_items.group_id = ?
            ORDER BY media.id
        """, (group_id,))

        return cursor.fetchall()

    finally:
        conn.close()


def create_ai_composition(
    group_id,
    mode,
    prompt=None,
    model_name=None,
    version_no=1,
    parent_composition_id=None,
    operation_type="fusion",
    user_instruction="",
    params_json="{}",
):
    """创建 AI 合成任务"""

    if mode not in ("automatic", "manual"):
        raise ValueError("合成模式必须是 automatic 或 manual")
    if int(version_no) < 1:
        raise ValueError("版本号必须大于等于 1")

    conn = get_connection()

    try:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO ai_compositions (
                group_id, mode, prompt, model_name, version_no,
                parent_composition_id, operation_type, user_instruction, params_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            group_id,
            mode,
            prompt,
            model_name,
            int(version_no),
            parent_composition_id,
            operation_type or "fusion",
            user_instruction or "",
            params_json or "{}",
        ))

        conn.commit()
        return cursor.lastrowid

    finally:
        conn.close()


def add_composition_source(
    composition_id,
    media_id,
    feature_type,
    is_selected=True
):
    """记录参与合成的原始照片及其作用"""

    conn = get_connection()

    try:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO composition_sources
            (composition_id, media_id, feature_type, is_selected)
            VALUES (?, ?, ?, ?)
        """, (
            composition_id,
            media_id,
            feature_type,
            int(is_selected)
        ))

        conn.commit()
        return cursor.lastrowid

    finally:
        conn.close()


def update_composition_status(
    composition_id,
    status,
    output_path=None,
    error_message=None
):
    """更新 AI 合成任务状态"""

    allowed_status = {
        "pending", "processing", "completed", "failed"
    }

    if status not in allowed_status:
        raise ValueError("不支持的合成任务状态")

    conn = get_connection()

    try:
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE ai_compositions
            SET status = ?,
                output_path = ?,
                error_message = ?
            WHERE composition_id = ?
        """, (
            status,
            output_path,
            error_message,
            composition_id
        ))

        conn.commit()
        return cursor.rowcount

    finally:
        conn.close()


def add_operation_log(
    operation_type,
    target_path,
    status,
    description=None
):
    """记录文件操作日志"""

    conn = get_connection()

    try:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO operation_logs
            (operation_type, target_path, status, description)
            VALUES (?, ?, ?, ?)
        """, (
            operation_type,
            target_path,
            status,
            description
        ))

        conn.commit()
        return cursor.lastrowid

    finally:
        conn.close()

DISPOSITION_KEEP = "keep"
DISPOSITION_DELETE = "delete"
DISPOSITION_UNSET = "unset"
DISPOSITION_VALUES = (DISPOSITION_UNSET, DISPOSITION_KEEP, DISPOSITION_DELETE)


def set_group_item_disposition(group_id, media_id, disposition):
    """标记某照片组成员的人工处置意向（保留/待删），只改标记不碰文件。"""
    if disposition not in DISPOSITION_VALUES:
        raise ValueError(f"disposition 必须是 {DISPOSITION_VALUES} 之一")

    conn = get_connection()
    try:
        cursor = conn.execute(
            """
            UPDATE photo_group_items
            SET disposition = ?
            WHERE group_id = ? AND media_id = ?
            """,
            (disposition, int(group_id), int(media_id)),
        )
        if cursor.rowcount == 0:
            raise ValueError("该照片不在指定照片组中，无法标记")
        conn.commit()
        return cursor.rowcount
    finally:
        conn.close()


def get_group_dispositions(group_id):
    """读取一个照片组内全部成员的人工处置标记。"""
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT media.id AS media_id, media.file_name, media.file_path,
                   media.is_generated, photo_group_items.disposition
            FROM photo_group_items
            INNER JOIN media ON media.id = photo_group_items.media_id
            WHERE photo_group_items.group_id = ?
            ORDER BY media.id
            """,
            (int(group_id),),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def save_duplicate_hashes():
    """
    将图片 SHA-256 保存到数据库 media 表
    """

    conn = get_connection()

    try:
        rows = conn.execute(
            "SELECT id, file_path FROM media WHERE file_type='image'"
        ).fetchall()

        for row in rows:

            file_hash = calculate_file_hash(row["file_path"])

            if file_hash is None:
                continue

            conn.execute(
                "UPDATE media SET file_hash=? WHERE id=?",
                (file_hash, row["id"])
            )

        conn.commit()

    finally:
        conn.close()


if __name__ == "__main__":
    init_database()

