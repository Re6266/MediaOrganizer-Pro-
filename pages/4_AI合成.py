"""第 5–6 周联合页面：本地 AI 合成（接入真实媒体库照片组、持久化上传批次与统一结果入库）。"""

import io
from pathlib import Path
import tempfile
import uuid

import cv2
from PIL import Image
import streamlit as st

from config import APP_NAME
from modules.ai_analyzer import analyze_group, suggest_roles
from modules.command_parser import need_llm, parse_command
from modules.composition_manager import save_composition_result
from modules.generative_edit import (
    ENGINE_NAME as GEN_ENGINE_NAME,
    describe_vision as gen_describe_vision,
    expand_mask as gen_expand_mask,
    is_available as generative_available,
    redraw as generative_redraw,
    redraw_variants as gen_redraw_variants,
)
from modules.group_composition import ENGINE_NAME, compose_group
from modules.llm_client import (
    DEFAULT_MODEL as LLM_DEFAULT_MODEL,
    LLMError,
    is_configured,
    key_problem,
    parse_with_llm,
    rank_candidates,
)
from modules.local_blend import load_image
from modules.media_library import list_detected_groups, list_manual_groups
from modules.region_transfer import (
    TONE_PRESETS,
    apply_all as apply_region_edits,
    is_available as segment_model_available,
    recolor_from_sources,
    segment_masks,
)
from modules.ui_theme import apply_theme, page_header, section_label, workflow_stepper
from modules.week5_adapter import (
    compute_upload_batch_signature,
    ensure_manual_group_from_detected,
    get_capabilities_status,
    register_uploaded_batch,
    validate_group_media_items,
)

apply_theme("本地 AI 合成", "✨", active_page="ai")

page_header(
    "",
    "本地 AI 合成",
    "支持从媒体库照片组选择或上传新照片组；生成先看预览，确认后再正式入库（自动记录来源与版本）。",
)
workflow_stepper(4)

caps = get_capabilities_status()
if caps["face_landmarks"]["available"]:
    st.success(
        f"{caps['basic_fusion']['detail']} {caps['face_landmarks']['detail']}",
        icon="✅",
    )
else:
    st.warning(
        f"{caps['basic_fusion']['detail']} {caps['face_landmarks']['detail']}",
        icon="⚠️",
    )

with st.expander("查看当前环境能力分层状态", expanded=False):
    st.write(f"- **基础本地融合：** {'可用' if caps['basic_fusion']['available'] else '不可用'}（{caps['basic_fusion']['detail']}）")
    st.write(f"- **人脸关键点定位：** {caps['face_landmarks']['level']}（{caps['face_landmarks']['detail']}）")
    st.write(f"- **区域分割（改色/换背景/重绘蒙版）：** {'可用' if caps['region_segmentation']['available'] else '不可用'}（{caps['region_segmentation']['detail']}）")
    st.write(f"- **可选生成式重绘：** {'可用' if caps['generative_redraw']['available'] else '不可用'}（{caps['generative_redraw']['detail']}）")
    st.write(f"- **可选 DeepSeek 语言/视觉接口：** {'已配置' if caps['external_llm']['available'] else '未配置'}（{caps['external_llm']['detail']}）")

st.info(
    "页面导航：1 提交照片组（媒体库 / 上传） → 2 照片分析 → 3 快速合成 / 4 精细融合 / 5 局部编辑 → "
    "确认预览后「正式保存到结果库」→ 前往「5 结果管理与选片」查看来源与重生成。",
    icon="ℹ️",
)


def _pil_to_png_bytes(pil_img: Image.Image) -> bytes:
    buf = io.BytesIO()
    pil_img.save(buf, format="PNG")
    return buf.getvalue()


def _bgr_to_pil(bgr_img) -> Image.Image:
    return Image.fromarray(cv2.cvtColor(bgr_img, cv2.COLOR_BGR2RGB))


def _render_formal_save_box(preview: dict, *, button_key: str, save_label: str = "正式保存到合成结果库"):
    """统一的预览确认与正式入库组件（区分预览与正式版本，重复点击幂等）。"""
    saved_map = st.session_state.setdefault("ai_saved_preview_map", {})
    preview_id = preview["preview_id"]
    existing_saved = saved_map.get(preview_id)

    if existing_saved:
        st.success(
            f"已正式保存：版本 v{existing_saved['version_no']} · 任务 #{existing_saved['composition_id']}"
            f"（媒体记录 #{existing_saved['media_id']}）。可前往左侧「5 结果管理与选片」查看来源、版本对照与重新生成。"
        )
        return

    st.info("当前展示为**生成预览**（尚未写入正式合成结果库，不占用版本号）。")
    if st.button(save_label, type="primary", key=button_key):
        try:
            detail = save_composition_result(
                group_id=preview["group_id"],
                mode=preview["mode"],
                operation_type=preview["operation_type"],
                user_instruction=preview.get("user_instruction", ""),
                params=preview.get("params") or {},
                prompt=preview.get("prompt"),
                model_name=preview.get("model_name"),
                sources=preview["sources"],
                image_bytes=preview["image_bytes"],
            )
            saved_map[preview_id] = {
                "composition_id": detail["composition_id"],
                "version_no": detail["version_no"],
                "media_id": detail["media_id"],
                "output_path": detail["output_path"],
            }
            st.session_state["ai_saved_preview_map"] = saved_map
            st.rerun()
        except Exception as exc:
            st.error(f"正式保存失败（未生成半成品记录）：{exc}")


# ==========================================
# 1. 提交照片组（媒体库照片组 / 持久化上传）
# ==========================================
section_label("1. 提交照片组", "至少 2 张，最多 8 张 · 支持媒体库照片组与本地上传")

input_source = st.radio(
    "选择照片来源",
    ["从媒体库照片组选择", "上传本次照片组"],
    horizontal=True,
    key="ai_input_source_mode",
)

active_group_id = None
active_group_name = ""
active_items = []

if input_source == "从媒体库照片组选择":
    manual_groups = list_manual_groups()
    detected_groups = list_detected_groups()
    library_choices = {}
    for g in manual_groups:
        library_choices[f"人工组 · {g['group_name']} 〔#{g['group_id']}〕"] = ("manual", g)
    for g in detected_groups:
        library_choices[f"候选组（需转换） · {g['kind']} #{g['group_id']}"] = ("detected", g)

    if not library_choices:
        st.info("媒体库中暂无照片组。你可以切换到「上传本次照片组」，或先在「3 媒体浏览与照片组」创建照片组。")
    else:
        selected_lib_label = st.selectbox("选择照片组", list(library_choices), key="ai_library_group_select")
        kind_tag, chosen_group = library_choices[selected_lib_label]

        if kind_tag == "detected":
            valid_cand, invalid_cand = validate_group_media_items(chosen_group["members"])
            st.warning(
                f"当前选中的是第 3 周检测候选组（{chosen_group['kind']} #{chosen_group['group_id']}），"
                "不能直接将其 ID 写入合成任务；点击下方按钮将有效照片显式转换为一条可合成人工组。"
            )
            if invalid_cand:
                with st.expander(f"候选组中不可用于合成的文件（{len(invalid_cand)} 个）"):
                    for bad in invalid_cand:
                        st.caption(f"- {bad['file_name']}：{bad['reason']}")
            if st.button("将此候选组转为可合成人工组", type="primary", key=f"conv_cand_{chosen_group['kind']}_{chosen_group['group_id']}"):
                try:
                    new_gid = ensure_manual_group_from_detected(chosen_group)
                    st.success(f"已创建可合成人工组 #{new_gid}，请在上方下拉框中选择该人工组。")
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
        else:
            valid_items, invalid_items = validate_group_media_items(chosen_group["members"])
            if invalid_items:
                with st.expander(f"已自动跳过不可用于合成的成员（{len(invalid_items)} 个）"):
                    for bad in invalid_items:
                        st.caption(f"- {bad['file_name']}：{bad['reason']}")
            if len(valid_items) < 2:
                st.warning("该人工组中有效的本地原始图片不足 2 张，请先补充有效图片或选择其他组。")
            elif len(valid_items) > 8:
                st.info(f"该组共有 {len(valid_items)} 张有效照片，单次合成最多使用 8 张，请勾选本次参与合成的照片：")
                item_by_id = {item["id"]: item for item in valid_items}
                picked_ids = st.multiselect(
                    "选择 2–8 张照片",
                    list(item_by_id),
                    default=list(item_by_id)[:8],
                    format_func=lambda mid: f"{item_by_id[mid]['file_name']} 〔#{mid}〕",
                    max_selections=8,
                    key=f"ai_pick_members_{chosen_group['group_id']}",
                )
                if len(picked_ids) >= 2:
                    active_group_id = int(chosen_group["group_id"])
                    active_group_name = chosen_group["group_name"]
                    active_items = [item_by_id[mid] for mid in picked_ids]
            else:
                active_group_id = int(chosen_group["group_id"])
                active_group_name = chosen_group["group_name"]
                active_items = valid_items
else:
    uploads = st.file_uploader(
        "上传同一组照片（将存入独立批次目录并自动登记至媒体库，不覆盖历史记录）",
        type=["jpg", "jpeg", "png", "webp", "bmp"],
        accept_multiple_files=True,
        key="group_uploader",
    )
    if uploads:
        if len(uploads) > 8:
            st.info("单次最多使用前 8 张照片。")
            uploads = uploads[:8]
        if len(uploads) < 2:
            st.warning("请至少上传 2 张同一组照片。")
        else:
            sig = compute_upload_batch_signature(uploads)
            batch_cache = st.session_state.setdefault("uploaded_batch_registry", {})
            if sig not in batch_cache:
                try:
                    batch_cache[sig] = register_uploaded_batch(uploads)
                    st.session_state["uploaded_batch_registry"] = batch_cache
                except ValueError as exc:
                    st.error(str(exc))
            cached_batch = batch_cache.get(sig)
            if cached_batch:
                active_group_id = int(cached_batch["group_id"])
                active_group_name = cached_batch["group_name"]
                # 二次验证磁盘仍在
                active_items, invalid_up = validate_group_media_items(cached_batch["items"])
                if invalid_up:
                    st.warning("部分已导入的上传文件当前缺失或损坏，请重新上传。")
                if len(active_items) < 2:
                    active_group_id = None
                    active_items = []

if active_group_id is not None and len(active_items) >= 2:
    st.success(f"当前已就绪照片组：**{active_group_name}**〔组 #{active_group_id}〕 · 共 {len(active_items)} 张有效照片")
    columns = st.columns(min(4, len(active_items)))
    for index, item in enumerate(active_items):
        with columns[index % len(columns)]:
            st.image(str(item["file_path"]), use_container_width=True)
            st.caption(f"{index + 1}. {item['file_name']} 〔#{item['id']}〕")

    paths = [item["file_path"] for item in active_items]
    with st.spinner("正在本地分析照片亮度、色温与人脸区域……"):
        analyses = analyze_group(paths)
        suggestion = suggest_roles(analyses)

    section_label("2. 照片分析结果", "本地统计 · 可复现 · 不代表调用语言模型")
    st.dataframe(
        [
            {
                "序号": idx + 1,
                "文件": item_meta["file_name"],
                "媒体ID": f"#{item_meta['id']}",
                "亮度": analysis.get("brightness"),
                "对比度": analysis.get("contrast"),
                "色温": analysis.get("temperature"),
                "清晰度": analysis.get("sharpness"),
                "人脸区域": analysis.get("face_source"),
            }
            for idx, (item_meta, analysis) in enumerate(zip(active_items, analyses))
        ],
        use_container_width=True,
        hide_index=True,
    )

    # 构造无歧义映射：UI 使用 media_id；指令解析在存在重名时自动带 #id 区分
    id_to_item = {int(item["id"]): item for item in active_items}
    raw_names = [item["file_name"] for item in active_items]
    has_dup_names = len(raw_names) != len(set(raw_names))
    cmd_labels = [
        f"{item['file_name']} 〔#{item['id']}〕" if has_dup_names else item["file_name"]
        for item in active_items
    ]
    cmd_label_to_item = dict(zip(cmd_labels, active_items))
    path_to_item = {str(Path(item["file_path"]).resolve()): item for item in active_items}
    photos_for_llm = [
        {
            "name": lbl,
            "brightness": analysis.get("brightness"),
            "temperature": analysis.get("temperature"),
            "sharpness": analysis.get("sharpness"),
        }
        for lbl, analysis in zip(cmd_labels, analyses)
    ]

    def _display_name(mid: int) -> str:
        it = id_to_item[int(mid)]
        return f"{it['file_name']} 〔#{it['id']}〕"

    page_tabs = st.tabs(["3. 快速合成", "4. 精细融合", "5. 局部编辑"])

    # ==========================================
    # Tab 1: 3. 快速合成（一句话）
    # ==========================================
    with page_tabs[0]:
        section_label("3. 快速合成（一句话）", "本地规则 A + DeepSeek B 混合解析")
        st.caption(
            "适合直接说需求：能改表情、光线，以及头发/衣服的颜色来源。明确的指令由本地规则"
            "直接解析、不联网；口语化或模糊的说法才交给 DeepSeek 理解。原图不上传，只发送"
            "文件名与本地统计摘要。要换发型或衣服款式，请到「5. 局部编辑 → 5.2 生成式重绘」。"
        )

        examples = [
            "用照片1做底图，取照片2的笑容，光线用照片3的暖光",
            "笑得自然一点，光线暖一点",
            "底图用第1张，表情取第2张，强度80%",
        ]
        ex_cols = st.columns(len(examples))
        for ex_index, example in enumerate(examples):
            if ex_cols[ex_index].button(example, key=f"example_{ex_index}", use_container_width=True):
                st.session_state["compose_command_text"] = example
                st.rerun()

        parse_mode = st.radio(
            "解析方式",
            ["auto", "llm", "rule"],
            format_func=lambda value: {
                "auto": "混合模式（规则优先，看不懂才问大模型）",
                "llm": "强制智能理解（每次都调用 DeepSeek）",
                "rule": "只用本地规则（完全不联网）",
            }[value],
            horizontal=True,
            key="compose_parse_mode",
        )
        if parse_mode == "llm" and not is_configured():
            st.warning(
                "还没配置 DeepSeek key。请在项目根目录新建 .env（可复制 .env.example），"
                "填入 DEEPSEEK_API_KEY 后重启应用。",
                icon="⚠️",
            )

        st.text_input(
            "你想怎么合成",
            key="compose_command_text",
            placeholder="例如：用第1张做底图，取第2张的笑容，光线用第3张的暖光",
        )

        def run_parse(command_text: str, mode: str) -> None:
            rule_command = parse_command(command_text, cmd_labels)
            chosen = rule_command
            route = "本地规则"
            used_llm = False
            llm_model = ""
            st.session_state["parsed_llm_error"] = ""

            if need_llm(rule_command, mode):
                if is_configured():
                    with st.spinner("DeepSeek 正在理解你的要求……"):
                        try:
                            chosen = parse_with_llm(command_text, cmd_labels, photos_for_llm)
                            route = "DeepSeek 语义理解"
                            used_llm = True
                            llm_model = LLM_DEFAULT_MODEL
                        except LLMError as exc:
                            st.session_state["parsed_llm_error"] = str(exc)
                            chosen = rule_command
                else:
                    reason = key_problem()
                    st.info(
                        f"未配置 key（{reason}），本次使用本地规则解析。"
                        if reason else "未配置 key，本次使用本地规则解析。"
                    )

            if not chosen.base and suggestion.get("base"):
                sug_item = path_to_item.get(str(Path(suggestion["base"]).resolve()))
                if sug_item:
                    chosen.base = cmd_labels[active_items.index(sug_item)]
                    chosen.reason += "；底图未指定，已按清晰度自动推荐"

            st.session_state["parsed_command"] = chosen.to_dict()
            st.session_state["parsed_route"] = route
            st.session_state["parsed_used_llm"] = used_llm
            st.session_state["parsed_llm_model"] = llm_model
            st.session_state["parsed_from_text"] = command_text
            st.session_state["parsed_suspicious"] = rule_command.suspicious
            st.session_state["parsed_suspicion_reason"] = rule_command.suspicion_reason

        if st.button("解析指令", type="primary"):
            command_text = st.session_state.get("compose_command_text", "").strip()
            if not command_text:
                st.warning("先写一句话再解析。")
            else:
                run_parse(command_text, parse_mode)

        parsed = st.session_state.get("parsed_command")
        if parsed:
            parsed_route = st.session_state.get("parsed_route", "本地规则")
            st.markdown(f"**解析结果** · 来源：{parsed_route}")
            llm_error = st.session_state.get("parsed_llm_error")
            if llm_error:
                st.warning(
                    f"智能解析的结果没有被采用：{llm_error}。下面是本地规则的理解，如果不符合你的意思，请换个说法。",
                    icon="⚠️",
                )
            if st.session_state.get("parsed_suspicious") and parsed_route == "本地规则":
                st.warning(
                    f"规则层拿不准这句话：{st.session_state.get('parsed_suspicion_reason', '')}。建议用智能理解重新解析。",
                    icon="⚠️",
                )
            st.write(
                f"- 底图：{parsed['base'] or '未指定'}　"
                f"表情参考：{parsed['expression'] or '不使用'}　"
                f"光线参考：{parsed['lighting'] or '不使用'}"
            )
            if parsed.get("hair_source") or parsed.get("clothes_source"):
                def _region_strength(value):
                    return value if value is not None else "0.75（默认）"
                st.write(
                    f"- 发色来源：{parsed.get('hair_source') or '不改'}"
                    f"（强度 {_region_strength(parsed.get('hair_strength'))}）　"
                    f"衣色来源：{parsed.get('clothes_source') or '不改'}"
                    f"（强度 {_region_strength(parsed.get('clothes_strength'))}）"
                )
            st.write(
                f"- 表情强度：{parsed['expression_strength']}　"
                f"嘴部强度：{parsed['mouth_strength'] if parsed.get('mouth_strength') is not None else '1.0（照搬默认）'}　"
                f"光照强度：{parsed['lighting_strength']}"
            )
            st.write(
                f"- 算法：{parsed['blend_mode']}　"
                f"嘴型变形：{parsed['warp_strength']}　"
                f"眼部强度：{parsed.get('eye_strength')}"
            )
            if parsed.get("reason"):
                st.caption(parsed["reason"])

            if parsed_route == "本地规则" and is_configured():
                if st.button("用智能理解重新解析", key="reparse_with_llm"):
                    raw_text = st.session_state.get("compose_command_text", "").strip()
                    if raw_text:
                        run_parse(raw_text, "llm")
                        st.rerun()
                    else:
                        st.warning("输入框为空，无法重新解析。")

            if st.button("按这个方案生成预览", key="generate_from_command", type="primary"):
                raw_text = st.session_state.get("compose_command_text", "").strip()
                if raw_text and raw_text != st.session_state.get("parsed_from_text"):
                    run_parse(raw_text, parse_mode)
                    parsed = st.session_state.get("parsed_command") or parsed
                    st.caption("检测到指令文字已修改，已按新指令重新解析后再生成。")

                base_entry = cmd_label_to_item.get(parsed.get("base"))
                if not base_entry:
                    st.error("指令里没有匹配到有效底图，无法生成。")
                else:
                    recolor_plan = [
                        (region, parsed.get(source_key), parsed.get(strength_key), label_cn, role_key)
                        for region, source_key, strength_key, label_cn, role_key in (
                            ("hair", "hair_source", "hair_strength", "头发", "hair_color"),
                            ("clothes", "clothes_source", "clothes_strength", "衣服", "clothes_color"),
                        )
                        if parsed.get(source_key) and parsed.get(source_key) in cmd_label_to_item
                    ]
                    expr_entry = cmd_label_to_item.get(parsed.get("expression"))
                    light_entry = cmd_label_to_item.get(parsed.get("lighting"))
                    has_fusion = bool(expr_entry or light_entry)
                    no_op = not recolor_plan and not has_fusion

                    if no_op:
                        st.warning(
                            "这条指令解析后没有任何可执行的改动：没有指定表情、光线或改色来源。"
                            "如果是想换发型、换衣服款式，请到「5. 局部编辑 → 5.2 生成式重绘」。"
                        )
                    else:
                        try:
                            recolored = None
                            recolor_reports = []
                            if recolor_plan:
                                with st.spinner("正在按指令改色……"):
                                    recolored, recolor_reports = recolor_from_sources(
                                        load_image(base_entry["file_path"]),
                                        [
                                            (
                                                region,
                                                load_image(cmd_label_to_item[src_lbl]["file_path"]),
                                                0.75 if strength is None else strength,
                                            )
                                            for region, src_lbl, strength, _, _ in recolor_plan
                                        ],
                                    )
                                for (_, _, _, label_cn, _), report in zip(recolor_plan, recolor_reports):
                                    if report.get("error"):
                                        st.warning(f"{label_cn}改色没有生效：{report['error']}")
                                    elif report.get("note"):
                                        st.caption(f"{label_cn}：{report['note']}")

                            quick_sources = [{"media_id": base_entry["id"], "feature_type": "base", "is_selected": True}]
                            if expr_entry:
                                quick_sources.append({"media_id": expr_entry["id"], "feature_type": "expression", "is_selected": True})
                            if light_entry:
                                quick_sources.append({"media_id": light_entry["id"], "feature_type": "lighting", "is_selected": True})
                            for _, src_lbl, _, _, role_key in recolor_plan:
                                quick_sources.append(
                                    {"media_id": cmd_label_to_item[src_lbl]["id"], "feature_type": role_key, "is_selected": True}
                                )

                            used_llm = bool(st.session_state.get("parsed_used_llm", False))
                            llm_model = st.session_state.get("parsed_llm_model", "") if used_llm else ""
                            req_hair_str = parsed.get("hair_strength")
                            req_clothes_str = parsed.get("clothes_strength")
                            eff_hair_str = (
                                0.75 if req_hair_str is None else float(req_hair_str)
                            ) if any(r == "hair" for r, *_ in recolor_plan) else None
                            eff_clothes_str = (
                                0.75 if req_clothes_str is None else float(req_clothes_str)
                            ) if any(r == "clothes" for r, *_ in recolor_plan) else None

                            if recolor_plan and not has_fusion:
                                preview_pil = _bgr_to_pil(recolored)
                                quick_params = {
                                    "engine": "region-transfer",
                                    "local_only": True,
                                    "used_llm": used_llm,
                                    "llm_route": st.session_state.get("parsed_route", "本地规则"),
                                    "requested_hair_strength": req_hair_str,
                                    "requested_clothes_strength": req_clothes_str,
                                    "hair_strength": eff_hair_str,
                                    "clothes_strength": eff_clothes_str,
                                    "recolor_reports": recolor_reports,
                                }
                                st.session_state["quick_preview_result"] = {
                                    "preview_id": uuid.uuid4().hex,
                                    "group_id": active_group_id,
                                    "mode": "automatic",
                                    "operation_type": "recolor",
                                    "user_instruction": raw_text or st.session_state.get("parsed_from_text", ""),
                                    "prompt": "",
                                    "model_name": llm_model,
                                    "sources": quick_sources,
                                    "params": quick_params,
                                    "image": preview_pil,
                                    "image_bytes": _pil_to_png_bytes(preview_pil),
                                    "quality": None,
                                    "expression_info": {},
                                    "warnings": [],
                                    "base_name": base_entry["file_name"],
                                }
                            else:
                                base_file = base_entry["file_path"]
                                with tempfile.TemporaryDirectory() as recolor_tmp:
                                    if recolored is not None:
                                        base_file = str(Path(recolor_tmp) / f"{Path(base_entry['file_name']).stem}.png")
                                        ok_rc, enc_rc = cv2.imencode(".png", recolored)
                                        if not ok_rc:
                                            raise ValueError("改色底图编码失败")
                                        enc_rc.tofile(base_file)
                                    with st.spinner("正在按指令合成……"):
                                        chat_result = compose_group(
                                            base_path=base_file,
                                            expression_path=expr_entry["file_path"] if expr_entry else None,
                                            lighting_path=light_entry["file_path"] if light_entry else None,
                                            expression_strength=parsed["expression_strength"],
                                            lighting_strength=parsed["lighting_strength"],
                                            color_strength=parsed["color_strength"],
                                            eye_strength=parsed.get("eye_strength"),
                                            mouth_strength=parsed.get("mouth_strength"),
                                            blend_mode=parsed["blend_mode"],
                                            warp_strength=parsed["warp_strength"],
                                            auto_fix=parsed["auto_fix"],
                                            save=False,
                                        )
                                info_chat = chat_result.get("expression_info") or {}
                                quick_params = {
                                    "engine": chat_result["engine"],
                                    "local_only": bool(chat_result.get("local_only", True)),
                                    "used_llm": used_llm,
                                    "llm_route": st.session_state.get("parsed_route", "本地规则"),
                                    "blend_mode": parsed["blend_mode"],
                                    "resolved_blend_mode": info_chat.get("resolved_blend_mode") or parsed["blend_mode"],
                                    "expression_strength": parsed["expression_strength"],
                                    "lighting_strength": parsed["lighting_strength"],
                                    "color_strength": parsed["color_strength"],
                                    "eye_strength": parsed.get("eye_strength"),
                                    "mouth_strength": parsed.get("mouth_strength"),
                                    "warp_strength": parsed["warp_strength"],
                                    "feather": 9,
                                    "auto_fix": parsed["auto_fix"],
                                    "requested_hair_strength": req_hair_str,
                                    "requested_clothes_strength": req_clothes_str,
                                    "hair_strength": eff_hair_str,
                                    "clothes_strength": eff_clothes_str,
                                    "quality": chat_result.get("quality"),
                                    "fix_log": chat_result.get("fix_log") or [],
                                    "warnings": chat_result.get("warnings") or [],
                                    "recolor_reports": recolor_reports,
                                }
                                st.session_state["quick_preview_result"] = {
                                    "preview_id": uuid.uuid4().hex,
                                    "group_id": active_group_id,
                                    "mode": "automatic",
                                    "operation_type": "quick_compose",
                                    "user_instruction": raw_text or st.session_state.get("parsed_from_text", ""),
                                    "prompt": "",
                                    "model_name": llm_model,
                                    "sources": quick_sources,
                                    "params": quick_params,
                                    "image": chat_result["image"],
                                    "image_bytes": _pil_to_png_bytes(chat_result["image"]),
                                    "quality": chat_result.get("quality"),
                                    "expression_info": info_chat,
                                    "warnings": chat_result.get("warnings") or [],
                                    "base_name": base_entry["file_name"],
                                }
                        except Exception as exc:
                            st.error(f"合成失败：{exc}")

        quick_prev = st.session_state.get("quick_preview_result")
        if quick_prev and quick_prev.get("group_id") == active_group_id:
            st.image(quick_prev["image"], use_container_width=True)
            qp = quick_prev["params"]
            quality = quick_prev.get("quality") or {}
            info_chat = quick_prev.get("expression_info") or {}
            if info_chat:
                st.caption(
                    f"实际生效：嘴部强度 "
                    f"{qp.get('mouth_strength') if qp.get('mouth_strength') is not None else '1.0（照搬默认）'}"
                    f" · 算法 {qp.get('resolved_blend_mode') or qp.get('blend_mode')}"
                    f" · 变形 {qp.get('warp_strength')}"
                )
            st.caption(
                f"引擎：{qp['engine']} · 本地处理：{'是' if qp['local_only'] else '否'} · "
                f"质检：{quality.get('overall', '未启用')}/100"
            )
            st.download_button(
                "下载这张预览图",
                data=quick_prev["image_bytes"],
                file_name=f"preview_{Path(quick_prev['base_name']).stem}.png",
                mime="image/png",
                key=f"dl_quick_{quick_prev['preview_id']}",
            )
            _render_formal_save_box(quick_prev, button_key=f"save_quick_{quick_prev['preview_id']}")

        st.divider()

    # ==========================================
    # Tab 2: 4. 精细融合（手动）
    # ==========================================
    with page_tabs[1]:
        section_label("4. 精细融合（手动）", "适合要精确控制眼、嘴、光线和算法时使用")
        st.caption("4.1 选择参考角色（按「文件名 〔#媒体ID〕」精确区分）")
        media_id_list = [int(item["id"]) for item in active_items]
        col1, col2, col3 = st.columns(3)
        base_id = col1.selectbox(
            "底图（决定姿态与背景）",
            media_id_list,
            format_func=_display_name,
            key="manual_base_id",
        )
        expression_id = col2.selectbox(
            "表情参考（眼睛与嘴巴）",
            [None] + media_id_list,
            format_func=lambda mid: "不使用" if mid is None else _display_name(mid),
            key="manual_expr_id",
        )
        lighting_id = col3.selectbox(
            "光线参考（亮度与色温）",
            [None] + media_id_list,
            format_func=lambda mid: "不使用" if mid is None else _display_name(mid),
            key="manual_light_id",
        )

        section_label("4.2 基础参数", "日常只调这两项")
        p2, p3 = st.columns(2)
        lighting_strength = p2.slider(
            "光照强度", 0.0, 1.0, 0.6, 0.05,
            help="调高：更接近光线参考图的亮度与色温；调低：保留底图原光线；0 = 完全不改光线。",
        )
        feather = p3.slider(
            "边缘羽化", 0, 30, 9, 1,
            help="调高：贴片边缘过渡更软；调低：边缘更锐利。9 左右常用。",
        )

        section_label("4.3 高级融合参数", "默认参数已够用，需要时再展开")
        st.caption("快速记法：强度越高越像参考，羽化越高边缘越软，变形越高越贴底图脸型；鼠标悬停问号可看完整说明。")
        with st.expander("展开高级参数", expanded=False):
            a1, a2, a3 = st.columns(3)
            eye_strength = a1.slider(
                "眼部强度", 0.0, 1.0, 0.0, 0.05,
                help="调高：更多搬用参考图的眼睛表情；0 = 完全不动眼睛（建议保持 0）。",
            )
            mouth_strength = a2.slider(
                "嘴部强度", 0.0, 1.0, 1.0, 0.05,
                help="调高：越像参考图的嘴；1.0 = 尽量原样照搬；低于 0.2 牙齿易偏薄。",
            )
            color_strength = a3.slider(
                "颜色对齐强度", 0.0, 1.0, 1.0, 0.05,
                help="调高：把贴过来的嘴色向底图肤色对齐；跨人时建议调高。",
            )

            b1, b2 = st.columns(2)
            blend_mode = b1.selectbox(
                "融合算法",
                ["auto", "alpha", "poisson", "multiband", "fidelity"],
                format_func=lambda x: {
                    "auto": "自动（按照片相似度选）",
                    "alpha": "Alpha 羽化（稳定）",
                    "poisson": "泊松融合（边缘连续）",
                    "multiband": "多频段融合（保留光影）",
                    "fidelity": "照搬保真（像参考，同一张脸）",
                }[x],
                help="自动（推荐）：同脸走照搬保真，跨人走稳妥泊松。",
            )
            if blend_mode == "auto":
                st.caption("提示：自动模式只对嘴部可能启用照搬；若判定走照搬，颜色对齐强度不参与。")
            elif blend_mode == "fidelity":
                st.caption("提示：照搬保真只迁移嘴部；颜色对齐强度在照搬下不参与，嘴部强度决定拷贝比例。")
            warp_strength = b2.slider(
                "嘴型变形强度", 0.0, 1.0, 0.0, 0.05,
                help="调高：先把参考嘴拉向底图嘴型；同脸照搬保持 0。",
            )
            auto_fix = b2.checkbox(
                "生成后自动质检并修正", value=True,
                help="勾选：系统按接缝、色差、位移打分，不达标时自动换算法/调色/降低变形。",
            )
        st.caption(
            f"本次将使用：嘴部强度 {mouth_strength} · 眼部强度 {eye_strength} · "
            f"颜色对齐 {color_strength} · 融合算法 {blend_mode} · 嘴型变形 {warp_strength}"
        )

        if st.button("生成本地融合结果预览", type="primary", key="btn_manual_fusion"):
            try:
                base_item = id_to_item[base_id]
                expr_item = id_to_item[expression_id] if expression_id is not None else None
                light_item = id_to_item[lighting_id] if lighting_id is not None else None
                expr_strength_val = max(eye_strength, mouth_strength)

                with st.spinner("正在本地融合……"):
                    result = compose_group(
                        base_path=base_item["file_path"],
                        expression_path=expr_item["file_path"] if expr_item else None,
                        lighting_path=light_item["file_path"] if light_item else None,
                        expression_strength=expr_strength_val,
                        lighting_strength=lighting_strength,
                        feather=feather,
                        color_strength=color_strength,
                        eye_strength=eye_strength,
                        mouth_strength=mouth_strength,
                        blend_mode=blend_mode,
                        warp_strength=warp_strength,
                        auto_fix=auto_fix,
                        save=False,
                    )

                info = result.get("expression_info") or {}
                fusion_sources = [{"media_id": base_item["id"], "feature_type": "base", "is_selected": True}]
                if expr_item:
                    fusion_sources.append({"media_id": expr_item["id"], "feature_type": "expression", "is_selected": True})
                if light_item:
                    fusion_sources.append({"media_id": light_item["id"], "feature_type": "lighting", "is_selected": True})

                fusion_params = {
                    "engine": result["engine"],
                    "local_only": bool(result.get("local_only", True)),
                    "used_llm": False,
                    "blend_mode": blend_mode,
                    "resolved_blend_mode": info.get("resolved_blend_mode") or blend_mode,
                    "fidelity_active": info.get("fidelity_active"),
                    "alignment_score": info.get("alignment_score"),
                    "identity_score": info.get("identity_score"),
                    "normalized_ref": info.get("normalized_ref"),
                    "mouth_warped": info.get("mouth_warped"),
                    "expression_strength": expr_strength_val,
                    "lighting_strength": lighting_strength,
                    "feather": feather,
                    "color_strength": color_strength,
                    "eye_strength": eye_strength,
                    "mouth_strength": mouth_strength,
                    "warp_strength": warp_strength,
                    "auto_fix": auto_fix,
                    "quality": result.get("quality"),
                    "fix_log": result.get("fix_log") or [],
                    "warnings": result.get("warnings") or [],
                }
                st.session_state["manual_fusion_preview"] = {
                    "preview_id": uuid.uuid4().hex,
                    "group_id": active_group_id,
                    "mode": "manual",
                    "operation_type": "fusion",
                    "user_instruction": "",
                    "prompt": "",
                    "model_name": "",
                    "sources": fusion_sources,
                    "params": fusion_params,
                    "image": result["image"],
                    "image_bytes": _pil_to_png_bytes(result["image"]),
                    "expression_info": info,
                    "quality": result.get("quality"),
                    "fix_log": result.get("fix_log") or [],
                    "warnings": result.get("warnings") or [],
                    "base_label": _display_name(base_id),
                    "expr_label": _display_name(expression_id) if expression_id is not None else "不使用",
                    "light_label": _display_name(lighting_id) if lighting_id is not None else "不使用",
                    "base_name": base_item["file_name"],
                }
            except (OSError, ValueError) as exc:
                st.error(f"融合失败：{exc}")

        fusion_prev = st.session_state.get("manual_fusion_preview")
        if fusion_prev and fusion_prev.get("group_id") == active_group_id:
            section_label("4.4 融合结果")
            result_col, source_col = st.columns([2, 1])
            with result_col:
                st.image(fusion_prev["image"], use_container_width=True)
            with source_col:
                fp = fusion_prev["params"]
                info = fusion_prev.get("expression_info") or {}
                st.markdown("**来源与参数说明**")
                st.write(f"融合引擎：{fp['engine']}")
                st.write("本地处理：", "是" if fp["local_only"] else "否")
                requested = fp.get("blend_mode", "alpha")
                resolved = fp.get("resolved_blend_mode")
                if requested == "auto" and resolved:
                    rlabel = {"fidelity": "照搬保真", "poisson": "普通泊松"}.get(resolved, resolved)
                    st.write(f"融合算法：自动 → {rlabel}")
                else:
                    st.write(f"融合算法：{requested}")
                if "alignment_score" in info:
                    active = info.get("fidelity_active", False)
                    identity = info.get("identity_score")
                    detail_txt = (
                        f"同脸置信度 {identity}"
                        if identity is not None
                        else f"几何对齐度 {info['alignment_score']}"
                    )
                    st.write(
                        f"{'自动判断' if requested == 'auto' else '照搬保真'}："
                        f"{'走照搬保真' if active else '走稳妥泊松'}（{detail_txt}）"
                    )
                    for message in info.get("warnings") or []:
                        st.warning(message)
                st.write(f"底图：{fusion_prev['base_label']}")
                st.write(f"表情参考：{fusion_prev['expr_label']}")
                st.write(f"光线参考：{fusion_prev['light_label']}")
                st.write(f"嘴部强度：{fp['mouth_strength']} · 眼部强度：{fp['eye_strength']}")

                quality = fusion_prev.get("quality")
                if quality:
                    st.markdown("**自动质检**")
                    score = quality["overall"]
                    if quality["passed"]:
                        st.success(f"质量评分：{score}/100 · 通过")
                    else:
                        st.warning(f"质量评分：{score}/100 · 未通过")
                    st.caption(f"接缝 {quality['seam']} · 色差 {quality['color']} · 位移 {quality['landmark']}")
                    for issue in quality["issues"]:
                        st.caption(f"· {issue}")
                    for line in fusion_prev.get("fix_log", []):
                        st.caption(f"· {line}")
                for warning in fusion_prev.get("warnings", []):
                    st.warning(warning)

                st.download_button(
                    "下载结果图（预览）",
                    data=fusion_prev["image_bytes"],
                    file_name=f"fusion_{Path(fusion_prev['base_name']).stem}.png",
                    mime="image/png",
                    key=f"dl_fusion_{fusion_prev['preview_id']}",
                )
            _render_formal_save_box(fusion_prev, button_key=f"save_fusion_{fusion_prev['preview_id']}")

        st.divider()

    # ==========================================
    # Tab 3: 5. 局部编辑（5.1 像素编辑 / 5.2 生成式重绘）
    # ==========================================
    with page_tabs[2]:
        section_label("5. 局部编辑", "染色 / 背景 / 色调 / 发型衣款")
        st.caption(
            "这里分两层：5.1 像素编辑只改颜色，原图发丝和布料褶皱全部保留；"
            "5.2 生成式重绘会重新画这块像素，能改形状和款式，但不会和参考照片一模一样。"
        )
        if not segment_model_available():
            st.warning("缺少分割模型 models/selfie_multiclass_256x256.tflite，本节不可用。", icon="⚠️")
        else:
            media_id_list = [int(item["id"]) for item in active_items]
            st.caption("5.1 像素编辑 · 只改颜色与背景，不改造型")
            t1, t2, t3 = st.columns(3)
            edit_target_id = t1.selectbox("要改哪张照片", media_id_list, format_func=_display_name, key="edit_target_id")
            hair_ref_id = t2.selectbox(
                "头发颜色取自", [None] + media_id_list,
                format_func=lambda mid: "不染" if mid is None else _display_name(mid),
                key="hair_ref_id",
            )
            clothes_ref_id = t3.selectbox(
                "衣服颜色取自", [None] + media_id_list,
                format_func=lambda mid: "不染" if mid is None else _display_name(mid),
                key="clothes_ref_id",
            )

            s1, s2 = st.columns(2)
            hair_strength = s1.slider("头发改色强度", 0.0, 1.0, 0.75, 0.05)
            clothes_strength = s2.slider("衣服改色强度", 0.0, 1.0, 0.75, 0.05)

            b1, b2 = st.columns(2)
            bg_choice = b1.selectbox("背景处理", ["不改", "虚化", "换成纯色", "换成参考照片的背景"], key="bg_choice")
            bg_ref_id = None
            bg_color = (235, 235, 235)
            blur_strength = 41
            if bg_choice == "换成参考照片的背景":
                bg_ref_id = b2.selectbox("背景取自", media_id_list, format_func=_display_name, key="bg_ref_id")
            elif bg_choice == "换成纯色":
                picked = b2.color_picker("背景颜色", "#EBEBEB", key="bg_color")
                bg_color = tuple(int(picked.lstrip("#")[i:i + 2], 16) for i in (4, 2, 0))
            elif bg_choice == "虚化":
                blur_strength = b2.slider("虚化程度", 11, 91, 45, 2)

            g1, g2 = st.columns(2)
            tone_choice = g1.selectbox("整体色调", ["不改"] + list(TONE_PRESETS.values()), key="tone_choice")
            tone_strength = g2.slider("色调强度", 0.0, 1.0, 0.6, 0.05)

            if st.button("应用改色 / 换背景（生成预览）", type="primary", key="apply_region_edit"):
                tone_key = next((k for k, label in TONE_PRESETS.items() if label == tone_choice), "")
                bg_mode = {"不改": "none", "虚化": "blur", "换成纯色": "color", "换成参考照片的背景": "reference"}[bg_choice]
                try:
                    target_item = id_to_item[edit_target_id]
                    with st.spinner("本地分割与改色中……"):
                        edited, edit_info = apply_region_edits(
                            load_image(target_item["file_path"]),
                            hair_reference=load_image(id_to_item[hair_ref_id]["file_path"]) if hair_ref_id is not None else None,
                            clothes_reference=load_image(id_to_item[clothes_ref_id]["file_path"]) if clothes_ref_id is not None else None,
                            hair_strength=hair_strength,
                            clothes_strength=clothes_strength,
                            background_mode=bg_mode,
                            background_color=bg_color,
                            background_reference=load_image(id_to_item[bg_ref_id]["file_path"]) if bg_ref_id is not None else None,
                            blur_strength=blur_strength,
                            tone=tone_key,
                            tone_strength=tone_strength,
                        )
                    region_sources = [{"media_id": target_item["id"], "feature_type": "base", "is_selected": True}]
                    if hair_ref_id is not None:
                        region_sources.append({"media_id": hair_ref_id, "feature_type": "hair_color", "is_selected": True})
                    if clothes_ref_id is not None:
                        region_sources.append({"media_id": clothes_ref_id, "feature_type": "clothes_color", "is_selected": True})
                    if bg_ref_id is not None:
                        region_sources.append({"media_id": bg_ref_id, "feature_type": "background", "is_selected": True})

                    preview_pil = _bgr_to_pil(edited)
                    st.session_state["region_edit_preview"] = {
                        "preview_id": uuid.uuid4().hex,
                        "group_id": active_group_id,
                        "mode": "manual",
                        "operation_type": "region_edit",
                        "user_instruction": "",
                        "prompt": "",
                        "model_name": "",
                        "sources": region_sources,
                        "params": {
                            "engine": "region-transfer",
                            "local_only": True,
                            "used_llm": False,
                            "hair_strength": hair_strength,
                            "clothes_strength": clothes_strength,
                            "background_mode": bg_mode,
                            "background_color": list(bg_color),
                            "blur_strength": blur_strength,
                            "tone": tone_key,
                            "tone_strength": tone_strength,
                            "edit_info": edit_info,
                        },
                        "image": preview_pil,
                        "image_bytes": _pil_to_png_bytes(preview_pil),
                        "edit_info": edit_info,
                        "target_name": target_item["file_name"],
                    }
                except (OSError, ValueError) as exc:
                    st.error(f"改色失败：{exc}")

            stored_reg = st.session_state.get("region_edit_preview")
            if stored_reg and stored_reg.get("group_id") == active_group_id:
                st.image(stored_reg["image"], use_container_width=True)
                edit_info = stored_reg["edit_info"]
                if edit_info.get("error"):
                    st.error(edit_info["error"])
                ratio = edit_info.get("class_ratio") or {}
                if ratio:
                    st.caption(
                        f"分割结果：头发 {ratio.get('头发', 0) * 100:.1f}% · "
                        f"衣服 {ratio.get('衣服', 0) * 100:.1f}% · "
                        f"背景 {ratio.get('背景', 0) * 100:.1f}%"
                    )
                for step in edit_info.get("steps", []):
                    for name, detail in step.items():
                        label = {"hair": "头发", "clothes": "衣服", "background": "背景", "tone": "色调"}[name]
                        if detail.get("error"):
                            st.warning(f"{label}：{detail['error']}")
                            continue
                        if detail.get("note"):
                            st.caption(f"{label}：{detail['note']}")
                if edit_info.get("note"):
                    st.info(edit_info["note"])
                st.download_button(
                    "下载这张预览图",
                    data=stored_reg["image_bytes"],
                    file_name=f"edit_{Path(stored_reg['target_name']).stem}.png",
                    mime="image/png",
                    key=f"dl_reg_{stored_reg['preview_id']}",
                )
                _render_formal_save_box(stored_reg, button_key=f"save_reg_{stored_reg['preview_id']}")

            with st.expander("5.2 生成式重绘：换发型 / 换衣服款式", expanded=False):
                st.caption(
                    "把「头发」或「衣服」区域挖掉，交给本地 SD1.5 + Inpaint 控制网重新画，"
                    "再按原轮廓贴回原图。注意这是**生成**不是融合。"
                )
                gen_ok, gen_msg = generative_available()
                if not gen_ok:
                    st.warning(f"生成式链路未就绪：{gen_msg}")
                else:
                    q1, q2, q3 = st.columns(3)
                    gen_target_id = q1.selectbox("重绘哪张照片", media_id_list, format_func=_display_name, key="gen_target_id")
                    gen_region_cn = q2.selectbox("改哪里", ["头发", "衣服"], key="gen_region")
                    gen_ref_id = q3.selectbox(
                        "样式参考（可选）", [None] + media_id_list,
                        format_func=lambda mid: "不参考" if mid is None else _display_name(mid),
                        key="gen_ref_id",
                    )

                    st.caption(
                        "「AI 看图」开启时仅会把压缩到 1024px 的参考图片 JPEG 发往 DeepSeek 识别发型特征；"
                        "如不同意联网，请先取消勾选，系统将纯本地词表生成。"
                    )
                    gen_use_vision = st.checkbox(
                        "允许发送压缩参考图到 DeepSeek 识别发型（需明确开启联网）",
                        value=False,
                        key="gen_use_vision",
                    )
                    if gen_use_vision and not is_configured():
                        st.warning(f"DeepSeek 未配置（{key_problem()}），AI 看图不可用，将退回本地词表。")

                    examples = ["长卷发", "丸子头", "齐刘海", "牛仔外套", "白衬衫", "高领毛衣"]
                    ex_cols = st.columns(len(examples))
                    for i, word in enumerate(examples):
                        ex_cols[i].button(
                            word,
                            key=f"gen_ex{i}",
                            on_click=lambda w=word: st.session_state.update({"gen_desc": w}),
                        )

                    gen_desc = st.text_input(
                        "想变成什么样（AI 看图时可留空）",
                        key="gen_desc",
                        placeholder="例如：长卷发 / 丸子头 / 牛仔外套",
                    )

                    with st.expander("高级参数", expanded=False):
                        a1, a2, a3 = st.columns(3)
                        gen_steps = a1.slider("采样步数", 15, 40, 28, 1)
                        gen_guidance = a2.slider("文字引导强度", 3.0, 10.0, 6.5, 0.5)
                        gen_ip = a3.slider("参考图影响", 0.0, 1.0, 0.6, 0.05)
                        a4, a5, a6 = st.columns(3)
                        gen_grow = a4.slider("外扩比例", 0.0, 0.45, 0.12, 0.01)
                        gen_control = a5.slider("重绘力度", 0.35, 1.0, 0.9, 0.05)
                        gen_seed = a6.number_input("随机种子", 0, 999999, 1234, 1)

                    btn_label = (
                        "AI 看图生成 4 张候选"
                        if (gen_use_vision and gen_ref_id is not None and gen_region_cn == "头发")
                        else "开始重绘预览"
                    )

                    if st.button(btn_label, type="primary", key="gen_run"):
                        if not gen_desc.strip() and not (gen_use_vision and gen_ref_id is not None):
                            st.warning("先写一句想要的效果，或者选一张参考照片用 AI 看图。")
                        else:
                            try:
                                target_item = id_to_item[gen_target_id]
                                target_img = load_image(target_item["file_path"])
                                masks = segment_masks(target_img)
                                if masks is None:
                                    raise RuntimeError("分割模型不可用")
                                region_key = "hair" if gen_region_cn == "头发" else "clothes"
                                if float(masks[region_key].max()) < 0.2:
                                    raise RuntimeError(f"这张照片没检测到{gen_region_cn}区域，换一张试试")
                                mask = gen_expand_mask(
                                    masks[region_key],
                                    region_key,
                                    gen_grow,
                                    protect=masks.get("face_skin") if region_key == "hair" else None,
                                )
                                ref_item = id_to_item[gen_ref_id] if gen_ref_id is not None else None
                                ref_img = load_image(ref_item["file_path"]) if ref_item else None
                                use_batch = gen_use_vision and ref_img is not None and region_key == "hair"
                                vision_meta = None
                                vision_prompt = None
                                if use_batch:
                                    with st.spinner("AI 正在看参考照片的发型……"):
                                        try:
                                            vision_prompt, vision_meta = gen_describe_vision(
                                                target_img, ref_img, gen_desc
                                            )
                                        except Exception as exc:
                                            st.warning(f"AI 看图失败，已退回本地词表：{exc}")
                                            vision_prompt, vision_meta = None, None
                                    if gen_desc.strip() and vision_prompt:
                                        vision_prompt = f"{vision_prompt}, {gen_desc.strip()[:80]}"

                                with st.spinner("本地生成中……"):
                                    if use_batch:
                                        images, extra = gen_redraw_variants(
                                            target_img, mask, region_key, gen_desc,
                                            ref_bgr=ref_img, vision_prompt=vision_prompt,
                                            steps=gen_steps, guidance=gen_guidance,
                                            ip_scale=gen_ip, strength=gen_control,
                                            seed=int(gen_seed), variants=4,
                                        )
                                        ranking = None
                                        if images:
                                            with st.spinner("AI 正在给候选结果打分……"):
                                                try:
                                                    ranking = rank_candidates(ref_img, target_img, images)
                                                except Exception as exc:
                                                    st.warning(f"AI 打分失败，结果按顺序展示：{exc}")
                                    else:
                                        out_img, extra = generative_redraw(
                                            target_img, mask, region_key, gen_desc,
                                            ref_bgr=ref_img, steps=gen_steps,
                                            guidance=gen_guidance, ip_scale=gen_ip,
                                            strength=gen_control, seed=int(gen_seed),
                                        )
                                        images = [out_img]
                                        ranking = None

                                info = extra.get("info", {})
                                seeds_used = info.get("seeds") or [int(gen_seed)]
                                gen_sources = [{"media_id": target_item["id"], "feature_type": "base", "is_selected": True}]
                                if ref_item:
                                    gen_sources.append({"media_id": ref_item["id"], "feature_type": "style_ref", "is_selected": True})

                                cand_entries = []
                                for idx_c, bgr_c in enumerate(images):
                                    pil_c = _bgr_to_pil(bgr_c)
                                    cand_entries.append(
                                        {
                                            "candidate_index": idx_c + 1,
                                            "seed": int(seeds_used[idx_c]) if idx_c < len(seeds_used) else int(gen_seed),
                                            "image": pil_c,
                                            "image_bytes": _pil_to_png_bytes(pil_c),
                                        }
                                    )

                                st.session_state["gen_preview_result"] = {
                                    "batch_id": uuid.uuid4().hex,
                                    "group_id": active_group_id,
                                    "candidates": cand_entries,
                                    "ranking": ranking,
                                    "vision_meta": vision_meta,
                                    "info": info,
                                    "sources": gen_sources,
                                    "base_path": target_item["file_path"],
                                    "base_name": target_item["file_name"],
                                    "region_key": region_key,
                                    "user_instruction": gen_desc,
                                    "steps": gen_steps,
                                    "guidance": gen_guidance,
                                    "ip_scale": gen_ip,
                                    "grow": gen_grow,
                                    "strength": gen_control,
                                    "used_vision_llm": bool(vision_meta is not None),
                                }
                            except Exception as exc:
                                st.error(f"重绘失败：{exc}")

                    stored_gen = st.session_state.get("gen_preview_result")
                    if stored_gen and stored_gen.get("group_id") == active_group_id:
                        candidates = stored_gen["candidates"]
                        ranking = stored_gen.get("ranking")
                        vision_meta = stored_gen.get("vision_meta")
                        info = stored_gen.get("info") or {}
                        if not candidates:
                            st.warning("没有生成结果，请重试。")
                        else:
                            st.image(stored_gen["base_path"], caption="原图（底图）", use_container_width=True)
                            if vision_meta:
                                st.caption(
                                    f"AI 读到的参考发型：{vision_meta.get('length')} · {vision_meta.get('color')} · "
                                    f"{vision_meta.get('texture')} · {vision_meta.get('part')} · {vision_meta.get('bangs')}"
                                )
                            score_map = {r["index"]: r for r in ranking} if ranking else {}
                            if len(candidates) == 1:
                                c0 = candidates[0]
                                st.image(c0["image"], caption=f"候选 1（seed={c0['seed']}）", use_container_width=True)
                            else:
                                cols = st.columns(2)
                                for i, cand in enumerate(candidates):
                                    rinfo = score_map.get(i)
                                    cap = (
                                        f"候选 {cand['candidate_index']} · {rinfo['score']} 分（seed={cand['seed']}）"
                                        if rinfo
                                        else f"候选 {cand['candidate_index']}（seed={cand['seed']}）"
                                    )
                                    cols[i % 2].image(cand["image"], caption=cap, use_container_width=True)
                            st.caption(
                                f"引擎：{info.get('engine', GEN_ENGINE_NAME)} · 耗时 {info.get('elapsed')}s · "
                                f"prompt：{info.get('prompt', '')[:160]}"
                            )
                            default_idx = ranking[0]["index"] if ranking else 0
                            chosen_cand_idx = st.selectbox(
                                "选择要定稿保存的候选图（仅将所选候选作为 1 个正式版本保存，未选候选仅作临时预览）",
                                list(range(len(candidates))),
                                index=default_idx if default_idx < len(candidates) else 0,
                                format_func=lambda idx: f"候选 {candidates[idx]['candidate_index']}（seed={candidates[idx]['seed']}）",
                                key=f"pick_cand_{stored_gen['batch_id']}",
                            )
                            picked_cand = candidates[chosen_cand_idx]
                            st.download_button(
                                "下载所选候选（预览）",
                                data=picked_cand["image_bytes"],
                                file_name=f"gen_{Path(stored_gen['base_name']).stem}_c{picked_cand['candidate_index']}.png",
                                mime="image/png",
                                key=f"dl_gen_{stored_gen['batch_id']}_{picked_cand['candidate_index']}",
                            )
                            gen_preview_record = {
                                "preview_id": f"{stored_gen['batch_id']}_c{picked_cand['candidate_index']}",
                                "group_id": active_group_id,
                                "mode": "manual",
                                "operation_type": "generative_variant" if len(candidates) > 1 else "generative_redraw",
                                "user_instruction": stored_gen["user_instruction"],
                                "prompt": info.get("prompt") or "",
                                "model_name": info.get("engine") or GEN_ENGINE_NAME,
                                "sources": stored_gen["sources"],
                                "params": {
                                    "engine": info.get("engine") or GEN_ENGINE_NAME,
                                    "local_only": not stored_gen["used_vision_llm"],
                                    "used_llm": stored_gen["used_vision_llm"],
                                    "region": stored_gen["region_key"],
                                    "steps": stored_gen["steps"],
                                    "guidance": stored_gen["guidance"],
                                    "ip_scale": stored_gen["ip_scale"],
                                    "grow": stored_gen["grow"],
                                    "strength": stored_gen["strength"],
                                    "seed": picked_cand["seed"],
                                    "candidate_index": picked_cand["candidate_index"],
                                    "variants": len(candidates),
                                    "vision_meta": vision_meta,
                                },
                                "image_bytes": picked_cand["image_bytes"],
                            }
                            _render_formal_save_box(
                                gen_preview_record,
                                button_key=f"save_gen_{gen_preview_record['preview_id']}",
                                save_label="将所选候选正式保存为结果版本",
                            )
elif input_source == "上传本次照片组" and not st.session_state.get("group_uploader"):
    st.info("请上传至少 2 张同一组照片后开始融合，或切换到「从媒体库照片组选择」。")

st.divider()
st.caption(
    f"{APP_NAME} | 第 5–6 周联合版本 · 本地 AI 合成（{ENGINE_NAME}） · "
    "支持媒体库照片组、独立批次上传与正式结果入库"
)
