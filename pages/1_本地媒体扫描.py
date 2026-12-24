from contextlib import closing
import importlib
import json
from pathlib import Path
import string
import sys

import streamlit as st
from database import (
    clear_media_index,
    delete_media_by_id,
    get_all_media,
    get_connection,
    init_database,
)
import modules.folder_dialog as folder_dialog
from modules.scanner import list_scan_runs, scan_folder
from modules.ui_theme import (
    apply_theme,
    format_file_size,
    kpi_card,
    page_header,
    section_label,
    workflow_stepper,
)
from ui.components import (
    CARD_BG,
    CARD_BORDER,
    GLASS_BLUR,
    RADIUS_CARD,
    SHADOW_CARD,
    SURFACE_PANEL,
    encode_card_thumb_uri,
    inject_key_css,
    open_media_detail_dialog,
    render_media_thumb_card,
    soft_expander_css,
    soft_secondary_buttons_css,
)

# 若 Streamlit 进程在更新前启动，页面刷新时同步重载选择器模块
if getattr(folder_dialog, "FOLDER_DIALOG_REV", 0) < 2:
    folder_dialog = importlib.reload(folder_dialog)
choose_folder = folder_dialog.choose_folder

apply_theme("本地媒体扫描", "📂", active_page="scan")
page_header(
    "",
    "本地媒体扫描",
    "选择本机文件夹，自动扫描其中的图片和视频并建立索引。原始文件不会被移动或修改。",
)
workflow_stepper(1)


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


def _on_pick_folder():
    """在控件实例化前通过回调更新文件夹路径，避免 StreamlitAPIException。"""
    try:
        selected = choose_folder()
        if selected:
            st.session_state["scan_folder_path"] = selected
    except (OSError, RuntimeError, UnicodeError) as exc:
        st.session_state["scan_folder_picker_error"] = str(exc)


project_demo_dir = Path(__file__).resolve().parent.parent / "demo-media"
default_browse_dir = project_demo_dir if project_demo_dir.is_dir() else Path(__file__).resolve().parent.parent
if "web_browse_dir" not in st.session_state or not Path(st.session_state["web_browse_dir"]).is_dir():
    st.session_state["web_browse_dir"] = str(default_browse_dir.resolve())
if "web_browse_open" not in st.session_state:
    st.session_state["web_browse_open"] = False

inject_key_css(
    f"""
    .st-key-scan_folder_card,
    .st-key-scan_recent_card {{
        background: {CARD_BG};
        backdrop-filter: {GLASS_BLUR};
        -webkit-backdrop-filter: {GLASS_BLUR};
        border-top: 1.5px solid rgba(255, 255, 255, 1) !important;
        border-left: 1.5px solid rgba(255, 255, 255, 0.92) !important;
        border-right: 1px solid {CARD_BORDER} !important;
        border-bottom: 1px solid rgba(162, 202, 192, 0.52) !important;
        border-radius: {RADIUS_CARD} !important;
        box-shadow: {SHADOW_CARD};
    }}
    .st-key-scan_folder_card {{
        margin-bottom: 2px;
    }}
    .st-key-scan_recent_card {{
        margin-top: 2px;
    }}
    .st-key-scan_web_browse_panel {{
        background: {SURFACE_PANEL};
        border: none !important;
        border-radius: 12px !important;
        padding: 12px 14px;
        margin-top: 8px;
    }}
    .st-key-scan_folder_card button,
    .st-key-scan_recent_card button {{
        white-space: nowrap;
    }}
    """
    + soft_secondary_buttons_css(["scan_folder_card", "scan_recent_card"])
    + soft_expander_css(["scan_folder_card", "scan_recent_card"])
)

with st.container(border=True, key="scan_folder_card"):
    section_label("选择扫描文件夹", "支持自动扫描子文件夹")
    path_col, pick_col, web_col, run_col = st.columns([3.4, 1.45, 1.85, 1.3], vertical_alignment="bottom")
    with path_col:
        folder = st.text_input(
            "文件夹路径",
            key="scan_folder_path",
            placeholder="输入路径，或点右侧选择 / 浏览目录",
        )
    with pick_col:
        st.button(
            "选择文件夹",
            width="stretch",
            on_click=_on_pick_folder,
        )
    with web_col:
        if st.button(
            "收起目录浏览" if st.session_state["web_browse_open"] else "网页内浏览目录",
            key="web_dir_toggle",
            width="stretch",
        ):
            st.session_state["web_browse_open"] = not st.session_state["web_browse_open"]
            st.rerun()
    with run_col:
        start_scan = st.button("开始扫描", type="primary", width="stretch")

    picker_error = st.session_state.pop("scan_folder_picker_error", None)
    if picker_error:
        st.error(picker_error)

    if st.session_state["web_browse_open"]:
        with st.container(border=False, key="scan_web_browse_panel"):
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
                width="stretch",
            )
            nav_cols[1].button(
                "示例目录",
                key="web_dir_demo",
                disabled=not default_browse_dir.is_dir(),
                on_click=_set_web_browse_dir,
                args=(default_browse_dir,),
                width="stretch",
            )
            nav_cols[2].button(
                "用户目录",
                key="web_dir_home",
                on_click=_set_web_browse_dir,
                args=(Path.home(),),
                width="stretch",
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
                    if st.button(f"进入 {picked_root}", key="web_dir_go_drive", width="stretch"):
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
                    width="stretch",
                )
                sub_c2.button(
                    "选定该子目录",
                    type="primary",
                    key="web_dir_use_sub",
                    on_click=_apply_web_selected_dir,
                    args=(sub_pick,),
                    width="stretch",
                )
            else:
                st.caption("该目录下没有更深层子文件夹。")

            st.button(
                "选定当前目录",
                type="primary",
                key="web_dir_use_curr",
                on_click=_apply_web_selected_dir,
                args=(cur_dir,),
                width="stretch",
            )

    force_rescan = st.checkbox("强制重扫", help="重新读取所有文件。默认跳过大小和修改时间均未变化的文件。")
    if start_scan:
        try:
            with st.spinner("正在扫描文件夹，请稍候……"):
                result = scan_folder(folder, incremental=not force_rescan, record_history=True)
            st.success(f"扫描完成：成功 {result['success']} 个，失败 {result['failed']} 个。")
            st.caption(
                f"新增 {result['new']} · 更新 {result['updated']} · "
                f"未变化跳过 {result['skipped']} · 非媒体忽略 {result['ignored']}"
            )
            if result["errors"]:
                with st.expander("查看未能处理的文件"):
                    for error in result["errors"]:
                        st.write(error)
        except (ValueError, OSError) as exc:
            st.error(str(exc))

with st.expander("最近扫描记录"):
    runs = list_scan_runs()
    if not runs:
        st.caption("完成首次扫描后可查看结果。")
    for run in runs:
        summary = json.loads(run["summary"]) if run["summary"] else None
        label = "增量扫描" if run["mode"] == "incremental" else "强制重扫"
        status_cn = {
            "running": "未结束",
            "aborted": "已中断",
            "completed": "完成",
            "completed_with_errors": "部分失败",
        }.get(run["status"], run["status"])
        st.write(f"#{run['id']} · {label} · {status_cn} · {run['started_at']} UTC")
        st.caption(run["folder"] or "所选文件")
        if run["status"] == "aborted":
            st.caption(
                "上次扫描未正常结束（进程退出或页面关闭），已记为已中断；"
                "已入库的记录保留，重扫同一目录时会跳过未变化的文件。"
            )
        elif summary is None:
            st.caption("扫描进行中。若页面已关闭或进程退出，下次开始扫描时该条记录会记为已中断。")
        else:
            st.caption(f"成功 {summary['success']} · 跳过 {summary['skipped']} · 失败 {summary['failed']}")
            for error in summary["errors"]:
                st.write(error)

init_database()
items = get_all_media()

total_size = sum(int(item["file_size"] or 0) for item in items)
c1, c2, c3, c4 = st.columns(4)
with c1:
    kpi_card("媒体总数", f"{len(items):,} 项", tone="green", icon="folder")
with c2:
    kpi_card("图片", f"{sum(item['file_type'] == 'image' for item in items):,} 张", tone="blue", icon="image")
with c3:
    kpi_card("视频", f"{sum(item['file_type'] == 'video' for item in items):,} 项", tone="purple", icon="video")
with c4:
    kpi_card("总大小", format_file_size(total_size), tone="amber", icon="storage")

@st.dialog("确认清空索引", width="small")
def _open_clear_index_dialog() -> None:
    """二次确认后清空当前媒体索引。"""
    st.write("确认清空当前媒体库索引吗？")
    col_confirm, col_cancel = st.columns(2, gap="small")
    with col_confirm:
        if st.button(
            "确认清空",
            type="primary",
            key="p1_confirm_clear_index",
            width="stretch",
        ):
            clear_media_index()
            st.session_state.pop("dedup_reclaimable_label", None)
            st.session_state.pop("detection_run", None)
            st.rerun()
    with col_cancel:
        if st.button(
            "取消",
            key="p1_cancel_clear_index",
            width="stretch",
        ):
            st.rerun()


if not items:
    st.info("媒体库暂无记录。选择文件夹后点击「开始扫描」即可导入。")
else:
    with st.container(border=True, key="scan_recent_card"):
        hdr_left, hdr_right = st.columns([4.6, 1.0], vertical_alignment="center")
        with hdr_left:
            section_label("最近添加的媒体", "最多预览 12 项")
        with hdr_right:
            if st.button(
                "清空索引",
                key="p1_clear_index_btn",
                width="stretch",
            ):
                _open_clear_index_dialog()
        with closing(get_connection()) as conn:
            exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='media_thumbnails'"
            ).fetchone()
            thumbnails = (
                {
                    row["media_id"]: row["thumbnail_path"]
                    for row in conn.execute(
                        "SELECT media_id, thumbnail_path FROM media_thumbnails"
                    ).fetchall()
                }
                if exists
                else {}
            )
        columns = st.columns(4, gap="medium")
        for index, item in enumerate(items[:12]):
            with columns[index % len(columns)]:
                thumbnail = thumbnails.get(item["id"])
                is_video = item["file_type"] == "video"
                fallback_path = None if is_video else item["file_path"]
                thumb_uri = encode_card_thumb_uri(thumbnail, fallback_path, width=360, height=270)
                dims = (
                    f"{item['width']}×{item['height']}"
                    if item["width"] and item["height"]
                    else ("视频" if is_video else "")
                )
                size_label = format_file_size(item["file_size"])
                meta_text = f"{dims} · {size_label}" if dims else size_label
                render_media_thumb_card(
                    thumb_uri=thumb_uri,
                    file_name=item["file_name"],
                    meta_text=meta_text,
                    is_video=is_video,
                )
                detail_col, remove_col = st.columns([1.45, 1.0], gap="small")
                with detail_col:
                    if st.button(
                        "查看详情",
                        key=f"p1_detail_{item['id']}",
                        width="stretch",
                    ):
                        open_media_detail_dialog(dict(item, thumbnail_path=thumbnail))
                with remove_col:
                    if st.button(
                        "移出",
                        key=f"p1_remove_{item['id']}",
                        width="stretch",
                    ):
                        delete_media_by_id(item["id"])
                        st.session_state.pop("dedup_reclaimable_label", None)
                        st.rerun()

        with st.expander("查看完整文件清单"):
            st.dataframe(
                [
                    {
                        "文件名": item["file_name"],
                        "类型": "图片" if item["file_type"] == "image" else "视频",
                        "大小": format_file_size(item["file_size"]),
                        "分辨率": (
                            f"{item['width']} × {item['height']}"
                            if item["width"] and item["height"]
                            else "-"
                        ),
                        "拍摄时间": item["capture_time"] or "-",
                        "所在路径": item["file_path"],
                    }
                    for item in items
                ],
                width="stretch",
                height=min(420, 42 + len(items) * 36),
                hide_index=True,
                column_config={
                    "文件名": st.column_config.TextColumn("文件名", width="medium"),
                    "所在路径": st.column_config.TextColumn("所在路径", width="large"),
                },
            )
