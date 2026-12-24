from datetime import datetime
from pathlib import Path
import json
import shutil
import struct
import subprocess
import cv2
from PIL import Image


def extract_video_dates(path):
    """Return explicitly labelled recording time and separate creation metadata."""
    executable = shutil.which("ffprobe")
    if not executable:
        try:
            from pymediainfo import MediaInfo
            media = MediaInfo.parse(str(path))
            tracks = [t for t in media.tracks if t.track_type in ('General', 'Video')]
            if not tracks:
                return {"video_date_status": "probe_failed"}

            def read_date(name):
                for track in tracks:
                    value = getattr(track, name, None)
                    if not isinstance(value, str):
                        continue
                    value = value.strip()
                    if value.startswith('UTC '):
                        value = value[4:] + '+00:00'
                    try:
                        date = datetime.fromisoformat(value.replace('Z', '+00:00'))
                        if date.year >= 1970:
                            return date.isoformat(sep=' ', timespec='seconds')
                    except ValueError:
                        continue
                return None

            return {"video_date_status": "read", "capture_time": read_date('recorded_date'),
                    "video_creation_time": None}
        except (ImportError, OSError, RuntimeError, ValueError, AttributeError):
            return {"video_date_status": "ffprobe_unavailable"}
    try:
        result = subprocess.run(
            [executable, "-v", "error", "-show_entries", "format_tags:stream=codec_type:stream_tags",
             "-of", "json", str(path)],
            capture_output=True, check=True, timeout=15,
            creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0,
        )
        metadata = json.loads(result.stdout.decode("utf-8-sig"))
        tags = [metadata.get("format", {}).get("tags", {})]
        tags.extend(stream.get("tags", {}) for stream in metadata.get("streams", [])
                    if stream.get("codec_type") == "video")
        recording = None
        creation = None
        for group in tags:
            for key, value in group.items():
                key = key.lower()
                if not isinstance(value, str):
                    continue
                try:
                    parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
                except ValueError:
                    continue
                if parsed.year < 1970:
                    continue
                date = parsed.isoformat(sep=" ", timespec="seconds")
                if key in ("date_recorded", "recording_time", "recording_date"):
                    recording = recording or date
                elif key in ("com.apple.quicktime.creationdate", "creation_time"):
                    creation = creation or date
        return {"video_date_status": "read", "capture_time": recording, "video_creation_time": creation}
    except (OSError, subprocess.SubprocessError, UnicodeError, ValueError, AttributeError):
        return {"video_date_status": "probe_failed"}


def _ifd1_capture_time(raw_exif):
    """从 EXIF 原始字节的 IFD1（缩略图目录）读取 tag 306 DateTime。

    微信等转发工具可能删掉 Exif IFD 里的 DateTimeOriginal，只在 IFD1 留下
    日期，并把字符串截成分钟精度、却保留原来的字节数，Pillow 会丢掉该条目。
    这里按可用字节宽容读取，返回 (datetime, 是否带秒)；失败返回 None。
    """
    if not raw_exif:
        return None
    try:
        start = raw_exif.find(b'Exif\x00\x00')
        tiff = raw_exif[start + 6:] if start >= 0 else raw_exif
        if tiff[:2] == b'II':
            endian = '<'
        elif tiff[:2] == b'MM':
            endian = '>'
        else:
            return None
        if len(tiff) < 8:
            return None
        ifd0 = struct.unpack(endian + 'I', tiff[4:8])[0]
        if ifd0 + 2 > len(tiff):
            return None
        count0 = struct.unpack(endian + 'H', tiff[ifd0:ifd0 + 2])[0]
        next_pos = ifd0 + 2 + count0 * 12
        if next_pos + 4 > len(tiff):
            return None
        ifd1 = struct.unpack(endian + 'I', tiff[next_pos:next_pos + 4])[0]
        if not ifd1 or ifd1 + 2 > len(tiff):
            return None
        count1 = struct.unpack(endian + 'H', tiff[ifd1:ifd1 + 2])[0]
        for index in range(count1):
            entry_pos = ifd1 + 2 + index * 12
            entry = tiff[entry_pos:entry_pos + 12]
            if len(entry) < 12:
                break
            tag, field_type, count = struct.unpack(endian + 'HHI', entry[:8])
            if tag != 306 or field_type != 2 or count == 0 or count > 64:
                continue
            if count <= 4:
                raw_value = entry[8:8 + count]
            else:
                value_pos = struct.unpack(endian + 'I', entry[8:12])[0]
                if value_pos >= len(tiff):
                    continue
                raw_value = tiff[value_pos:value_pos + count]
            text = raw_value.split(b'\x00', 1)[0].decode('ascii', 'ignore').strip()
            for fmt in ('%Y:%m:%d %H:%M:%S', '%Y:%m:%d %H:%M'):
                try:
                    parsed = datetime.strptime(text, fmt)
                except ValueError:
                    continue
                if 1970 <= parsed.year <= 2100:
                    return parsed, fmt.endswith('%S')
        return None
    except (struct.error, IndexError, ValueError, UnicodeError):
        return None


def extract_metadata(path, kind):
    path = Path(path)
    info = {'file_path': str(path.resolve()), 'file_name': path.name,
            'file_type': kind, 'file_size': path.stat().st_size}
    if kind == 'image':
        with Image.open(path) as image:
            info['width'], info['height'] = image.size
            exif = image.getexif()
            # DateTimeOriginal is capture time; DateTime may be an edit time.
            date = exif.get(36867) or exif.get_ifd(34665).get(36867)
            if date:
                try:
                    info['capture_time'] = datetime.strptime(str(date), '%Y:%m:%d %H:%M:%S').isoformat(' ')
                except ValueError:
                    pass
            else:
                # 部分微信转发图只剩缩略图目录里的时间，作为低优先级兜底。
                fallback = _ifd1_capture_time(image.info.get('exif'))
                if fallback:
                    parsed, has_seconds = fallback
                    info['capture_time'] = parsed.isoformat(
                        ' ', timespec='seconds' if has_seconds else 'minutes')
        with Image.open(path) as image:
            image.verify()
    else:
        video = cv2.VideoCapture(str(path))
        try:
            if not video.isOpened():
                raise ValueError('无法读取视频')
            info['width'] = int(video.get(cv2.CAP_PROP_FRAME_WIDTH))
            info['height'] = int(video.get(cv2.CAP_PROP_FRAME_HEIGHT))
            fps = video.get(cv2.CAP_PROP_FPS)
            if fps > 0:
                info['duration'] = video.get(cv2.CAP_PROP_FRAME_COUNT) / fps
        finally:
            video.release()
        info.update(extract_video_dates(path))
    return info
