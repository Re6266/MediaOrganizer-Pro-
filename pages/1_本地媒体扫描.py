from contextlib import closing
import importlib
from pathlib import Path
import string
import sys

import streamlit as st
from database import get_connection, get_all_media, init_database
from modules.scanner import scan_folder
import modules.folder_dialog as folder_dialog
from modules.ui_theme import apply_theme, page_header, section_label

# 若 Streamlit 进程在更新前启动，页面刷新时同步重载选择器模块
if getattr(folder_dialog, "FOLDER_DIALOG_REV", 0) < 2:
    folder_dialog = importlib.reload(folder_dialog)
choose_folder = folder_dialog.choose_folder

apply_theme("本地媒体扫描", "📂")
page_header(
    "STEP 01 · 建立索引",
    "本地媒体扫描",
    "选择文件夹，扫描其中的图片和视频。原始文件不会被移动或修改。",
)


def _list_available_roots() -> list[Path]:
    if sys.platform == "win32":
        roots = [Path(f"{d}:\\") for d in string.ascii_uppercase if Path(f"{d}:\\").exists()]
        if roots:
            return roots
    return [Path.home()]


def _safe_subdirs(directory: Path) -> list[Path]:
    try:
        dirs = [
            p for p in directory.iterdir()
            if p.is_dir() and not p.name.startswith(".") and p.name not in ("$Recycle.Bin", "System Volume Information")
        ]
        return sorted(dirs, key=lambda p: p.name.lower())
    except OSError:
        return []


def _set_web_browse_dir(target: Path):
    st.session_state["web_browse_dir"] = str(target.resolve())


def _apply_web_selected_dir(target: Path):
    resolved = str(target.resolve())
    st.session_state["web_browse_dir"] = resolved
    st.session_state["scan_folder_path"] = resolved
    st.session_state["web_browse_open"] = False


section_label("选择来源", "支持子文件夹递归扫描")

project_demo_dir = Path(__file__).resolve().parent.parent / "demo-media"
default_browse_dir = project_demo_dir if project_demo_dir.is_dir() else Path(__file__).resolve().parent.parent
if "web_browse_dir" not in st.session_state or not Path(st.session_state["web_browse_dir"]).is_dir():
    st.session_state["web_browse_dir"] = str(default_browse_dir.resolve())
if "web_browse_open" not in st.session_state:
    st.session_state["web_browse_open"] = False

pick_col1, pick_col2, _ = st.columns([1.2, 1.4, 3.0], vertical_alignment="center")
if pick_col1.button("选择文件夹", use_container_width=True):
    try:
        selected = choose_folder()
        if selected:
            st.session_state["scan_folder_path"] = selected
    except (OSError, RuntimeError, UnicodeError) as exc:
        st.error(str(exc))

if pick_col2.button(
    "收起目录浏览" if st.session_state["web_browse_open"] else "网页内浏览目录",
    key="web_dir_toggle",
    use_container_width=True,
):
    st.session_state["web_browse_open"] = not st.session_state["web_browse_open"]
    st.rerun()

if st.session_state["web_browse_open"]:
    with st.container(border=True):
        cur_dir = Path(st.session_state["web_browse_dir"])
        if not cur_dir.is_dir():
            cur_dir = default_browse_dir.resolve()
            st.session_state["web_browse_dir"] = str(cur_dir)

        st.caption(f"当前位置：`{cur_dir}`")
        nav_cols = st.columns(3)
        nav_cols[0].button(
            "上级目录",
            key="web_dir_up",
            disabled=cur_dir.parent == cur_dir,
            on_click=_set_web_browse_dir,
            args=(cur_dir.parent,),
            use_container_width=True,
        )
        nav_cols[1].button(
            "示例目录",
            key="web_dir_demo",
            disabled=not default_browse_dir.is_dir(),
            on_click=_set_web_browse_dir,
            args=(default_browse_dir,),
            use_container_width=True,
        )
        nav_cols[2].button(
            "用户目录",
            key="web_dir_home",
            on_click=_set_web_browse_dir,
            args=(Path.home(),),
            use_container_width=True,
        )

        roots = _list_available_roots()
        if len(roots) > 1:
            root_strs = [str(r) for r in roots]
            cur_drive = str(cur_dir.anchor) if cur_dir.anchor in root_strs else root_strs[0]
            picked_root = st.selectbox(
                "切换磁盘",
                root_strs,
                index=root_strs.index(cur_drive),
                key="web_dir_drive_sel",
            )
            if picked_root != cur_dir.anchor:
                if st.button(f"进入 {picked_root}", key="web_dir_go_drive", use_container_width=True):
                    _set_web_browse_dir(Path(picked_root))
                    st.rerun()

        subdirs = _safe_subdirs(cur_dir)
        if subdirs:
            sub_pick = st.selectbox(
                "进入子目录",
                subdirs,
                format_func=lambda p: p.name,
                key="web_dir_sub_sel",
            )
            sub_c1, sub_c2 = st.columns(2)
            sub_c1.button(
                "打开子目录",
                key="web_dir_enter_sub",
                on_click=_set_web_browse_dir,
                args=(sub_pick,),
                use_container_width=True,
            )
            sub_c2.button(
                "选定该子目录",
                type="primary",
                key="web_dir_use_sub",
                on_click=_apply_web_selected_dir,
                args=(sub_pick,),
                use_container_width=True,
            )
        else:
            st.caption("该目录下没有更深层子文件夹。")

        st.button(
            "选定当前目录",
            type="primary",
            key="web_dir_use_curr",
            on_click=_apply_web_selected_dir,
            args=(cur_dir,),
            use_container_width=True,
        )

folder = st.text_input('文件夹路径', key='scan_folder_path', placeholder='选择文件夹，或在这里输入路径')
if st.button('开始扫描', type='primary'):
    try:
        with st.spinner('正在扫描，请稍候……'):
            result = scan_folder(folder)
        st.success(f"扫描完成：成功 {result['success']} 个，失败 {result['failed']} 个。")
        if result['errors']:
            with st.expander('查看未能处理的文件'):
                for error in result['errors']:
                    st.write(error)
    except (ValueError, OSError) as exc:
        st.error(str(exc))

init_database()
items = get_all_media()
st.divider()
section_label('媒体库概览', f"{len(items)} 条索引")
total, images, videos = st.columns(3)
total.metric('媒体总数', len(items))
images.metric('图片', sum(item['file_type'] == 'image' for item in items))
videos.metric('视频', sum(item['file_type'] == 'video' for item in items))

if not items:
    st.info('还没有媒体记录。选择文件夹后点击“开始扫描”。')
else:
    st.divider()
    section_label('最近添加的媒体', '最多显示 12 项')
    with closing(get_connection()) as conn:
        exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='media_thumbnails'").fetchone()
        thumbnails = {row['media_id']: row['thumbnail_path'] for row in conn.execute(
            'SELECT media_id, thumbnail_path FROM media_thumbnails'
        ).fetchall()} if exists else {}
    columns = st.columns(4)
    for index, item in enumerate(items[:12]):
        with columns[index % len(columns)]:
            thumbnail = thumbnails.get(item['id'])
            if thumbnail and Path(thumbnail).is_file():
                st.image(thumbnail, use_container_width=True)
            else:
                st.write('暂无缩略图')
            st.write(item['file_name'])
    with st.expander('查看文件信息'):
        st.dataframe([
            {'文件名': item['file_name'], '类型': '图片' if item['file_type'] == 'image' else '视频',
             '宽度': item['width'], '高度': item['height'], '拍摄时间': item['capture_time'],
             '文件路径': item['file_path']}
            for item in items
        ], use_container_width=True, hide_index=True)
