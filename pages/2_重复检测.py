"""重复与相似检测工作台：识别完全重复文件与视觉相似照片（鲜翠绿果冻光泽标杆版）。"""

from __future__ import annotations

import csv
import html
from io import StringIO
from pathlib import Path

import streamlit as st
from streamlit.errors import StreamlitAPIException

from modules.detection_storage import (
    ensure_detection_tables,
    get_saved_detection_results,
    save_detection_results,
)
from modules.duplicate_detector import find_duplicate_files
from modules.media_library import create_manual_group, list_media
from modules.similarity_detector import calculate_hash_distance, find_similar_images
from modules.similarity_group import group_similar_images
from modules.safe_organizer import get_media_disposition, set_media_disposition, sync_keep_mark
from modules.user_preferences import (
    SELECTION_KEEP,
    SELECTION_UNSET,
    get_media_preference,
    get_preferences_map,
    set_media_preference,
)
from ui.components import (
    CARD_BG,
    CARD_BORDER,
    GLASS_BLUR,
    HIGHLIGHT_BG,
    JELLY_GRADIENT,
    JELLY_SHADOW,
    PRIMARY,
    PRIMARY_HOVER,
    RADIUS_CARD,
    SHADOW_CARD,
    SURFACE_HOVER,
    SURFACE_SUBTLE,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    apply_workbench_chrome,
    empty_state_card,
    format_file_size,
    inject_key_css,
    render_group_thumbs_strip_html,
    render_hero_banner,
    render_kpi_row,
    render_workflow_stepper,
    semantic_badge_html,
    soft_secondary_buttons_css,
    svg_icon_img,
)

FILTER_OPTIONS: list[str] = [
    "全部重复组",
    "完全相同",
    "高度相似",
    "待人工确认",
]


def _is_media_kept(media_id: int, pref: dict | None = None) -> bool:
    """照片是否已被标记为「保留」（兼容旧数据只写在选片偏好的情况）。"""
    pref = pref if pref is not None else get_media_preference(int(media_id))
    return (
        pref.get("selection_status") == SELECTION_KEEP
        or get_media_disposition(int(media_id)) == "keep"
    )


def _pick_best_member(members: list[dict]) -> dict:
    """轻量判定组内推荐保留项：优先数据库已有画质分，其次分辨率与文件大小。"""

    def _rank_key(item: dict) -> tuple[int, float, int, int, int]:
        q_score = item.get("quality_score")
        has_score = 1 if q_score is not None else 0
        q_val = float(q_score) if q_score is not None else -1.0
        pixels = int(item.get("width") or 0) * int(item.get("height") or 0)
        file_size = int(item.get("file_size") or 0)
        return (has_score, q_val, pixels, file_size, -int(item.get("id") or 0))

    return max(members, key=_rank_key)


def _derive_group_folder_label(members: list[dict]) -> str:
    parent_names = [Path(m["file_path"]).parent.name for m in members if m.get("file_path")]
    for name in parent_names:
        if name:
            return name
    return "本地相册"


def _compute_group_phash_similarity(
    members: list[dict],
    pair_distance_map: dict[tuple[str, str], int],
) -> float | None:
    """轻量计算组内最高感知相似度（%），优先复用本次 pairs 距离，其次已存 phash。"""
    distances: list[int] = []
    paths = [m["file_path"] for m in members if m.get("file_path")]
    for i in range(len(paths)):
        for j in range(i + 1, len(paths)):
            key = (min(paths[i], paths[j]), max(paths[i], paths[j]))
            if key in pair_distance_map:
                distances.append(int(pair_distance_map[key]))

    if not distances:
        phashes = [m.get("phash") for m in members if m.get("phash")]
        for i in range(len(phashes)):
            for j in range(i + 1, len(phashes)):
                try:
                    distances.append(int(calculate_hash_distance(phashes[i], phashes[j])))
                except (TypeError, ValueError):
                    continue

    if not distances:
        return None
    min_dist = min(distances)
    return round(max(0.0, (1.0 - min_dist / 63.0) * 100.0), 1)


def _build_group_records(
    run_data: dict | None,
    saved_dup_rows: list,
    saved_sim_rows: list,
    media_by_id: dict[int, dict],
    media_by_path: dict[str, dict],
) -> list[dict]:
    """统一组装前端展示分组列表（不修改任何后端数据结构）。"""
    pair_distance_map: dict[tuple[str, str], int] = {}
    if run_data:
        for pair in run_data.get("similarity_result", {}).get("pairs", []):
            p1, p2 = pair.get("path1"), pair.get("path2")
            if p1 and p2:
                pair_distance_map[(min(p1, p2), max(p1, p2))] = int(pair.get("distance", 0))

    groups: list[dict] = []

    if run_data:
        dup_groups = run_data.get("duplicate_result", {}).get("groups", [])
        for idx, grp in enumerate(dup_groups, start=1):
            members = [
                dict(media_by_path[p])
                for p in grp.get("files", [])
                if p in media_by_path
            ]
            if len(members) < 2:
                continue
            file_hash = grp.get("hash") or members[0].get("file_hash") or ""
            for m in members:
                if file_hash and not m.get("file_hash"):
                    m["file_hash"] = file_hash
            best = _pick_best_member(members)
            reclaimable = sum(
                int(m.get("file_size") or 0) for m in members if m["id"] != best["id"]
            )
            folder_label = _derive_group_folder_label(members)
            groups.append(
                {
                    "uid": f"dup_{idx}",
                    "kind": "exact",
                    "group_no": idx,
                    "short_title": f"重复组 #{idx:03d}",
                    "title": f"{folder_label}（重复组 #{idx:03d}）",
                    "folder_label": folder_label,
                    "members": members,
                    "best_member": best,
                    "reclaimable_bytes": reclaimable,
                    "kind_badge": f"完全相同 ({len(members)} 项)",
                    "kind_tone": "green",
                    "hash_text": "SHA-256 完全一致",
                    "hash_tone": "sha256",
                    "sim_text": "pHash 100%",
                    "sim_tone": "phash",
                    "digest": file_hash,
                }
            )

        sim_hashes = run_data.get("similarity_result", {}).get("hashes", {})
        for idx, path_list in enumerate(run_data.get("similar_groups", []), start=1):
            members = []
            for p in path_list:
                if p in media_by_path:
                    entry = dict(media_by_path[p])
                    if p in sim_hashes:
                        entry["phash"] = sim_hashes[p]
                    members.append(entry)
            if len(members) < 2:
                continue
            best = _pick_best_member(members)
            reclaimable = sum(
                int(m.get("file_size") or 0) for m in members if m["id"] != best["id"]
            )
            sim_pct = _compute_group_phash_similarity(members, pair_distance_map)
            folder_label = _derive_group_folder_label(members)
            groups.append(
                {
                    "uid": f"sim_{idx}",
                    "kind": "similar",
                    "group_no": idx,
                    "short_title": f"相似组 #{idx:03d}",
                    "title": f"{folder_label}（相似组 #{idx:03d}）",
                    "folder_label": folder_label,
                    "members": members,
                    "best_member": best,
                    "reclaimable_bytes": reclaimable,
                    "kind_badge": f"高度相似 ({len(members)} 项)",
                    "kind_tone": "amber",
                    "hash_text": "SHA-256 不同",
                    "hash_tone": "neutral",
                    "sim_text": f"pHash {sim_pct:.1f}%" if sim_pct is not None else "视觉相似",
                    "sim_tone": "phash",
                    "digest": best.get("phash") or "",
                }
            )
        return groups

    # 未在当前会话重新点击检测时，直接展示数据库中已保存的检测分组
    dup_by_gid: dict[int, list[dict]] = {}
    for row in saved_dup_rows:
        gid = int(row["group_id"])
        mid = int(row["id"])
        entry = dict(media_by_id.get(mid) or dict(row))
        if not entry.get("file_hash") and "file_hash" in row.keys():
            entry["file_hash"] = row["file_hash"]
        dup_by_gid.setdefault(gid, []).append(entry)

    for gid in sorted(dup_by_gid):
        members = dup_by_gid[gid]
        if len(members) < 2:
            continue
        best = _pick_best_member(members)
        reclaimable = sum(
            int(m.get("file_size") or 0) for m in members if m["id"] != best["id"]
        )
        folder_label = _derive_group_folder_label(members)
        groups.append(
            {
                "uid": f"dup_{gid}",
                "kind": "exact",
                "group_no": gid,
                "short_title": f"重复组 #{gid:03d}",
                "title": f"{folder_label}（重复组 #{gid:03d}）",
                "folder_label": folder_label,
                "members": members,
                "best_member": best,
                "reclaimable_bytes": reclaimable,
                "kind_badge": f"完全相同 ({len(members)} 项)",
                "kind_tone": "green",
                "hash_text": "SHA-256 完全一致",
                "hash_tone": "sha256",
                "sim_text": "pHash 100%",
                "sim_tone": "phash",
                "digest": best.get("file_hash") or "",
            }
        )

    sim_by_gid: dict[int, list[dict]] = {}
    for row in saved_sim_rows:
        gid = int(row["group_id"])
        mid = int(row["id"])
        entry = dict(media_by_id.get(mid) or dict(row))
        if "phash" in row.keys() and row["phash"]:
            entry["phash"] = row["phash"]
        sim_by_gid.setdefault(gid, []).append(entry)

    for gid in sorted(sim_by_gid):
        members = sim_by_gid[gid]
        if len(members) < 2:
            continue
        best = _pick_best_member(members)
        reclaimable = sum(
            int(m.get("file_size") or 0) for m in members if m["id"] != best["id"]
        )
        sim_pct = _compute_group_phash_similarity(members, {})
        folder_label = _derive_group_folder_label(members)
        groups.append(
            {
                "uid": f"sim_{gid}",
                "kind": "similar",
                "group_no": gid,
                "short_title": f"相似组 #{gid:03d}",
                "title": f"{folder_label}（相似组 #{gid:03d}）",
                "folder_label": folder_label,
                "members": members,
                "best_member": best,
                "reclaimable_bytes": reclaimable,
                "kind_badge": f"高度相似 ({len(members)} 项)",
                "kind_tone": "amber",
                "hash_text": "SHA-256 不同",
                "hash_tone": "neutral",
                "sim_text": f"pHash {sim_pct:.1f}%" if sim_pct is not None else "视觉相似",
                "sim_tone": "phash",
                "digest": best.get("phash") or "",
            }
        )

    return groups


def _build_export_csv(groups: list[dict], prefs_map: dict[int, dict]) -> bytes:
    """将勾选或筛选出的重复组生成 UTF-8 BOM CSV 清单，不触碰物理文件。"""
    buf = StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "分组标识",
            "分组名称",
            "检测类型",
            "相似度",
            "媒体ID",
            "文件名",
            "分辨率",
            "文件大小",
            "系统推荐最佳",
            "当前保留状态",
            "文件路径",
        ]
    )
    for grp in groups:
        best_id = int(grp["best_member"]["id"])
        kind_cn = "SHA-256精确重复" if grp["kind"] == "exact" else "pHash视觉相似"
        for member in grp["members"]:
            mid = int(member["id"])
            pref = prefs_map.get(mid) or {}
            status = pref.get("selection_status", SELECTION_UNSET)
            status_cn = "已保留" if status == SELECTION_KEEP else "未标记"
            dims = (
                f"{member['width']}x{member['height']}"
                if member.get("width") and member.get("height")
                else "-"
            )
            writer.writerow(
                [
                    grp["uid"],
                    grp["title"],
                    kind_cn,
                    grp["sim_text"],
                    mid,
                    member.get("file_name", ""),
                    dims,
                    format_file_size(member.get("file_size")),
                    "是" if mid == best_id else "否",
                    status_cn,
                    member.get("file_path", ""),
                ]
            )
    return buf.getvalue().encode("utf-8-sig")


@st.dialog("重复组并排对比", width="large")
def _open_compare_dialog(group: dict) -> None:
    """弹窗并排对比组内所有照片，支持单张保留标记（只读原图，不删除文件）。"""
    members = group["members"]
    best_id = int(group["best_member"]["id"])
    st.markdown(f"### {group['short_title']} · {group['folder_label']}")
    st.html(
        f'<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px">'
        f'{semantic_badge_html(group["hash_text"], group["hash_tone"])}'
        f'{semantic_badge_html(group["sim_text"], group["sim_tone"])}'
        f'{semantic_badge_html(f"共 {len(members)} 张照片", "neutral")}'
        f'</div>'
    )
    st.caption("标记保留或待删，待删照片将在安全整理中统一确认。")
    stale_ids = {
        int(m["id"])
        for m in members
        if not Path(str(m.get("file_path") or "")).is_file()
    }
    if stale_ids:
        st.warning(
            f"本组有 {len(stale_ids)} 张原文件已失效（已删除或移动），建议重新检测后再决定保留 / 待删。"
        )
    retained = {
        int(member["id"])
        for member in members
        if _is_media_kept(int(member["id"]), get_media_preference(int(member["id"])))
    }
    remaining = [int(member["id"]) for member in members if int(member["id"]) not in retained]
    notice_key = f"cmp_batch_notice_{group['uid']}"
    if st.session_state.get(notice_key):
        st.success(st.session_state[notice_key])
    if st.button("其余照片一键标为待删", key=f"cmp_mark_remaining_{group['uid']}",
                 disabled=not retained or not remaining,
                 help="先标记至少一张保留照片，其余照片加入安全整理待删清单。"):
        for media_id in retained:
            set_media_disposition(media_id, "keep")
            set_media_preference(media_id, selection_status=SELECTION_KEEP)
            st.session_state[f"cmp_disposition_{group['uid']}_{media_id}"] = "keep"
        for media_id in remaining:
            set_media_disposition(media_id, "delete")
            set_media_preference(media_id, selection_status=SELECTION_UNSET)
            st.session_state[f"cmp_disposition_{group['uid']}_{media_id}"] = "delete"
        st.session_state[notice_key] = f"已保留 {len(retained)} 张，其余 {len(remaining)} 张已标为待删"
        st.success(st.session_state[notice_key])

    cols_per_row = min(3, max(2, len(members)))
    for row_start in range(0, len(members), cols_per_row):
        cols = st.columns(cols_per_row, gap="medium")
        for col, member in zip(cols, members[row_start : row_start + cols_per_row]):
            mid = int(member["id"])
            pref = get_media_preference(mid)
            disposition = get_media_disposition(mid)
            if disposition == "unset" and pref.get("selection_status") == SELECTION_KEEP:
                disposition = "keep"  # 兼容旧数据：仅选片偏好写了保留
            is_kept = disposition == "keep"
            is_best = mid == best_id
            with col:
                with st.container(border=True):
                    preview_src = (
                        member["file_path"]
                        if member.get("file_path") and Path(member["file_path"]).is_file()
                        else member.get("thumbnail_path")
                    )
                    if preview_src and Path(preview_src).is_file():
                        st.image(
                            preview_src,
                            alt=f"对比照片 {member['file_name']}",
                            width="stretch",
                        )
                    else:
                        st.info("无法读取预览图像")

                    badges = []
                    if is_best:
                        badges.append(semantic_badge_html("最佳画质推荐", "best"))
                    if is_kept:
                        badges.append(semantic_badge_html("已标记保留", "green"))
                    if disposition == "delete":
                        badges.append(semantic_badge_html("待删", "amber"))
                    if mid in stale_ids:
                        badges.append(semantic_badge_html("原文件已失效", "amber"))
                    if badges:
                        st.html(
                            f'<div style="display:flex;gap:6px;flex-wrap:wrap;margin:4px 0">'
                            f'{"".join(badges)}</div>'
                        )

                    st.markdown(f"**{member['file_name']}**")
                    dims = (
                        f"{member['width']} × {member['height']}"
                        if member.get("width") and member.get("height")
                        else "未知分辨率"
                    )
                    q_txt = (
                        f" · 画质分 {member['quality_score']:.1f}"
                        if member.get("quality_score") is not None
                        else ""
                    )
                    st.caption(f"{dims} · {format_file_size(member.get('file_size'))}{q_txt}")
                    picked = st.radio("整理标记", ["unset", "keep", "delete"],
                                      index=["unset", "keep", "delete"].index(disposition),
                                      format_func={"unset": "未标记", "keep": "保留", "delete": "待删"}.get,
                                      horizontal=True, key=f"cmp_disposition_{group['uid']}_{mid}")
                    if picked != disposition:
                        set_media_disposition(mid, picked)
                        set_media_preference(
                            mid,
                            selection_status=SELECTION_KEEP if picked == "keep" else SELECTION_UNSET,
                        )
                        st.rerun(scope="fragment")


def _on_toggle_group_select(uid: str) -> None:
    """将单组勾选同步到 session_state，并局部刷新顶部批量操作栏（防全页闪烁）。"""
    selected: set[str] = set(st.session_state.get("dedup_selected_groups", set()))
    if st.session_state.get(f"dedup_chk_{uid}", False):
        selected.add(uid)
    else:
        selected.discard(uid)
    st.session_state["dedup_selected_groups"] = selected
    try:
        st.rerun("dedup_batch_toolbar")
    except StreamlitAPIException:
        pass


@st.fragment(key="dedup_batch_toolbar")
def _render_batch_toolbar_fragment() -> None:
    """工具栏右侧：导出清单 + 「一键智能最佳 ✨」+ 「一键标其余待删」。"""
    visible_groups: list[dict] = st.session_state.get("_dedup_visible_groups", [])
    visible_uids = {g["uid"] for g in visible_groups}
    selected_uids: set[str] = {
        uid
        for uid in st.session_state.get("dedup_selected_groups", set())
        if uid in visible_uids
    }
    target_groups = (
        [g for g in visible_groups if g["uid"] in selected_uids]
        if selected_uids
        else visible_groups
    )

    all_ids = [int(m["id"]) for g in target_groups for m in g["members"]]
    prefs_map = get_preferences_map(all_ids) if all_ids else {}
    csv_bytes = _build_export_csv(target_groups, prefs_map) if target_groups else b""

    export_label = (
        f"导出选中 ({len(selected_uids)})"
        if selected_uids
        else "导出清单"
    )
    keep_label = (
        f"一键智能最佳 ({len(selected_uids)}) ✨"
        if selected_uids
        else "一键智能最佳 ✨"
    )

    with st.container(horizontal=True, horizontal_alignment="right", gap="small"):
        st.download_button(
            export_label,
            data=csv_bytes,
            file_name="duplicate_selection_report.csv",
            mime="text/csv",
            icon=":material/download:",
            disabled=not target_groups,
            key="dedup_export_selected",
            width="content",
        )

        if st.button(
            keep_label,
            type="primary",
            icon=":material/check_circle:",
            disabled=not target_groups,
            key="dedup_batch_keep_best",
            width="content",
        ):
            for grp in target_groups:
                best_id = int(grp["best_member"]["id"])
                sync_keep_mark(best_id, True)
            st.toast(f"已为 {len(target_groups)} 组标记最佳照片为「保留」")
            st.rerun(scope="app")

        mark_delete_label = (
            f"一键标其余待删 ({len(selected_uids)})"
            if selected_uids
            else "一键标其余待删"
        )
        if st.button(
            mark_delete_label,
            icon=":material/delete_sweep:",
            disabled=not target_groups,
            key="dedup_batch_mark_delete",
            width="content",
            help=(
                "只处理已经标记「保留最优」的分组：把该组其余照片标为待删。"
                "尚未标记保留最优的分组会跳过并给出提示，不会误标。"
            ),
        ):
            marked_count = 0
            processed_groups = 0
            skipped_titles: list[str] = []
            for grp in target_groups:
                best_id = int(grp["best_member"]["id"])
                best_pref = prefs_map.get(best_id) or {}
                if not _is_media_kept(best_id, best_pref):
                    skipped_titles.append(grp["short_title"])
                    continue
                if get_media_disposition(best_id) != "keep":
                    set_media_disposition(best_id, "keep")
                for member in grp["members"]:
                    mid = int(member["id"])
                    if mid == best_id:
                        continue
                    set_media_disposition(mid, "delete")
                    member_pref = prefs_map.get(mid) or {}
                    if member_pref.get("selection_status") == SELECTION_KEEP:
                        set_media_preference(mid, selection_status=SELECTION_UNSET)
                    marked_count += 1
                processed_groups += 1

            if skipped_titles:
                skipped_text = "、".join(skipped_titles[:3])
                if len(skipped_titles) > 3:
                    skipped_text += f" 等 {len(skipped_titles)} 组"
                if processed_groups:
                    notice = (
                        f"已将其余 {marked_count} 张照片标为待删；"
                        f"以下分组尚未标记保留最优，已跳过：{skipped_text}。"
                        "请先点「保留最优」或「一键智能最佳」后再标待删。"
                    )
                else:
                    notice = (
                        f"以下分组尚未标记保留最优，本次未标记任何待删：{skipped_text}。"
                        "请先点「保留最优」或「一键智能最佳」。"
                    )
                st.session_state["dedup_disposition_notice"] = ("warning", notice)
            else:
                st.session_state["dedup_disposition_notice"] = (
                    "success",
                    f"已将其余 {marked_count} 张照片标为待删，可前往「安全整理」查看待清理清单。",
                )
            st.rerun(scope="app")


@st.fragment
def _render_group_row_fragment(group: dict) -> None:
    """标杆风格独立大圆角重复组卡片：108×108 金冠缩略图条 + 文件信息 + 胶囊操作按钮。"""
    uid = group["uid"]
    members = group["members"]
    best = group["best_member"]
    best_id = int(best["id"])
    stale_count = sum(
        1 for m in members if not Path(str(m.get("file_path") or "")).is_file()
    )

    member_ids = [int(m["id"]) for m in members]
    prefs_map = get_preferences_map(member_ids)
    kept_ids = [
        mid
        for mid, pref in prefs_map.items()
        if pref.get("selection_status") == SELECTION_KEEP
    ]
    best_kept = best_id in kept_ids

    row_key = f"dedup_row_{uid}"
    border_css = (
        "1.5px solid rgba(22, 163, 74, 0.32)"
        if kept_ids
        else f"1px solid {CARD_BORDER}"
    )
    inject_key_css(
        f"""
        .st-key-{row_key} {{
            background: {CARD_BG};
            backdrop-filter: {GLASS_BLUR};
            -webkit-backdrop-filter: {GLASS_BLUR};
            border: {border_css} !important;
            border-radius: {RADIUS_CARD} !important;
            box-shadow: {SHADOW_CARD};
            padding: 13px 18px !important;
            margin-bottom: 2px;
        }}
        .st-key-{row_key} button {{
            white-space: nowrap !important;
        }}
        .st-key-{row_key} [data-testid="stCheckbox"] label span:first-child {{
            border: 1.5px solid #9FC7AF !important;
            border-radius: 6px !important;
        }}
        .st-key-{row_key} [data-testid="stPopover"] > div > button {{
            background: rgba(255, 255, 255, 0.88) !important;
            border: 1px solid rgba(186, 212, 206, 0.48) !important;
            color: {TEXT_PRIMARY} !important;
            box-shadow: 0 2px 8px rgba(18, 62, 56, 0.05) !important;
        }}
        .st-key-{row_key} [data-testid="stPopover"] > div > button:hover {{
            background: {SURFACE_SUBTLE} !important;
            border-color: rgba(22, 163, 74, 0.22) !important;
        }}
        """
        + soft_secondary_buttons_css([row_key])
    )

    with st.container(border=True, key=row_key):
        col_chk, col_head, col_thumbs, col_info, col_act = st.columns(
            [0.24, 1.45, 2.70, 1.78, 2.53],
            vertical_alignment="center",
            gap="small",
        )

        with col_chk:
            is_checked = uid in st.session_state.get("dedup_selected_groups", set())
            st.checkbox(
                f"选择 {group['short_title']}",
                value=is_checked,
                key=f"dedup_chk_{uid}",
                label_visibility="collapsed",
                on_change=_on_toggle_group_select,
                args=(uid,),
            )

        with col_head:
            badge_html_str = semantic_badge_html(group["kind_badge"], group["kind_tone"])
            stale_pill = (
                semantic_badge_html(f"原文件已失效 {stale_count} 项", "amber")
                if stale_count
                else ""
            )
            kept_pill = (
                f'<div style="margin-top:6px">{semantic_badge_html("✓ 已选定最优", "best")}</div>'
                if kept_ids
                else ""
            )
            st.html(
                f'<div style="min-width:0">'
                f'<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:6px">'
                f'<span style="font-size:16px;font-weight:700;color:{TEXT_PRIMARY};white-space:nowrap">'
                f'{html.escape(group["short_title"])}</span>'
                f'{badge_html_str}'
                f'{stale_pill}'
                f'</div>'
                f'<div style="font-size:13.5px;color:{TEXT_SECONDARY}">'
                f'可释放空间：<b style="color:{TEXT_PRIMARY};font-variant-numeric:tabular-nums">'
                f'{html.escape(format_file_size(group["reclaimable_bytes"]))}</b></div>'
                f'{kept_pill}'
                f'</div>'
            )

        with col_thumbs:
            ordered_members = [best] + [m for m in members if int(m["id"]) != best_id]
            st.html(render_group_thumbs_strip_html(ordered_members, best_id, max_thumbs=3, size_px=96))

        with col_info:
            ext = Path(str(best.get("file_name") or "")).suffix.lstrip(".").upper() or "JPG"
            cap_time = str(best.get("capture_time") or "已本地索引")[:16]
            folder_txt = f"/{group['folder_label']}"
            safe_best_name = html.escape(str(best.get("file_name") or ""))
            st.html(
                f'<div style="min-width:0;font-size:13.5px;line-height:1.65;color:{TEXT_SECONDARY}">'
                f'<div style="font-size:14px;font-weight:700;color:{TEXT_PRIMARY};margin-bottom:2px;'
                f'white-space:nowrap;overflow:hidden;text-overflow:ellipsis" title="{safe_best_name}">'
                f'文件信息</div>'
                f'<div style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis">'
                f'格式：<span style="color:{TEXT_PRIMARY};font-weight:500">{html.escape(ext)}</span> · '
                f'<span>{html.escape(group["sim_text"])}</span></div>'
                f'<div style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis">'
                f'时间：<span style="color:{TEXT_PRIMARY}">{html.escape(cap_time)}</span></div>'
                f'<div style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis">'
                f'位置：<span style="color:{TEXT_PRIMARY}">{html.escape(folder_txt)}</span></div>'
                f'</div>'
            )

        with col_act:
            with st.container(horizontal=True, horizontal_alignment="right", gap="small"):
                if st.button(
                    "对比",
                    icon=":material/compare:",
                    key=f"dedup_cmp_{uid}",
                    width="content",
                ):
                    _open_compare_dialog(group)

                if st.button(
                    "已保留最优" if best_kept else "保留最优",
                    icon=":material/check:",
                    key=f"dedup_keep_{uid}",
                    type="primary",
                    width="content",
                ):
                    next_status = SELECTION_UNSET if best_kept else SELECTION_KEEP
                    sync_keep_mark(best_id, next_status == SELECTION_KEEP)
                    st.toast(
                        f"已取消保留 {best['file_name']}"
                        if best_kept
                        else f"已保留推荐最优：{best['file_name']}"
                    )
                    st.rerun(scope="fragment")

                with st.popover("查看详情", width="content"):
                    st.markdown(f"**{group['title']}**")
                    st.caption(f"{group['hash_text']} · {group['sim_text']}")
                    if group.get("digest"):
                        st.caption(f"指纹摘要：`{str(group['digest'])[:18]}…`")
                    for member in members:
                        tag = "（推荐最优）" if int(member["id"]) == best_id else ""
                        st.caption(
                            f"• {member['file_name']}{tag} · {format_file_size(member.get('file_size'))}"
                        )
                    if st.button(
                        "保存为可编辑照片组",
                        key=f"dedup_to_group_{uid}",
                        icon=":material/add_photo_alternate:",
                        width="stretch",
                    ):
                        try:
                            new_gid = create_manual_group(
                                group["title"],
                                member_ids,
                                group_type="review",
                            )
                            st.success(f"已创建照片组 #{new_gid}，可前往「照片分组」或「AI 合成」使用。")
                        except ValueError as exc:
                            st.error(str(exc))


# ==========================
# 页面主体渲染
# ==========================

if "dedup_selected_groups" not in st.session_state:
    st.session_state["dedup_selected_groups"] = set()
if "dedup_threshold" not in st.session_state:
    st.session_state["dedup_threshold"] = 15

# 提前读取已索引媒体与已保存检测结果，用于计算侧边栏可释放空间徽章
indexed = list_media(file_type="image")
available = [item for item in indexed if Path(item["file_path"]).is_file()]
missing_count = len(indexed) - len(available)
media_by_id = {int(item["id"]): item for item in indexed}
media_by_path = {item["file_path"]: item for item in available}

ensure_detection_tables()
saved_dup_rows, saved_sim_rows = get_saved_detection_results()

run_data_preview = st.session_state.get("detection_run")
preview_groups = _build_group_records(
    run_data=run_data_preview,
    saved_dup_rows=saved_dup_rows,
    saved_sim_rows=saved_sim_rows,
    media_by_id=media_by_id,
    media_by_path=media_by_path,
)
def _calc_deduped_reclaimable_bytes(groups: list[dict]) -> int:
    """按媒体 ID 去重统计全局可释放空间，避免同一文件跨重复组/相似组被重复累加。"""
    best_ids: set[int] = set()
    reclaim_by_id: dict[int, int] = {}
    for grp in groups:
        best = grp.get("best_member")
        best_id = int(best["id"]) if best and best.get("id") is not None else None
        if best_id is not None:
            best_ids.add(best_id)
        for member in grp.get("members") or []:
            mid = int(member["id"])
            if mid != best_id:
                reclaim_by_id[mid] = max(
                    reclaim_by_id.get(mid, 0), int(member.get("file_size") or 0)
                )
    return sum(size for mid, size in reclaim_by_id.items() if mid not in best_ids)


preview_reclaim = _calc_deduped_reclaimable_bytes(preview_groups)
if preview_reclaim > 0:
    st.session_state["dedup_reclaimable_label"] = f"可释放 {format_file_size(preview_reclaim)}"
else:
    st.session_state.pop("dedup_reclaimable_label", None)

apply_workbench_chrome("重复检测", ":material/layers:", active_page="dedup")

render_hero_banner(
    "重复检测",
    "智能识别相似与重复的照片/视频，帮您安全释放存储空间，让媒体库更精简有序。",
    icon="layers",
    mascot_message="我正在帮你识别重复和相似的媒体，让相册更清爽、更有序！💚",
)
render_workflow_stepper(2)

# 页面卡片与果冻筛选胶囊局部样式
inject_key_css(
    f"""
    .st-key-dedup_control_card {{
        background: {CARD_BG};
        backdrop-filter: {GLASS_BLUR};
        -webkit-backdrop-filter: {GLASS_BLUR};
        border-top: 1.5px solid rgba(255, 255, 255, 1) !important;
        border-left: 1.5px solid rgba(255, 255, 255, 0.92) !important;
        border-right: 1px solid {CARD_BORDER} !important;
        border-bottom: 1px solid rgba(162, 202, 192, 0.52) !important;
        border-radius: {RADIUS_CARD} !important;
        box-shadow: {SHADOW_CARD};
        padding: 14px 22px !important;
        margin-bottom: 2px;
    }}
    .st-key-dedup_toolbar_card {{
        background: {CARD_BG};
        backdrop-filter: {GLASS_BLUR};
        -webkit-backdrop-filter: {GLASS_BLUR};
        border-top: 1.5px solid rgba(255, 255, 255, 1) !important;
        border-left: 1.5px solid rgba(255, 255, 255, 0.92) !important;
        border-right: 1px solid {CARD_BORDER} !important;
        border-bottom: 1px solid rgba(162, 202, 192, 0.52) !important;
        border-radius: 999px !important;
        box-shadow: {SHADOW_CARD};
        padding: 8px 16px !important;
        margin: 2px 0;
    }}
    .st-key-dedup_toolbar_card [data-testid="stButtonGroup"] {{
        background: transparent;
        display: inline-flex;
        gap: 6px;
    }}
    .st-key-dedup_toolbar_card [data-testid="stButtonGroup"] button {{
        border: none !important;
        border-radius: 999px !important;
        background: transparent !important;
        color: {TEXT_PRIMARY} !important;
        font-size: 14px !important;
        font-weight: 600 !important;
        padding: 6px 15px !important;
        box-shadow: none !important;
    }}
    .st-key-dedup_toolbar_card [data-testid="stButtonGroup"] button:hover {{
        background: {SURFACE_SUBTLE} !important;
    }}
    .st-key-dedup_toolbar_card [data-testid="stButtonGroup"] button[aria-pressed="true"],
    .st-key-dedup_toolbar_card [data-testid="stButtonGroup"] button[aria-checked="true"],
    .st-key-dedup_toolbar_card [data-testid="stButtonGroup"] button[kind*="Active"],
    .st-key-dedup_toolbar_card [data-testid="stButtonGroup"] button[data-testid*="Active"] {{
        background: {JELLY_GRADIENT} !important;
        color: #FFFFFF !important;
        font-weight: 700 !important;
        box-shadow: {JELLY_SHADOW} !important;
    }}
    .st-key-dedup_toolbar_card [data-testid="stButtonGroup"] button[aria-pressed="true"] *,
    .st-key-dedup_toolbar_card [data-testid="stButtonGroup"] button[aria-checked="true"] *,
    .st-key-dedup_toolbar_card [data-testid="stButtonGroup"] button[kind*="Active"] *,
    .st-key-dedup_toolbar_card [data-testid="stButtonGroup"] button[data-testid*="Active"] * {{
        color: #FFFFFF !important;
    }}
    .st-key-dedup_control_card button,
    .st-key-dedup_toolbar_card button {{
        white-space: nowrap !important;
    }}
    """
    + soft_secondary_buttons_css(["dedup_control_card", "dedup_toolbar_card"])
)

# ==========================
# 光泽进度控制台卡片（适配同步后端，绝不造假死按钮）
# ==========================

run_clicked = False
detection_feedback: tuple[str, list[dict]] | None = st.session_state.pop(
    "_dedup_last_feedback", None
)
threshold = int(st.session_state.get("dedup_threshold", 15))
prev_run_data = st.session_state.get("detection_run")
available_ids = {int(item["id"]) for item in available}
has_valid_run = bool(
    prev_run_data
    and (
        "checked_ids" not in prev_run_data
        or prev_run_data.get("checked_ids") == available_ids
    )
)
has_completed_run = has_valid_run or bool(preview_groups)
progress_pct = 100 if has_completed_run else (18 if available else 0)
if has_completed_run:
    status_headline = (
        "重复检测已完成，结果已就绪"
        if preview_groups
        else "重复检测已完成，未发现重复或相似图片"
    )
else:
    status_headline = (
        "就绪：点击右侧开始执行重复检测" if available else "暂无可检测图片，请先完成本地扫描"
    )
pct_display = "100%" if has_completed_run else ("待检测" if available else "0%")
scan_ring_icon = svg_icon_img("scan_box", PRIMARY, size=26, stroke_width=2.3)

with st.container(border=True, key="dedup_control_card"):
    ctrl_left, ctrl_right = st.columns([3.8, 1.55], vertical_alignment="center", gap="medium")
    with ctrl_left:
        st.html(
            f'<div style="display:flex;align-items:center;gap:16px">'
            # 发光绿环扫描图标
            f'<div style="width:54px;height:54px;border-radius:50%;flex-shrink:0;'
            f'background:radial-gradient(circle, #FFFFFF 52%, #DCFCE7 100%);'
            f'border:3px solid #22C55E;box-shadow:0 0 0 5px rgba(34,197,94,0.14), 0 4px 14px rgba(22,163,74,0.22);'
            f'display:flex;align-items:center;justify-content:center">{scan_ring_icon}</div>'
            # 中间文案 + 斜纹光泽翠绿渐变进度条 + 底部统计小项
            f'<div style="flex:1;min-width:0">'
            f'<div style="display:flex;align-items:baseline;justify-content:space-between;gap:10px;margin-bottom:4px">'
            f'<div>'
            f'<div style="font-size:18px;font-weight:800;color:{TEXT_PRIMARY};line-height:1.25">'
            f'{html.escape(status_headline)}</div>'
            f'<div style="font-size:13px;color:{TEXT_SECONDARY};margin-top:2px">'
            f'基于文件指纹（SHA-256）与图像相似度（pHash）进行智能比对 · 原图全程只读</div>'
            f'</div>'
            f'<div style="font-size:20px;font-weight:800;color:{PRIMARY};font-variant-numeric:tabular-nums;'
            f'white-space:nowrap">{pct_display}</div>'
            f'</div>'
            # 发光液态翠绿玻璃管进度条
            f'<div style="width:100%;height:12px;border-radius:999px;'
            f'background:rgba(205,240,224,0.72);border:1px solid rgba(255,255,255,0.88);overflow:hidden;'
            f'margin:8px 0 9px;box-shadow:inset 0 2px 4px rgba(15,118,72,0.14)">'
            f'<div style="width:{progress_pct}%;height:100%;border-radius:999px;'
            f'background:linear-gradient(180deg, rgba(255,255,255,0.42) 0%, rgba(255,255,255,0.0) 48%), '
            f'repeating-linear-gradient(-45deg, rgba(255,255,255,0.20) 0px, rgba(255,255,255,0.20) 8px, '
            f'transparent 8px, transparent 16px), linear-gradient(90deg, #4ADE80 0%, #22C55E 52%, #138A3E 100%);'
            f'box-shadow:0 0 14px rgba(34,197,94,0.55), inset 0 1px 0 rgba(255,255,255,0.65)"></div>'
            f'</div>'
            # 底部统计小项
            f'<div style="display:flex;align-items:center;flex-wrap:wrap;gap:22px;font-size:13px;color:{TEXT_SECONDARY}">'
            f'<span>已扫描：<b style="color:{TEXT_PRIMARY};font-variant-numeric:tabular-nums">{len(indexed):,} 项</b></span>'
            f'<span>已发现重复组：<b style="color:{TEXT_PRIMARY};font-variant-numeric:tabular-nums">{len(preview_groups):,} 组</b>（实时更新）</span>'
            f'<span>当前规则：<b style="color:{PRIMARY_HOVER}">pHash ≤ {threshold}</b></span>'
            f'</div>'
            f'</div></div>'
        )
    with ctrl_right:
        with st.container(horizontal=True, horizontal_alignment="right", gap="small"):
            with st.popover(f"⚙️ 严格度 ≤ {threshold}", width="content"):
                threshold = st.slider(
                    "相似判定严格度（差异度上限，0–32，数值越小越严格）",
                    min_value=0,
                    max_value=32,
                    key="dedup_threshold",
                )
                st.caption("数值越小要求越严格，建议默认 15。")

            run_clicked = st.button(
                "▶ 开始检测",
                type="primary",
                disabled=not available,
                key="dedup_run_btn",
                width="content",
            )

    if len(available) > 200:
        st.warning(f"当前共有 {len(available)} 张图片参与两两比对，检测耗时可能较长，请耐心等待。")

if run_clicked and available:
    image_paths = [item["file_path"] for item in available]
    with st.spinner("正在执行 SHA-256 与 pHash 相似度检测，请稍候……"):
        duplicate_result = find_duplicate_files(image_paths)
        similarity_result = find_similar_images(image_paths, threshold)
        similar_groups = group_similar_images(similarity_result["pairs"])
        summary = save_detection_results(duplicate_result, similarity_result, similar_groups)

    # 严格保持原有 st.session_state["detection_run"] 数据结构不变，附加 checked_ids 校验媒体库变更
    st.session_state["detection_run"] = {
        "threshold": threshold,
        "duplicate_result": duplicate_result,
        "similarity_result": similarity_result,
        "similar_groups": similar_groups,
        "summary": summary,
        "checked_ids": available_ids,
    }
    st.session_state["dedup_selected_groups"] = set()
    for k in [key for key in st.session_state if key.startswith("dedup_chk_")]:
        del st.session_state[k]
    st.session_state["_dedup_last_feedback"] = (
        f"检测完成：发现完全重复 {summary['duplicate_groups']} 组（{summary['duplicate_files']} 个文件）、"
        f"视觉相似 {summary['similarity_groups']} 组（{summary['similarity_pairs']} 对），结果已保存。",
        duplicate_result["errors"] + similarity_result["errors"],
    )
    st.rerun()

# 组装分组视图与全局偏好映射（单次轻量 SQL 查询）
run_data = st.session_state.get("detection_run")
all_groups = _build_group_records(
    run_data=run_data,
    saved_dup_rows=saved_dup_rows,
    saved_sim_rows=saved_sim_rows,
    media_by_id=media_by_id,
    media_by_path=media_by_path,
)

all_group_member_ids = [
    int(m["id"]) for grp in all_groups for m in grp["members"]
]
prefs_map_all = get_preferences_map(all_group_member_ids) if all_group_member_ids else {}

dup_group_count = sum(1 for g in all_groups if g["kind"] == "exact")
sim_group_count = sum(1 for g in all_groups if g["kind"] == "similar")
total_reclaimable = _calc_deduped_reclaimable_bytes(all_groups)
if total_reclaimable > 0:
    st.session_state["dedup_reclaimable_label"] = f"可释放 {format_file_size(total_reclaimable)}"
else:
    st.session_state.pop("dedup_reclaimable_label", None)

resolved_group_uids: set[str] = set()
kept_member_ids: set[int] = set()
for grp in all_groups:
    grp_kept = [
        int(m["id"])
        for m in grp["members"]
        if (prefs_map_all.get(int(m["id"])) or {}).get("selection_status") == SELECTION_KEEP
    ]
    if grp_kept:
        resolved_group_uids.add(grp["uid"])
        kept_member_ids.update(grp_kept)

# ==========================
# 4 列带右侧 3D 玻璃图 KPI 卡片
# ==========================

render_kpi_row(
    [
        {
            "label": "已扫描媒体",
            "value": f"{len(indexed):,} 项",
            "tone": "green",
            "icon": "image",
            "subtext": f"可参与检测 {len(available):,} 张图片",
            "asset": "kpi_scan.png",
        },
        {
            "label": "重复组数量",
            "value": f"{len(all_groups):,} 组",
            "tone": "green",
            "icon": "layers",
            "subtext": f"完全相同 {dup_group_count} · 高度相似 {sim_group_count}",
            "asset": "kpi_groups.png",
        },
        {
            "label": "可释放空间",
            "value": format_file_size(total_reclaimable),
            "tone": "amber",
            "icon": "storage",
            "subtext": "清理后可释放的存储空间",
            "asset": "kpi_space.png",
        },
        {
            "label": "已选最优",
            "value": f"{len(resolved_group_uids):,} 项",
            "tone": "purple",
            "icon": "check",
            "subtext": f"共已标记保留 {len(kept_member_ids):,} 张照片",
            "asset": "kpi_best.png",
        },
    ]
)

if missing_count:
    st.warning(f"有 {missing_count} 条记录对应的原文件已不在原路径，检测时将自动跳过。")

if detection_feedback:
    msg, errs = detection_feedback
    st.success(msg)
    if errs:
        with st.expander(f"查看未能处理的文件（{len(errs)} 个）"):
            for err in errs:
                st.write(f"{err['path']}：{err['error']}")

if not available:
    st.info("还没有可检测的图片。请先前往「本地扫描」页面选择文件夹并完成扫描。")
    st.stop()

# ==========================
# 果冻绿筛选工具栏 + 独立大圆角重复组卡片列表
# ==========================

with st.container(border=True, key="dedup_toolbar_card"):
    bar_left, bar_right = st.columns([2.7, 2.5], vertical_alignment="center", gap="medium")
    with bar_left:
        raw_filter = st.segmented_control(
            "按检测类型筛选重复组",
            options=FILTER_OPTIONS,
            default="全部重复组",
            label_visibility="collapsed",
            key="dedup_filter_seg",
        )
        # 严格空值兜底：取消选中胶囊时自动回退到「全部重复组」
        active_filter = raw_filter or "全部重复组"

    if active_filter == "完全相同":
        filtered_groups = [g for g in all_groups if g["kind"] == "exact"]
    elif active_filter == "高度相似":
        filtered_groups = [g for g in all_groups if g["kind"] == "similar"]
    elif active_filter == "待人工确认":
        filtered_groups = [g for g in all_groups if g["uid"] not in resolved_group_uids]
    else:
        filtered_groups = all_groups

    # 同步当前可见分组到 session_state，供右侧 keyed fragment 实时计算勾选导出清单
    st.session_state["_dedup_visible_groups"] = filtered_groups

    with bar_right:
        _render_batch_toolbar_fragment()

disposition_notice = st.session_state.pop("dedup_disposition_notice", None)
if disposition_notice:
    notice_level, notice_message = disposition_notice
    if notice_level == "warning":
        st.warning(notice_message)
    else:
        st.success(notice_message)

if not all_groups:
    if has_completed_run:
        empty_state_card(
            "未发现重复或相似照片",
            f"已按规则 pHash ≤ {threshold} 完成全部 {len(available)} 张图片比对，当前媒体库中暂无完全相同或高度相似照片。",
        )
    else:
        empty_state_card(
            "还没有重复或相似检测记录",
            "点击上方果冻绿「▶ 开始检测」按钮，即可识别完全相同与视觉相似照片组。",
        )
elif not filtered_groups:
    empty_state_card(
        f"「{active_filter}」下暂无匹配分组",
        "可切换其他筛选胶囊查看全部结果，或调整「严格度」上限重新检测。",
    )
else:
    for grp in filtered_groups:
        _render_group_row_fragment(grp)
