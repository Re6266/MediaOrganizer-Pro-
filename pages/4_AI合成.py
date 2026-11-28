"""第5周：本地 AI 合成 —— 组内照片融合。

用户在提交的一组照片中指定底图、表情参考、光线参考，
系统只在这组照片内部做局部融合，不检索历史照片、不上传原图。
"""

from pathlib import Path
import tempfile

import cv2
import streamlit as st

from config import APP_NAME, GENERATED_DIR
from modules.ai_analyzer import analyze_group, suggest_roles
from modules.command_parser import need_llm, parse_command
from modules.face_mesh import is_available as ai_model_available
from modules.group_composition import ENGINE_NAME, compose_group
from modules.llm_client import (
    LLMError, describe_hairstyle, is_configured, key_problem,
    parse_with_llm, rank_candidates,
)
from modules.local_blend import load_image
from modules.generative_edit import (
    describe_vision as gen_describe_vision,
    expand_mask as gen_expand_mask,
    is_available as generative_available,
    redraw as generative_redraw,
    redraw_variants as gen_redraw_variants,
)
from modules.region_transfer import (
    TONE_PRESETS,
    apply_all as apply_region_edits,
    is_available as segment_model_available,
    recolor_from_sources,
    segment_masks,
)
from modules.ui_theme import apply_theme, page_header, section_label

apply_theme("本地 AI 合成", "✨")

page_header(
    "STEP 04 · 组内照片融合",
    "本地 AI 合成",
    "三层能力：一句话快速合成、手动精细融合、局部编辑。所有处理都在本机完成，不上传原图，不检索历史照片。",
)

if ai_model_available():
    st.success(
        "本地视觉模型已启用：使用 MediaPipe 人脸关键点精确定位眼睛与嘴部，"
        "模型权重保存在本机，图片不上传。",
        icon="✅",
    )
else:
    st.warning(
        "本地视觉模型不可用，已自动降级为肤色启发式定位。"
        "如需启用关键点精确定位，请安装 mediapipe 并放置 models/face_landmarker.task。",
        icon="⚠️",
    )

st.info(
    "页面导航：1 提交照片组 → 2 照片分析 → 3 快速合成（一句话） → 4 精细融合（手动） → "
    "5 局部编辑（染色 / 背景 / 发型衣款）。其中染色只改颜色；换发型、换衣服款式属于"
    "生成式重绘，不能精确照搬参考图。",
    icon="ℹ️",
)

TEMP_DIR = Path("data") / "uploads"
TEMP_DIR.mkdir(parents=True, exist_ok=True)


def save_upload(uploaded, index: int) -> Path:
    """保存上传文件到临时目录，返回本地路径。"""
    suffix = Path(uploaded.name).suffix or ".jpg"
    path = TEMP_DIR / f"group_{index}{suffix}"
    with open(path, "wb") as file:
        file.write(uploaded.getbuffer())
    return path


section_label("1. 提交照片组", "至少 2 张，最多 8 张")
uploads = st.file_uploader(
    "上传同一组照片",
    type=["jpg", "jpeg", "png", "webp", "bmp"],
    accept_multiple_files=True,
    key="group_uploader",
)

paths = []
if uploads:
    uploads = uploads[:8]
    for index, uploaded in enumerate(uploads):
        paths.append(save_upload(uploaded, index))

    st.write(f"已接收 {len(paths)} 张照片")
    columns = st.columns(min(4, len(paths)))
    for index, path in enumerate(paths):
        with columns[index % len(columns)]:
            st.image(str(path), use_container_width=True)
            st.caption(path.name)

    with st.spinner("正在本地分析照片亮度、色温与人脸区域……"):
        analyses = analyze_group(paths)
        suggestion = suggest_roles(analyses)

    section_label("2. 照片分析结果", "本地统计 · 可复现")
    st.dataframe(
        [
            {
                "文件": item.get("file_name"),
                "亮度": item.get("brightness"),
                "对比度": item.get("contrast"),
                "色温": item.get("temperature"),
                "清晰度": item.get("sharpness"),
                "人脸区域": item.get("face_source"),
            }
            for item in analyses
        ],
        use_container_width=True,
        hide_index=True,
    )

    label_to_path = {Path(item["file_name"]).name: item["path"] for item in analyses}
    photo_labels = list(label_to_path)
    photos_for_llm = [
        {
            "name": Path(item["file_name"]).name,
            "brightness": item.get("brightness"),
            "temperature": item.get("temperature"),
            "sharpness": item.get("sharpness"),
        }
        for item in analyses
    ]

    page_tabs = st.tabs(["3. 快速合成", "4. 精细融合", "5. 局部编辑"])
    with page_tabs[0]:
        section_label("3. 快速合成（一句话）", "本地规则 A + DeepSeek B 混合解析")
        st.caption(
            "适合直接说需求：能改表情、光线，以及头发/衣服的颜色来源。明确的指令由本地规则"
            "直接解析、不联网；口语化或模糊的说法才交给 DeepSeek 理解。原图不上传，只发送"
            "文件名与本地统计摘要。要换发型或衣服款式，请到「5. 局部编辑 → 5.2 生成式重绘」。"
        )

        examples = [
            f"用照片1做底图，取照片2的笑容，光线用照片3的暖光",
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
            """解析一句话并存入 session，供普通解析和「重新解析」共用。"""
            rule_command = parse_command(command_text, photo_labels)
            chosen = rule_command
            route = "本地规则"
            # 大模型没被采用的原因要跨交互保留：它只在点「解析指令」那一帧输出的话，
            # 用户接着点「生成」它就没了，只剩一句"规则层拿不准"，看不出为什么。
            st.session_state["parsed_llm_error"] = ""
            if need_llm(rule_command, mode):
                if is_configured():
                    with st.spinner("DeepSeek 正在理解你的要求……"):
                        try:
                            chosen = parse_with_llm(
                                command_text, photo_labels, photos_for_llm
                            )
                            route = "DeepSeek 语义理解"
                        except LLMError as exc:
                            st.session_state["parsed_llm_error"] = str(exc)
                            chosen = rule_command
                else:
                    reason = key_problem()
                    st.info(
                        f"未配置 key（{reason}），本次使用本地规则解析。"
                        if reason
                        else "未配置 key，本次使用本地规则解析。"
                    )
            # 降级兜底：没认出底图时按分析结果推荐一张，保证模糊指令也能出图
            if not chosen.base and suggestion.get("base"):
                suggested_name = Path(suggestion["base"]).name
                if suggested_name in label_to_path:
                    chosen.base = suggested_name
                    chosen.reason += "；底图未指定，已按清晰度自动推荐"

            st.session_state["parsed_command"] = chosen.to_dict()
            st.session_state["parsed_route"] = route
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
                    f"智能解析的结果没有被采用：{llm_error}。下面是本地规则的理解，"
                    "如果不符合你的意思，请换个说法。",
                    icon="⚠️",
                )
            if st.session_state.get("parsed_suspicious") and parsed_route == "本地规则":
                st.warning(
                    "规则层拿不准这句话："
                    f"{st.session_state.get('parsed_suspicion_reason', '')}。"
                    "建议用智能理解重新解析。",
                    icon="⚠️",
                )
            st.write(
                f"- 底图：{parsed['base'] or '未指定'}　"
                f"表情参考：{parsed['expression'] or '不使用'}　"
                f"光线参考：{parsed['lighting'] or '不使用'}"
            )
            # 一句话里的区域改色（"头发用照片2的颜色"）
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

            # 觉得规则解得不对？一键改用 DeepSeek 重新理解原话
            if parsed_route == "本地规则" and is_configured():
                if st.button("用智能理解重新解析", key="reparse_with_llm"):
                    raw_text = st.session_state.get("compose_command_text", "").strip()
                    if raw_text:
                        run_parse(raw_text, "llm")
                        st.rerun()
                    else:
                        st.warning("输入框为空，无法重新解析。")

            if st.button("按这个方案生成", key="generate_from_command", type="primary"):
                # 改了指令却直接点生成，旧代码会拿上一次解析的参数出图 ——
                # 用户看到的就是"无论怎么改，图都一样"。这里先比对文字，改了就重解析。
                raw_text = st.session_state.get("compose_command_text", "").strip()
                if raw_text and raw_text != st.session_state.get("parsed_from_text"):
                    run_parse(raw_text, parse_mode)
                    parsed = st.session_state.get("parsed_command") or parsed
                    st.caption("检测到指令文字已修改，已按新指令重新解析后再生成。")
                if not parsed["base"]:
                    st.error("指令里没有指定底图，无法生成。")
                else:
                    # 一句话里的区域改色：先给底图染好色，再（可选）做表情/光线融合。
                    # 只改色不融合时不必过一遍合成引擎，直接出图。
                    recolor_plan = [
                        (region, parsed.get(source_key), parsed.get(strength_key), label_cn)
                        for region, source_key, strength_key, label_cn in (
                            ("hair", "hair_source", "hair_strength", "头发"),
                            ("clothes", "clothes_source", "clothes_strength", "衣服"),
                        )
                        if parsed.get(source_key)
                    ]
                    has_fusion = bool(parsed.get("expression") or parsed.get("lighting"))
                    # 解析完什么都没要改（常见于"换个发型"被兜底解析后落空）。
                    # 以前会原样返回底图，用户以为指令没生效；如实说清楚并跳过生成。
                    no_op = not recolor_plan and not has_fusion
                    if no_op:
                        st.warning(
                            "这条指令解析后没有任何可执行的改动：没有指定表情、光线或改色来源。"
                            "如果是想换发型、换衣服款式，请到「5. 局部编辑 → 5.2 生成式重绘」。"
                        )
                    recolored = None
                    try:
                        if recolor_plan:
                            with st.spinner("正在按指令改色……"):
                                recolored, recolor_reports = recolor_from_sources(
                                    load_image(label_to_path[parsed["base"]]),
                                    [
                                        (
                                            region,
                                            load_image(label_to_path[source]),
                                            0.75 if strength is None else strength,
                                        )
                                        for region, source, strength, _ in recolor_plan
                                    ],
                                )
                            for (_, _, _, label_cn), report in zip(recolor_plan, recolor_reports):
                                if report.get("error"):
                                    st.warning(f"{label_cn}改色没有生效：{report['error']}")
                                elif report.get("note"):
                                    st.caption(f"{label_cn}：{report['note']}")

                        if no_op:
                            chat_result = None
                        elif recolor_plan and not has_fusion:
                            # 纯改色：复用下面同一套结果展示，不走合成引擎
                            recolor_path = GENERATED_DIR / f"recolor_{Path(parsed['base']).stem}.png"
                            success_re, encoded_re = cv2.imencode(".png", recolored)
                            if not success_re:
                                raise ValueError("改色结果编码失败")
                            recolor_path.parent.mkdir(parents=True, exist_ok=True)
                            encoded_re.tofile(str(recolor_path))
                            chat_result = {
                                "image": cv2.cvtColor(recolored, cv2.COLOR_BGR2RGB),
                                "engine": "region-transfer",
                                "local_only": True,
                                "output_path": str(recolor_path.resolve()),
                                "quality": None,
                                "expression_info": {},
                                "warnings": [],
                            }
                        else:
                            base_file = label_to_path[parsed["base"]]
                            # 改过色的底图落到临时目录，文件名沿用原底图，
                            # 这样合成结果的文件名和以前一致；退出 with 自动清理。
                            with tempfile.TemporaryDirectory() as recolor_tmp:
                                if recolored is not None:
                                    base_file = str(
                                        Path(recolor_tmp) / Path(parsed["base"]).with_suffix(".png").name
                                    )
                                    success_rc, encoded_rc = cv2.imencode(".png", recolored)
                                    if not success_rc:
                                        raise ValueError("改色底图编码失败")
                                    encoded_rc.tofile(base_file)
                                with st.spinner("正在按指令合成……"):
                                    chat_result = compose_group(
                                        base_path=base_file,
                                        expression_path=label_to_path.get(parsed["expression"]),
                                        lighting_path=label_to_path.get(parsed["lighting"]),
                                        expression_strength=parsed["expression_strength"],
                                        lighting_strength=parsed["lighting_strength"],
                                        color_strength=parsed["color_strength"],
                                        eye_strength=parsed.get("eye_strength"),
                                        mouth_strength=parsed.get("mouth_strength"),
                                        blend_mode=parsed["blend_mode"],
                                        warp_strength=parsed["warp_strength"],
                                        auto_fix=parsed["auto_fix"],
                                    )
                        if chat_result is not None:
                            st.image(chat_result["image"], use_container_width=True)
                            quality = chat_result.get("quality") or {}
                            info_chat = chat_result.get("expression_info", {})
                            if info_chat:
                                st.caption(
                                    f"实际生效：嘴部强度 "
                                    f"{parsed.get('mouth_strength') if parsed.get('mouth_strength') is not None else '1.0（照搬默认）'}"
                                    f" · 算法 {info_chat.get('resolved_blend_mode') or parsed['blend_mode']}"
                                    f" · 变形 {parsed['warp_strength']}"
                                )
                            st.caption(
                                f"引擎：{chat_result['engine']} · "
                                f"本地处理：{'是' if chat_result['local_only'] else '否'} · "
                                f"质检：{quality.get('overall', '未启用')}/100"
                            )
                            if chat_result.get("output_path"):
                                with open(chat_result["output_path"], "rb") as file:
                                    st.download_button(
                                        "下载这张结果图",
                                        file,
                                        file_name=Path(chat_result["output_path"]).name,
                                        mime="image/png",
                                    )
                    except (OSError, ValueError) as exc:
                        st.error(f"合成失败：{exc}")

        st.divider()
    with page_tabs[1]:
        section_label("4. 精细融合（手动）", "适合要精确控制眼、嘴、光线和算法时使用")
        st.caption("4.1 选择参考角色 · 默认按分析结果推荐")
        col1, col2, col3 = st.columns(3)
        base_name = col1.selectbox("底图（决定姿态与背景）", list(label_to_path))
        expression_name = col2.selectbox(
            "表情参考（眼睛与嘴巴）", ["不使用"] + list(label_to_path)
        )
        lighting_name = col3.selectbox(
            "光线参考（亮度与色温）", ["不使用"] + list(label_to_path)
        )

        section_label("4.2 基础参数", "日常只调这两项")
        p2, p3 = st.columns(2)
        lighting_strength = p2.slider(
            "光照强度", 0.0, 1.0, 0.6, 0.05,
            help=(
                "调高：更接近光线参考图的亮度与色温；调低：保留底图原光线；"
                "0 = 完全不改光线。这是统计级亮度/色温匹配，不是物理重打光。"
            ),
        )
        feather = p3.slider(
            "边缘羽化", 0, 30, 9, 1,
            help=(
                "调高：贴片边缘过渡更软，接缝更不明显，但嘴边缘可能发虚；"
                "调低：边缘更锐利，但可能出现明显贴片边界。9 左右常用。"
            ),
        )

        section_label("4.3 高级融合参数", "默认参数已够用，需要时再展开")
        st.caption(
            "快速记法：强度越高越像参考，羽化越高边缘越软，变形越高越贴底图脸型；"
            "鼠标悬停各项问号可看完整说明。"
        )
        with st.expander("展开高级参数", expanded=False):
            a1, a2, a3 = st.columns(3)
            # 眼部默认 0：参考图的眼部容易带入伪影，嘴才是表情迁移的核心。
            eye_strength = a1.slider(
                "眼部强度", 0.0, 1.0, 0.0, 0.05,
                help=(
                    "调高：更多搬用参考图的眼睛表情；调低：保留底图眼睛；"
                    "0 = 完全不动眼睛。参考眼部容易带伪影或改变身份，建议保持 0。"
                ),
            )
            mouth_strength = a2.slider(
                "嘴部强度", 0.0, 1.0, 1.0, 0.05,
                help=(
                    "调高：越像参考图的嘴；1.0 = 尽量原样照搬。"
                    "调低：越接近底图原嘴；0 = 不改嘴。低于 0.2 牙齿容易偏薄，建议 0.3–0.8。"
                ),
            )
            color_strength = a3.slider(
                "颜色对齐强度", 0.0, 1.0, 1.0, 0.05,
                help=(
                    "调高：把贴过来的嘴色向底图肤色对齐，色差更小、更自然；"
                    "调低：保留参考嘴自己的颜色与牙齿亮度。跨人时建议调高。"
                ),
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
                help=(
                    "自动（推荐）：同脸走照搬保真，跨人走稳妥泊松。"
                    "Alpha：稳定但可能略显贴上去。泊松：边缘连续，跨人较稳。"
                    "多频段：保留光影好，但跨人可能发灰发粉，不建议手动选。"
                    "照搬保真：沿唇缘 1:1 贴，嘴最像参考，只适合同一张脸。"
                ),
            )
            if blend_mode == "auto":
                st.caption(
                    "提示：自动模式只对嘴部可能启用照搬；眼睛始终用普通融合以避免伪影。"
                    "若判定走照搬，颜色对齐强度不参与（会削弱参考嘴的颜色与牙齿细节）。"
                )
            elif blend_mode == "fidelity":
                st.caption(
                    "提示：照搬保真只迁移嘴部；眼睛仍用普通融合以避免伪影。"
                    "颜色对齐强度在照搬下不参与，嘴部强度决定拷贝比例（1.0 = 原样拷贝）。"
                )
            warp_strength = b2.slider(
                "嘴型变形强度", 0.0, 1.0, 0.0, 0.05,
                help=(
                    "调高：先把参考嘴拉向底图嘴型，贴上去更贴合底图脸型，但会削弱参考表情；"
                    "调低（0）：保持参考嘴原始形状，更像参考，但可能和底图嘴框不匹配。"
                    "跨人嘴型差异大时适当调高，同脸照搬保持 0。"
                ),
            )
            auto_fix = b2.checkbox(
                "生成后自动质检并修正", value=True,
                help=(
                    "勾选：系统按接缝、色差、位移打分，不达标时自动换算法/调色/降低变形。"
                    "取消：保留原始结果，速度略快，但可能留下接缝或色差。"
                ),
            )
        st.caption(
            f"本次将使用：嘴部强度 {mouth_strength} · 眼部强度 {eye_strength} · "
            f"颜色对齐 {color_strength} · 融合算法 {blend_mode} · 嘴型变形 {warp_strength}"
        )

        if st.button("生成本地融合结果", type="primary"):
            try:
                with st.spinner("正在本地融合……"):
                    result = compose_group(
                        base_path=label_to_path[base_name],
                        expression_path=None if expression_name == "不使用" else label_to_path[expression_name],
                        lighting_path=None if lighting_name == "不使用" else label_to_path[lighting_name],
                        # 总强度只在无关键点时兜底用，这里取眼/嘴中较大的一个
                        expression_strength=max(eye_strength, mouth_strength),
                        lighting_strength=lighting_strength,
                        feather=feather,
                        color_strength=color_strength,
                        eye_strength=eye_strength,
                        mouth_strength=mouth_strength,
                        blend_mode=blend_mode,
                        warp_strength=warp_strength,
                        auto_fix=auto_fix,
                    )

                section_label("4.4 融合结果")
                result_col, source_col = st.columns([2, 1])
                with result_col:
                    st.image(result["image"], use_container_width=True)
                with source_col:
                    st.markdown("**来源说明**")
                    st.write(f"融合引擎：{result['engine']}")
                    st.write("本地处理：", "是" if result["local_only"] else "否")
                    info = result.get("expression_info", {})
                    requested = info.get("blend_mode", "alpha")
                    resolved = info.get("resolved_blend_mode")
                    if requested == "auto" and resolved:
                        label = {
                            "fidelity": "照搬保真",
                            "poisson": "普通泊松",
                        }.get(resolved, resolved)
                        st.write(f"融合算法：自动 → {label}")
                    else:
                        st.write(f"融合算法：{requested}")
                    if "alignment_score" in info:
                        active = info.get("fidelity_active", False)
                        identity = info.get("identity_score")
                        detail = (
                            f"同脸置信度 {identity}"
                            if identity is not None
                            else f"几何对齐度 {info['alignment_score']}"
                        )
                        if requested == "auto":
                            st.write(f"自动判断：{'走照搬保真' if active else '走稳妥泊松'}（{detail}）")
                        else:
                            st.write(f"照搬保真：{'已启用' if active else '已回退'}（{detail}）")
                        if info.get("normalized_ref"):
                            st.caption("参考图已做人脸归一化对齐后再照搬。")
                        for message in info.get("warnings") or []:
                            st.warning(message)
                    if info.get("mouth_warped"):
                        st.write("嘴型变形：已启用")
                    st.write(f"底图：{base_name}")
                    st.write(f"嘴部强度：{mouth_strength} · 眼部强度：{eye_strength}")

                    quality = result.get("quality")
                    if quality:
                        st.markdown("**自动质检**")
                        score = quality["overall"]
                        if quality["passed"]:
                            st.success(f"质量评分：{score}/100 · 通过")
                        else:
                            st.warning(f"质量评分：{score}/100 · 未通过")
                        st.caption(
                            f"接缝 {quality['seam']} · 色差 {quality['color']} · 位移 {quality['landmark']}"
                        )
                        for issue in quality["issues"]:
                            st.caption(f"· {issue}")
                        for line in result.get("fix_log", []):
                            st.caption(f"· {line}")
                    st.write(f"表情参考：{expression_name}")
                    st.write(f"光线参考：{lighting_name}")
                    if result.get("warnings"):
                        for warning in result["warnings"]:
                            st.warning(warning)
                    if result.get("output_path"):
                        st.success(f"已保存到：{result['output_path']}")
                        with open(result["output_path"], "rb") as file:
                            st.download_button(
                                "下载结果图",
                                file,
                                file_name=Path(result["output_path"]).name,
                                mime="image/png",
                            )
            except (OSError, ValueError) as exc:
                st.error(f"融合失败：{exc}")

        st.divider()
    with page_tabs[2]:
        section_label("5. 局部编辑", "染色 / 背景 / 色调 / 发型衣款")
        st.caption(
            "这里分两层：5.1 像素编辑只改颜色，原图发丝和布料褶皱全部保留；"
            "5.2 生成式重绘会重新画这块像素，能改形状和款式，但不会和参考照片一模一样。"
        )
        if not segment_model_available():
            st.warning(
                "缺少分割模型 models/selfie_multiclass_256x256.tflite，本节不可用。",
                icon="⚠️",
            )
        else:
            st.caption("5.1 像素编辑 · 只改颜色与背景，不改造型")
            t1, t2, t3 = st.columns(3)
            target_name = t1.selectbox("要改哪张照片", list(label_to_path), key="edit_target")
            hair_ref_name = t2.selectbox(
                "头发颜色取自", ["不染"] + list(label_to_path), key="hair_ref"
            )
            clothes_ref_name = t3.selectbox(
                "衣服颜色取自", ["不染"] + list(label_to_path), key="clothes_ref"
            )

            s1, s2 = st.columns(2)
            hair_strength = s1.slider("头发改色强度", 0.0, 1.0, 0.75, 0.05)
            clothes_strength = s2.slider("衣服改色强度", 0.0, 1.0, 0.75, 0.05)

            b1, b2 = st.columns(2)
            bg_choice = b1.selectbox(
                "背景处理", ["不改", "虚化", "换成纯色", "换成参考照片的背景"], key="bg_choice"
            )
            bg_reference_name = None
            bg_color = (235, 235, 235)
            blur_strength = 41
            if bg_choice == "换成参考照片的背景":
                bg_reference_name = b2.selectbox(
                    "背景取自", list(label_to_path), key="bg_ref"
                )
            elif bg_choice == "换成纯色":
                picked = b2.color_picker("背景颜色", "#EBEBEB", key="bg_color")
                bg_color = tuple(
                    int(picked.lstrip("#")[i:i + 2], 16) for i in (4, 2, 0)
                )  # #RRGGBB → BGR
            elif bg_choice == "虚化":
                blur_strength = b2.slider("虚化程度", 11, 91, 45, 2)

            g1, g2 = st.columns(2)
            tone_choice = g1.selectbox(
                "整体色调", ["不改"] + list(TONE_PRESETS.values()), key="tone_choice"
            )
            tone_strength = g2.slider("色调强度", 0.0, 1.0, 0.6, 0.05)

            if st.button("应用改色 / 换背景", type="primary", key="apply_region_edit"):
                tone_key = next(
                    (k for k, label in TONE_PRESETS.items() if label == tone_choice), ""
                )
                bg_mode = {
                    "不改": "none", "虚化": "blur", "换成纯色": "color",
                    "换成参考照片的背景": "reference",
                }[bg_choice]
                try:
                    with st.spinner("本地分割与改色中……"):
                        edited, edit_info = apply_region_edits(
                            load_image(label_to_path[target_name]),
                            hair_reference=(
                                load_image(label_to_path[hair_ref_name])
                                if hair_ref_name != "不染" else None
                            ),
                            clothes_reference=(
                                load_image(label_to_path[clothes_ref_name])
                                if clothes_ref_name != "不染" else None
                            ),
                            hair_strength=hair_strength,
                            clothes_strength=clothes_strength,
                            background_mode=bg_mode,
                            background_color=bg_color,
                            background_reference=(
                                load_image(label_to_path[bg_reference_name])
                                if bg_reference_name else None
                            ),
                            blur_strength=blur_strength,
                            tone=tone_key,
                            tone_strength=tone_strength,
                        )
                    st.session_state["region_edit_result"] = (edited, edit_info, target_name)
                except (OSError, ValueError) as exc:
                    st.error(f"改色失败：{exc}")

            stored = st.session_state.get("region_edit_result")
            if stored:
                edited, edit_info, stored_target = stored
                st.image(edited, channels="BGR", use_container_width=True)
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
                        if "base_lab" in detail:
                            st.caption(
                                f"{label}：底图 LAB {detail['base_lab']} → 参考 LAB {detail['ref_lab']}"
                            )
                if edit_info.get("note"):
                    st.info(edit_info["note"])
                out_path = GENERATED_DIR / f"edit_{Path(stored_target).stem}.png"
                success, encoded = cv2.imencode(".png", edited)
                if success:
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    encoded.tofile(str(out_path))
                    st.download_button(
                        "下载这张图",
                        data=open(out_path, "rb").read(),
                        file_name=out_path.name,
                        mime="image/png",
                        key="download_region_edit",
                    )

            with st.expander("5.2 生成式重绘：换发型 / 换衣服款式", expanded=False):
                st.caption(
                    "把「头发」或「衣服」区域挖掉，交给本地 SD1.5 + Inpaint 控制网重新画，"
                    "再按原轮廓贴回原图。脸不重绘，背景不动。"
                    "注意这是**生成**不是融合：新发型的走向由模型决定，不会和参考照片一模一样。"
                )
                gen_ok, gen_msg = generative_available()
                if not gen_ok:
                    st.warning(f"生成式链路未就绪：{gen_msg}")
                else:
                    q1, q2, q3 = st.columns(3)
                    gen_target = q1.selectbox(
                        "重绘哪张照片", list(label_to_path), key="gen_target"
                    )
                    gen_region_cn = q2.selectbox("改哪里", ["头发", "衣服"], key="gen_region")
                    gen_ref_name = q3.selectbox(
                        "样式参考（可选）", ["不参考"] + list(label_to_path), key="gen_ref"
                    )

                    st.caption(
                        "「AI 看图」会选一张参考照片发给 DeepSeek 识别发型（长短/颜色/直卷/分缝），"
                        "再自动生成精准提示词；不发原图全文分辨率，只压缩到 1024px 的 JPEG。"
                    )
                    gen_use_vision = st.checkbox(
                        "AI 看图读发型（会发送参考照片到 DeepSeek）",
                        value=True,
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
                        placeholder="例如：长卷发 / 丸子头 / 用第3张的发型 / 牛仔外套",
                    )

                    with st.expander("高级参数", expanded=False):
                        a1, a2, a3 = st.columns(3)
                        gen_steps = a1.slider("采样步数", 15, 40, 28, 1)
                        gen_guidance = a2.slider("文字引导强度", 3.0, 10.0, 6.5, 0.5)
                        gen_ip = a3.slider("参考图影响", 0.0, 1.0, 0.6, 0.05)
                        a4, a5, a6 = st.columns(3)
                        gen_grow = a4.slider("外扩比例（给新造型留空间）", 0.0, 0.45, 0.12, 0.01)
                        gen_control = a5.slider(
                            "重绘力度（低=贴着原图改，高=放手重画）", 0.35, 1.0, 0.9, 0.05
                        )
                        gen_seed = a6.number_input("随机种子", 0, 999999, 1234, 1)

                    if gen_use_vision and gen_ref_name != "不参考" and gen_region_cn == "头发":
                        btn_label = "AI 看图生成 4 张并挑最像"
                    else:
                        btn_label = "开始重绘"

                    if st.button(btn_label, type="primary", key="gen_run"):
                        if not gen_desc.strip() and not (
                            gen_use_vision and gen_ref_name != "不参考"
                        ):
                            st.warning("先写一句想要的效果，或者选一张参考照片用 AI 看图。")
                        else:
                            try:
                                target_img = load_image(label_to_path[gen_target])
                                masks = segment_masks(target_img)
                                if masks is None:
                                    raise RuntimeError("分割模型不可用")
                                region_key = "hair" if gen_region_cn == "头发" else "clothes"
                                if float(masks[region_key].max()) < 0.2:
                                    raise RuntimeError(
                                        f"这张照片没检测到{gen_region_cn}区域，换一张试试"
                                    )
                                mask = gen_expand_mask(
                                    masks[region_key],
                                    region_key,
                                    gen_grow,
                                    protect=(
                                        masks.get("face_skin")
                                        if region_key == "hair" else None
                                    ),
                                )
                                ref_img = (
                                    None if gen_ref_name == "不参考"
                                    else load_image(label_to_path[gen_ref_name])
                                )
                                use_batch = (
                                    gen_use_vision and ref_img is not None
                                    and region_key == "hair"
                                )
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
                                with st.spinner(
                                    "本地生成中……第一次要加载模型（约 20 秒），"
                                    + ("4 张约 40~60 秒。" if use_batch else "之后每张 5~15 秒。")
                                ):
                                    if use_batch:
                                        images, extra = gen_redraw_variants(
                                            target_img, mask, region_key,
                                            gen_desc, ref_bgr=ref_img,
                                            vision_prompt=vision_prompt,
                                            steps=gen_steps, guidance=gen_guidance,
                                            ip_scale=gen_ip, strength=gen_control,
                                            seed=int(gen_seed), variants=4,
                                        )
                                        ranking = None
                                        if images:
                                            with st.spinner("AI 正在给 4 张结果打分……"):
                                                try:
                                                    ranking = rank_candidates(
                                                        ref_img, target_img, images
                                                    )
                                                except Exception as exc:
                                                    st.warning(f"AI 打分失败，结果按顺序展示：{exc}")
                                        st.session_state["gen_result"] = (
                                            images, extra, gen_target, gen_region_cn,
                                            ranking, vision_meta,
                                        )
                                    else:
                                        out_img, extra = generative_redraw(
                                            target_img, mask, region_key, gen_desc,
                                            ref_bgr=ref_img, steps=gen_steps,
                                            guidance=gen_guidance, ip_scale=gen_ip,
                                            strength=gen_control, seed=int(gen_seed),
                                        )
                                        st.session_state["gen_result"] = (
                                            [out_img], extra, gen_target, gen_region_cn,
                                            None, vision_meta,
                                        )
                            except Exception as exc:
                                st.error(f"重绘失败：{exc}")

                    stored_gen = st.session_state.get("gen_result")
                    if stored_gen:
                        images, extra, gen_src, gen_region_used = stored_gen[:4]
                        ranking = stored_gen[4] if len(stored_gen) > 4 else None
                        vision_meta = stored_gen[5] if len(stored_gen) > 5 else None
                        info = extra.get("info", {})
                        if not images:
                            st.warning("没有生成结果，请重试。")
                        else:
                            st.image(
                                load_image(label_to_path[gen_src]),
                                channels="BGR", caption="原图（底图）",
                                use_container_width=True,
                            )
                            if vision_meta:
                                st.caption(
                                    f"AI 读到的参考发型：{vision_meta.get('length')} · "
                                    f"{vision_meta.get('color')} · {vision_meta.get('texture')} · "
                                    f"{vision_meta.get('part')} · {vision_meta.get('bangs')}"
                                )
                                st.caption(f"判断依据：{vision_meta.get('reason', '')}")
                            if ranking:
                                order = [r["index"] for r in ranking if r["index"] < len(images)]
                                shown = [images[i] for i in order]
                                captions = [
                                    f"第 {order[i]+1} 张 · {ranking[i]['score']} 分"
                                    for i in range(len(order))
                                ]
                            else:
                                shown = images
                                captions = [f"候选 {i+1}" for i in range(len(images))]
                            if len(shown) == 1:
                                st.image(shown[0], channels="BGR",
                                         caption=captions[0], use_container_width=True)
                            else:
                                cols = st.columns(2)
                                for i, (img, cap) in enumerate(zip(shown, captions)):
                                    cols[i % 2].image(
                                        img, channels="BGR", caption=cap,
                                        use_container_width=True,
                                    )
                            if ranking:
                                for r in ranking:
                                    st.caption(
                                        f"候选 {r['index']+1}：{r['score']} 分 · {r['reason']}"
                                    )
                            st.caption(
                                f"引擎：{info.get('engine')} · 生成尺寸 {info.get('gen_size')} · "
                                f"耗时 {info.get('elapsed')}s · 参考图引导："
                                f"{'开' if info.get('ip_adapter') else '关'}"
                            )
                            st.caption(f"实际用的 prompt：{info.get('prompt', '')[:160]}")

                            best = images[ranking[0]["index"]] if ranking else images[0]
                            gen_path = GENERATED_DIR / (
                                f"gen_{Path(gen_src).stem}_"
                                f"{'hair' if gen_region_used == '头发' else 'cloth'}.png"
                            )
                            success_gen, encoded_gen = cv2.imencode(".png", best)
                            if success_gen:
                                gen_path.parent.mkdir(parents=True, exist_ok=True)
                                encoded_gen.tofile(str(gen_path))
                                st.download_button(
                                    "下载最像的结果",
                                    data=open(gen_path, "rb").read(),
                                    file_name=gen_path.name,
                                    mime="image/png",
                                    key="download_gen",
                                )
else:
    st.info("请上传至少 2 张同一组照片后开始融合。")

st.divider()
st.caption(
    f"{APP_NAME} | 第五周开发版本 · 本地 AI 合成（{ENGINE_NAME}） · "
    "三层结构：快速合成 / 精细融合 / 局部编辑"
)
