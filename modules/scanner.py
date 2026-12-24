from pathlib import Path
import json
import os
import sqlite3
from itertools import islice
import cv2
from contextlib import closing
from config import IMAGE_EXTENSIONS, VIDEO_EXTENSIONS, THUMBNAIL_DIR
from database import get_connection, init_database
from modules.metadata_extractor import extract_metadata
from modules.duplicate_detector import calculate_file_hash
from modules.thumbnail_generator import create_thumbnail

MAX_SELECTION_FILES = 100


def validate_selection_size(paths):
    """Read at most one item beyond the limit and reject oversized batches."""
    selected = list(islice(iter(paths), MAX_SELECTION_FILES + 1))
    if len(selected) > MAX_SELECTION_FILES:
        raise ValueError(f"一次最多选择 {MAX_SELECTION_FILES} 个文件，请分批选择。")
    return selected


def scan_files(paths, *, incremental=False, record_history=False, folder=None, discovery_errors=()):
    """Index explicitly selected media paths, isolating errors per file."""
    paths = validate_selection_size(paths)
    init_database()
    result = {'success': 0, 'failed': len(discovery_errors), 'errors': list(discovery_errors),
              'ignored': 0, 'skipped': 0, 'new': 0, 'updated': 0}
    skipped_paths = []
    track = incremental or record_history
    with closing(get_connection()) as conn, conn:
        conn.execute('CREATE TABLE IF NOT EXISTS media_thumbnails (media_id INTEGER PRIMARY KEY REFERENCES media(id) ON DELETE CASCADE, thumbnail_path TEXT NOT NULL)')
        conn.execute('CREATE TABLE IF NOT EXISTS video_date_metadata (media_id INTEGER PRIMARY KEY REFERENCES media(id) ON DELETE CASCADE, creation_time TEXT, read_status TEXT NOT NULL)')
        conn.execute('''CREATE TABLE IF NOT EXISTS media_scan_state (
            media_id INTEGER PRIMARY KEY REFERENCES media(id) ON DELETE CASCADE,
            file_path TEXT NOT NULL, file_size INTEGER NOT NULL, mtime_ns INTEGER NOT NULL,
            sha256 TEXT NOT NULL
        )''')
        conn.execute('''CREATE TABLE IF NOT EXISTS scan_logs (
            id INTEGER PRIMARY KEY, folder TEXT, mode TEXT NOT NULL,
            status TEXT NOT NULL, selected_count INTEGER NOT NULL,
            summary TEXT, started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            finished_at TEXT
        )''')
        if track:
            conn.execute(
                '''UPDATE scan_logs SET status='aborted', finished_at=CURRENT_TIMESTAMP,
                   summary=COALESCE(summary, ?) WHERE status='running' ''',
                (json.dumps({'aborted': True, 'note': '上次扫描未正常结束（进程退出或页面关闭）'},
                            ensure_ascii=False),),
            )
        run_id = conn.execute(
            "INSERT INTO scan_logs (folder,mode,status,selected_count) VALUES (?,?,?,?)",
            (folder, 'incremental' if incremental else 'full', 'running', len(paths)),
        ).lastrowid if track else None
    for raw_path in paths:
        path = Path(raw_path)
        suffix = path.suffix.lower()
        kind = 'image' if suffix in IMAGE_EXTENSIONS else 'video' if suffix in VIDEO_EXTENSIONS else None
        if not kind:
            result['ignored'] += 1
            continue
        try:
            path = path.resolve()
            before = path.stat()
            with closing(get_connection()) as conn:
                previous = conn.execute('''
                    SELECT m.id, s.file_path AS indexed_path, s.file_size, s.mtime_ns, s.sha256, t.thumbnail_path
                    FROM media m
                    LEFT JOIN media_scan_state s ON s.media_id=m.id
                    LEFT JOIN media_thumbnails t ON t.media_id=m.id
                    WHERE m.file_path=?
                ''', (str(path),)).fetchone()
            if (incremental and previous and previous['indexed_path'] == str(path)
                    and previous['file_size'] == before.st_size
                    and previous['mtime_ns'] == before.st_mtime_ns
                    and previous['thumbnail_path'] and Path(previous['thumbnail_path']).is_file()):
                result['skipped'] += 1
                skipped_paths.append(str(path))
                continue

            data = extract_metadata(path, kind)
            thumb = create_thumbnail(path, kind, THUMBNAIL_DIR)
            digest = calculate_file_hash(path) if track else None
            after = path.stat()
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                raise ValueError('扫描时文件发生变化，请重扫')
            with closing(get_connection()) as conn, conn:
                conn.execute("""INSERT INTO media (file_path,file_name,file_type,file_size,width,height,duration,capture_time)
                    VALUES (:file_path,:file_name,:file_type,:file_size,:width,:height,:duration,:capture_time)
                    ON CONFLICT(file_path) DO UPDATE SET file_name=excluded.file_name,file_type=excluded.file_type,
                    file_size=excluded.file_size,width=excluded.width,height=excluded.height,duration=excluded.duration,
                    capture_time=CASE WHEN :keep_capture=1 THEN media.capture_time ELSE excluded.capture_time END""",
                    {**{'width': None, 'height': None, 'duration': None, 'capture_time': None}, **data,
                     'keep_capture': int(kind == 'video' and data.get('video_date_status') != 'read')})
                media_id = conn.execute('SELECT id FROM media WHERE file_path=?', (data['file_path'],)).fetchone()['id']
                conn.execute('INSERT OR REPLACE INTO media_thumbnails (media_id, thumbnail_path) VALUES (?, ?)', (media_id, thumb))
                if track:
                    conn.execute('''INSERT OR REPLACE INTO media_scan_state
                        (media_id,file_path,file_size,mtime_ns,sha256) VALUES (?,?,?,?,?)''',
                        (media_id, str(path), after.st_size, after.st_mtime_ns, digest))
                    conn.execute('''UPDATE media SET
                        quality_score=CASE WHEN file_hash=? THEN quality_score ELSE NULL END,
                        file_hash=? WHERE id=?''', (digest, digest, media_id))
                else:
                    conn.execute('DELETE FROM media_scan_state WHERE media_id=?', (media_id,))
                if kind == 'video':
                    conn.execute('''INSERT INTO video_date_metadata (media_id, creation_time, read_status) VALUES (?, ?, ?)
                        ON CONFLICT(media_id) DO UPDATE SET
                        creation_time=CASE WHEN excluded.read_status='read' THEN excluded.creation_time ELSE video_date_metadata.creation_time END,
                        read_status=excluded.read_status''',
                                 (media_id, data.get('video_creation_time'), data.get('video_date_status', 'probe_failed')))
            result['success'] += 1
            result['updated' if previous else 'new'] += 1
        except (OSError, ValueError, RuntimeError, sqlite3.Error, cv2.error) as exc:
            result['failed'] += 1
            result['errors'].append(f'{path}: {exc}')
    if track:
        with closing(get_connection()) as conn, conn:
            conn.execute('''UPDATE scan_logs SET status=?, summary=?, finished_at=CURRENT_TIMESTAMP
                WHERE id=?''', (
                'completed_with_errors' if result['failed'] else 'completed',
                json.dumps({**result, 'unchanged_paths': skipped_paths}, ensure_ascii=False), run_id,
            ))
    return result


def discover_folder(folder):
    """Collect a folder's files without changing or indexing them."""
    if not str(folder).strip():
        raise ValueError('请输入文件夹路径')
    root = Path(folder).expanduser().resolve()
    if not root.is_dir():
        raise ValueError('文件夹不存在或无法访问')
    paths, errors = [], []
    for directory, dirs, files in os.walk(root, onerror=lambda error: errors.append(str(error))):
        dirs[:] = [name for name in dirs if not (Path(directory) / name).resolve().is_relative_to(THUMBNAIL_DIR.resolve())]
        for name in sorted(files, key=str.casefold):
            paths.append(str(Path(directory) / name))
            if len(paths) > MAX_SELECTION_FILES:
                raise ValueError(f"文件夹及子文件夹超过 {MAX_SELECTION_FILES} 个文件，请选择较小的文件夹或分批选择文件。")
    return paths, errors


def scan_folder(folder, *, incremental=False, record_history=False):
    paths, errors = discover_folder(folder)
    return scan_files(paths, incremental=incremental, record_history=record_history,
                      folder=str(Path(folder).expanduser().resolve()), discovery_errors=errors)


def list_scan_runs(limit=10):
    """Return the newest scan records if the library has been scanned before."""
    init_database()
    with closing(get_connection()) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='scan_logs' AND type='table'").fetchone():
            return []
        return [dict(row) for row in conn.execute(
            'SELECT * FROM scan_logs ORDER BY id DESC LIMIT ?', (limit,),
        )]
