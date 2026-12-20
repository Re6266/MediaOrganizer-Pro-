"""安全整理——整理预览 → 确认 → 执行 → 日志。

三个标签页对应 F17 的完整安全流程：
1. 整理预览：选择范围、整理方式、冲突策略与目标目录，生成预览并导出清单；
2. 确认与执行：二次确认后才执行，逐项核对哈希并展示结果；
3. 人工标记与日志：给照片组成员标记保留/待删，查看历史操作日志。
系统不自动删除任何文件，也绝不静默覆盖。
"""

from __future__ import annotations

import streamlit as st

from modules import safe_organizer
from modules.media_library import list_manual_groups
from modules.safe_organizer import (
    ON_CONFLICT_RENAME,
    ON_CONFLICT_SKIP,
    OP_COPY,
    OP_MOVE,
)
from ui.components import (
    CARD_BG,
    CARD_BORDER,
    GLASS_BLUR,
    RADIUS_CARD,
    SHADOW_CARD,
    apply_workbench_chrome,
    empty_state_card,
    format_file_size,
    inject_key_css,
    render_hero_banner,
    render_workflow_stepper,
    section_label,
)

# 页面底座


apply_workbench_chrome("安全整理", ":material/cleaning_services:", active_page="storage")
render_hero_banner(
    "安全整理",
    "先预览、再确认、后执行：移动或复制归档前逐项检查冲突，全程记录操作日志，绝不静默覆盖或删除原文件。",
    icon="storage",
    mascot_message="整理前我会先把每一项的源路径和目标路径列给你看，确认无误后再动手，原图安全有保障！💚",
    show_scan_graphic=False,
)
render_workflow_stepper(6)

# 玻璃卡片局部样式（仅作用于本页容器，不覆写全局 DOM）
inject_key_css(
    f"""
    .st-key-p6_card_preview,
    .st-key-p6_card_execute,
    .st-key-p6_card_mark,
    .st-key-p6_card_logs {{
        background: {CARD_BG};
        backdrop-filter: {GLASS_BLUR};
        -webkit-backdrop-filter: {GLASS_BLUR};
        border-top: 1.5px solid rgba(255, 255, 255, 1) !important;
        border-left: 1.5px solid rgba(255, 255, 255, 0.92) !important;
        border-right: 1px solid {CARD_BORDER} !important;
        border-bottom: 1px solid rgba(162, 202, 202, 0.52) !important;
        border-radius: {RADIUS_CARD} !important;
        box-shadow: {SHADOW_CARD};
        padding: 16px 18px;
    }}
    """
)

_SCOPE_LABELS = {
    "全部媒体": "all",
    "仅待删标记": "pending_delete",
    "仅保留标记": "keep",
}
_OPERATION_LABELS = {
    "复制副本（源文件保留，仅复制一份）": OP_COPY,
    "移动归档（源文件移入归档目录）": OP_MOVE,
}
_CONFLICT_LABELS = {
    "跳过冲突项（推荐，绝不覆盖）": ON_CONFLICT_SKIP,
    "自动重命名（追加序号后执行）": ON_CONFLICT_RENAME,
}
_DISPOSITION_LABELS = {
    "未设置": "unset",
    "保留": "keep",
    "待删": "delete",
}

tab_preview, tab_execute, tab_mark = st.tabs(["① 整理预览", "② 确认与执行", "③ 人工标记与日志"])


# Tab 1：整理预览

with tab_preview:
    with st.container(key="p6_card_preview"):
        section_label("整理范围与方式")
        scope_label = st.selectbox("整理范围", list(_SCOPE_LABELS.keys()))
        operation_label = st.radio(
            "整理方式", list(_OPERATION_LABELS.keys()), horizontal=True
        )
        st.caption("复制副本会保留原文件并在目标目录生成副本；移动归档会将原文件移入归档目录。")
        conflict_label = st.radio(
            "目标路径冲突时", list(_CONFLICT_LABELS.keys()), horizontal=True
        )
        default_target = safe_organizer._default_target_root()
        target_text = st.text_input(
            "归档目标目录",
            value=str(default_target),
            help="原始媒体与 AI 合成作品会分别放入该目录下的“原始媒体”和“AI合成作品”子目录。",
        )

    if st.button("生成整理预览", type="primary", icon=":material/visibility:"):
        try:
            entries = safe_organizer.collect_organization_entries(
                _SCOPE_LABELS[scope_label]
            )
            if not entries:
                st.warning("当前范围内没有可整理的媒体，请调整范围或先扫描导入媒体。")
                st.session_state.pop("week7_plan", None)
            else:
                plan = safe_organizer.build_organization_plan(
                    entries,
                    target_text,
                    operation=_OPERATION_LABELS[operation_label],
                    on_conflict=_CONFLICT_LABELS[conflict_label],
                )
                st.session_state["week7_plan"] = plan
                st.success("整理预览已生成，本步骤不会改动任何文件。请前往「② 确认与执行」。")
        except ValueError as exc:
            st.error(f"生成预览失败：{exc}")

    plan = st.session_state.get("week7_plan")
    if plan:
        st.divider()
        summary = plan["summary"]
        c1, c2, c3, c4, c5 = st.columns(5)
        c1.metric("计划总数", summary["total"])
        c2.metric("可执行", summary["ready"])
        c3.metric("冲突", summary["conflict"])
        c4.metric("源缺失", summary["source_missing"])
        c5.metric("待人工确认", summary["review_only"])

        st.caption(
            f"目标根目录：`{plan['target_root']}`　|　整理方式：{'移动' if plan['operation'] == OP_MOVE else '复制'}"
        )

        table_rows = []
        for item in plan["items"]:
            badge = {
                "ready": "可执行",
                "conflict": "冲突",
                "source_missing": "源缺失",
            }.get(item["status"], item["status"])
            table_rows.append(
                {
                    "文件名": item["source_name"],
                    "源路径": item["source_path"],
                    "目标路径": item["target_path"],
                    "状态": badge,
                    "动作": "仅清单确认" if item["action"] == "review_only" else (
                        "移动" if item["operation"] == OP_MOVE else "复制"
                    ),
                    "类型": "AI合成" if item["is_generated"] else "原始媒体",
                    "大小": format_file_size(item["source_size"]),
                }
            )
        st.dataframe(table_rows, width="stretch", hide_index=True)

        st.download_button(
            "下载整理清单（CSV）",
            data=safe_organizer.export_plan_csv(plan),
            file_name="MediaOrganizer_整理清单.csv",
            mime="text/csv",
            icon=":material/download:",
        )

# Tab 2：确认与执行


with tab_execute:
    plan = st.session_state.get("week7_plan")
    if not plan:
        empty_state_card(
            "尚未生成整理预览",
            "请先在「① 整理预览」中选择范围与方式并生成预览，确认后才能执行。",
        )
    else:
        with st.container(key="p6_card_execute"):
            section_label("执行前确认")
            st.write(
                f"本次计划共 **{plan['summary']['total']}** 项，其中可执行 "
                f"**{plan['summary']['ready']}** 项、冲突 **{plan['summary']['conflict']}** 项、"
                f"源缺失 **{plan['summary']['source_missing']}** 项、待人工确认 "
                f"**{plan['summary']['review_only']}** 项。"
            )
            st.caption(
                "待删标记项只列入清单，系统不会自动删除；冲突项按所选策略处理，不会静默覆盖任何文件。"
            )
            acknowledged = st.checkbox(
                "我已核对源路径与目标路径，了解文件将按上述计划整理",
                value=False,
            )

        if st.button("确认并执行", type="primary", icon=":material/play_arrow:", disabled=not acknowledged):
            with st.spinner("正在执行整理并逐项核对，请稍候……"):
                report = safe_organizer.execute_plan(plan, confirmed=True)
            st.session_state["week7_report"] = report
            # 执行后计划已失效，避免重复执行同一份计划
            st.session_state.pop("week7_plan", None)
            st.success(
                f"执行完成：成功 {report['stats']['success']} 项，"
                f"跳过 {report['stats']['skipped']} 项，失败 {report['stats']['failed']} 项。"
            )

        report = st.session_state.get("week7_report")
        if report:
            st.divider()
            section_label("执行结果")
            result_rows = []
            for item in report["results"]:
                result_rows.append(
                    {
                        "文件名": item["source_name"],
                        "最终状态": {
                            "success": "成功",
                            "failed": "失败",
                            "skipped": "跳过",
                        }.get(item["final_status"], item["final_status"]),
                        "最终路径": item.get("final_path") or "-",
                    }
                )
            st.dataframe(result_rows, width="stretch", hide_index=True)
            st.caption("详细的逐项操作记录可在「③ 人工标记与日志」中查看。")


# Tab 3：人工标记与日志


with tab_mark:
    with st.container(border=True, key="p6_pending_recycle"):
        section_label("待删照片", "来自重复检测与人工标记")
        pending = safe_organizer.collect_organization_entries("pending_delete")
        st.caption(f"待确认 {len(pending)} 张")
        if pending:
            st.dataframe([{"照片": e["file_name"], "路径": e["file_path"]} for e in pending],
                         hide_index=True, width="stretch")
            if st.button("生成回收站预览"):
                st.session_state["p6_recycle_preview"] = safe_organizer.pending_recycle_preview()
        preview = st.session_state.get("p6_recycle_preview", [])
        if preview:
            st.warning("确认后将移入系统回收站；已用于 AI 合成的照片会跳过。")
            st.dataframe([{"照片": e["file_name"], "路径": e["file_path"],
                           "保护": "已用于合成" if e["protected"] else ""} for e in preview],
                         hide_index=True, width="stretch")
            confirmed = st.checkbox("确认上述照片移入系统回收站", key="p6_recycle_confirm")
            if st.button("统一移入回收站", type="primary", disabled=not confirmed):
                st.session_state["p6_recycle_results"] = safe_organizer.execute_pending_recycle(preview, confirmed=True)
                st.session_state.pop("p6_recycle_preview", None)
                st.rerun()
        if st.session_state.get("p6_recycle_results"):
            st.dataframe(st.session_state["p6_recycle_results"], hide_index=True, width="stretch")
    with st.container(key="p6_card_mark"):
        section_label("照片组人工处置标记")
        manual_groups = list_manual_groups()
        if not manual_groups:
            st.caption("还没有人工照片组，可在「照片分组」页面先创建照片组。")
        else:
            group_options = {
                f"{group['group_name']}（#{group['group_id']}，{len(group['members'])} 项）": group
                for group in manual_groups
            }
            chosen_group_label = st.selectbox("选择照片组", list(group_options.keys()))
            chosen_group = group_options[chosen_group_label]

            from database import get_group_dispositions, set_group_item_disposition

            current = {row["media_id"]: row["disposition"] for row in get_group_dispositions(chosen_group["group_id"])}
            for member in chosen_group["members"]:
                media_id = member["id"]
                current_value = current.get(media_id, "unset")
                label_by_value = {value: key for key, value in _DISPOSITION_LABELS.items()}
                cols = st.columns([3, 2])
                cols[0].write(f"**{member['file_name']}**")
                picked = cols[1].selectbox(
                    "处置",
                    list(_DISPOSITION_LABELS.keys()),
                    index=list(_DISPOSITION_LABELS.values()).index(current_value),
                    key=f"disposition_{chosen_group['group_id']}_{media_id}",
                )
                new_value = _DISPOSITION_LABELS[picked]
                if new_value != current_value:
                    try:
                        safe_organizer.set_media_disposition(media_id, new_value)
                        st.toast(f"已更新 {member['file_name']} 的标记：{picked}")
                    except ValueError as exc:
                        st.error(str(exc))

            if st.button("导出待清理清单（含待删标记）", icon=":material/playlist_add_check:"):
                entries = safe_organizer.collect_organization_entries("pending_delete")
                if not entries:
                    st.info("当前没有“待删”标记的照片。")
                else:
                    delete_plan = safe_organizer.build_organization_plan(
                        entries,
                        safe_organizer._default_target_root(),
                        operation=OP_MOVE,
                        on_conflict=ON_CONFLICT_SKIP,
                    )
                    st.download_button(
                        "下载待清理清单（CSV）",
                        data=safe_organizer.export_plan_csv(delete_plan),
                        file_name="MediaOrganizer_待清理清单.csv",
                        mime="text/csv",
                        icon=":material/download:",
                    )

    st.divider()
    with st.container(key="p6_card_logs"):
        section_label("历史操作日志")
        logs = safe_organizer.list_operation_logs()
        if not logs:
            st.caption("暂无操作日志。")
        else:
            log_rows = []
            for log in logs:
                log_rows.append(
                    {
                        "时间": log["created_at"],
                        "操作": log["operation_type"],
                        "目标路径": log["target_path"],
                        "状态": {
                            "success": "成功",
                            "failed": "失败",
                            "skipped": "跳过",
                        }.get(log["status"], log["status"]),
                        "说明": log["description"] or "",
                    }
                )
            st.dataframe(log_rows, width="stretch", hide_index=True)
