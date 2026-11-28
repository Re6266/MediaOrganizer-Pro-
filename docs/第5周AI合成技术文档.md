# 第 5 周 AI 合成技术文档

**项目：** MediaOrganizer-Pro
**模块主题：** AI 最佳瞬间合成——组内照片的表情、光线融合与局部编辑
**编写日期：** 2026-11-28（11-29 补充视觉辅助与页面重排）
**对应周报：** `weekly-report/第五周周报.md`

---

## 1. 模块定位与边界

用户提交一组（2–8 张）照片，选一张当底图，系统只在这组照片内部做局部融合与编辑，产出一张新图。

**核心约束：**

- **范围限定**：只用当次上传的照片，不读取历史照片库、不检索 `media_id`。
- **隐私口径**：表情/光线融合、像素改色、生成式重绘全部在本地完成，原图不上传。
  - 自本周起，生成式换发型的「AI 看图读特征」与「候选打分」会把**压缩到最长边 1024px 的 JPEG** 发给 DeepSeek（`deepseek-flash`）。此口径经用户明确同意，页面有默认开启的开关并明确提示，关闭即退回纯本地。
- **能力边界**：姿态以底图为准；只迁移眼/嘴局部与光线色调；换发型/换衣款属于生成式重绘，不保证与参考图 1:1。

---

## 2. 总体架构

```
上传照片组
   │
   ├─ 分析层：MediaPipe FaceLandmarker（478 点）+ 光照统计 → 角色推荐
   │
   ├─ 输入层（页面三层标签页）
   │    ├─ 3 快速合成：一句话 → 解析层（本地规则 + DeepSeek 兜底）→ 参数
   │    ├─ 4 精细融合：手动选底图/表情/光线 + 参数
   │    └─ 5 局部编辑：5.1 像素改色/背景/色调；5.2 生成式重绘
   │
   ├─ 执行层
   │    ├─ 融合引擎 local-group-fusion-v2：alpha/poisson/multiband/fidelity/auto
   │    ├─ 区域编辑：MediaPipe selfie-multiclass 分割 + LAB 色度迁移
   │    └─ 生成式：SD1.5 inpaint（独立环境 ai-genenv）+ IP-Adapter
   │         └─ 视觉辅助：读发型特征 → 多候选生成 → AI 打分选优
   │
   └─ 质检层：接缝/颜色/位移三指标打分 + 自动修正 → 落盘 data/generated/ + 下载
```

目录与关键文件：

| 文件 | 职责 |
|---|---|
| `pages/4_AI合成.py` | 三层标签页 UI、输入校验、结果展示与下载 |
| `modules/group_composition.py` | 融合引擎（五种模式、几何归一化、照搬保真、强度形变插值） |
| `modules/face_mesh.py` | MediaPipe FaceLandmarker 封装 + 三级降级 |
| `modules/warp_utils.py` | RBF 位移场求解 |
| `modules/advanced_blend.py` | 泊松与多频段融合 |
| `modules/quality_check.py` | 自动质检与修正 |
| `modules/command_parser.py` | 中文指令本地规则解析 |
| `modules/llm_client.py` | DeepSeek 文本兜底 + 视觉发型识别/候选打分 |
| `modules/region_transfer.py` | 人像分割 + 改色/背景/色调 |
| `modules/generative_edit.py` | 生成式重绘调度（单张/批量/视觉 prompt） |
| `modules/gen_worker.py` | 独立环境 worker，一次加载模型跑多种子 |

---

## 3. 人脸检测（modules/face_mesh.py）

- 采用 MediaPipe Tasks API 的 `FaceLandmarker`，本地模型 `models/face_landmarker.task`（3.58MB），CPU 运行，输出 478 个关键点。
- 封装为 `detect(image_bgr)`，输出眼睛、嘴、脸框区域及检测级别。
- 三级降级：模型/依赖缺失时依次退到 Haar 级联 → YCrCb 肤色启发式 → 中心区域估计；页面如实显示当前级别，不冒充 AI。
- 关键点索引常量：`LEFT_EYE=[33,133,159,145,158,153]`、`RIGHT_EYE=[362,263,386,374,387,380]`、`MOUTH=[0,13,14,17,61,291,78,308,62,292]`、`FACE_OVAL=[10,152,234,454,323,93,351,137,345,352]`。

## 4. 融合引擎（modules/group_composition.py）

引擎名 `local-group-fusion-v2`，五种模式 `BLEND_MODES = (alpha, poisson, multiband, fidelity, auto)`。

### 4.1 几何归一化与同脸判别

- 用 **Umeyama 闭式解**拟合相似变换（平移/旋转/缩放），把参考图归一化到底图坐标系后再融合。
- 同脸判别：取 21 个刚性关键点（`_IDENTITY_LANDMARKS`，鼻梁/鼻翼/颧骨/脸颊轮廓/眉心，**刻意排除眼和嘴**），归一化残差算置信度，阈值 `FIDELITY_MIN_ALIGNMENT = 0.72`。
- 不用 `estimateAffinePartial2D`：其内部 RANSAC 会把形状差异当离群点剔除、残差恒为 0，判别器失效。
- 实测：参考图平移 150px、旋转 8°、缩放 82%、裁切 80% 均正确判同脸；水平翻转、跨人判 0 分回退泊松。

### 4.2 照搬保真（fidelity）

- 沿外唇 20 点（`_LM_OUTER_LIP`）1:1 原样贴，唇缘外一圈 5% 唇宽走泊松过渡，唇外皮肤做 LAB 颜色补偿。
- 旧实现把参考嘴框整体缩放进底图嘴框，闭嘴配大笑时嘴被压扁 24%；改后嘴宽 249px 对参考 252px（比值 0.99）。

### 4.3 中间强度形变插值（消除双层唇线）

- 旧实现按强度把贴好的唇半透明叠回底图，两道唇线各占一半浓度形成重影。
- 新实现：唇部关键点按强度在「底图唇」与「参考唇」之间线性取值，用**精确 RBF（解线性系统）**把参考唇像素搬到插值位置，控制点含 8 个内唇点（`_LM_INNER_LIP`），平滑尺度 `sigma ≈ 唇宽 3.5% ≈ 8px`，位移场定义在目标位置，核心区始终 100% 覆盖。
- 要点：控制点必须含内唇（真正变化的是内唇张开距离）；用高斯加权平均会让上下唇反向位移互相抵消；位移场定义在源位置会贴歪。
- 实测强度 0.15~1.0 嘴部开合度单调递增、无重影；低于 0.2 牙齿偏薄，建议 0.3–0.8。

### 4.4 小脸门槛

- 人脸框短边低于 `MIN_FIDELITY_FACE_PX = 112` 时不硬照搬（关键点抖动 2–3px、唇缘仅十几个像素），自动回退泊松并说明原因。

### 4.5 默认强度修复

- 用户未指定强度时，此前同人默认 1.0、跨人却跟 `expression_strength`（默认 0.6）走，导致同一句「用2的嘴」换成不同人牙齿亮度从 L* 205 掉到 182。现统一默认 1.0，并补回归测试。

## 5. 指令解析（command_parser.py + llm_client.py）

- **C 方案**：本地规则优先，置信度低或结构可疑时调 DeepSeek 兜底，失败自动降级。
- `ComposeCommand` 字段：底图/表情参考/光线参考编号、眼/嘴/颜色强度、融合算法，以及区域来源 `hair_source/clothes_source/hair_strength/clothes_strength`。
- 语料 406 条，八类覆盖编号变体、角色同义词、倒装省略、强度表达、算法名、文件名称呼、模糊口语、区域角色，全部回归通过。
- **守卫规则**：一句两个编号无来源标记时不猜、标记可疑转兜底；模型把「换发型」误填成发色来源时直接拒绝回退；解析后无可执行的改动时页面明确提示、不原样返回底图。

## 6. 区域编辑（modules/region_transfer.py）

- 用 MediaPipe `selfie_multiclass_256x256.tflite` 分割六类：背景(0)/头发(1)/身体皮肤(2)/面部皮肤(3)/衣服(4)/配件(5)。
- 改色用 **LAB 色度迁移**：搬移 a/b 均值 + 明度乘性缩放，保留纹理。近中性色（头发）在 HSV 下色相极不稳定、实测染出绿色发丝，故不用 HSV。
- 支持：头发/衣服改色（颜色来自参考图或中文颜色词）、背景虚化/纯色/取参考图、warm/cool/vintage/mono 四种色调。
- 实测改色只动目标区域，脸部与背景像素差 < 2。
- `recolor_from_sources()`：整张底图只分割一次，按顺序改色，单区域失败不影响其他区域。

## 7. 生成式重绘（generative_edit.py + gen_worker.py）

### 7.1 基础链路

- 模型：SD1.5 inpaint（DreamShaper 8，9 通道 UNet）+ IP-Adapter 人脸保持。
- 独立环境 `D:\ai-genenv`（与项目 `.venv` 完全隔离，避免 diffusers 顶掉 torch/opencv 版本），GPU RTX 4060 8GB，单张约 19–21 秒。
- 子进程调度：`generative_edit.py` 写临时 job.json → 调 `D:\ai-genenv\Scripts\python.exe gen_worker.py --job`，结果图片回传，主环境零污染；模型缺失时页面优雅降级。
- mask 外扩时保护人脸不被啃到；回贴时只按 mask 混合，mask 外 100% 用原图像素。

### 7.2 AI 看图读发型（本周新增）

- 视觉模型 `deepseek-flash`（V4.1-Flash，原生图片理解）。此前用的 `deepseek-chat` 是纯文本，实测发现可切换。
- `_image_to_data_uri()`：图片最长边压到 `VISION_MAX_SIDE = 1024`，JPEG quality 85，转 base64 data URI；不落盘、不改原图。
- `describe_hairstyle()`：system prompt 要求只输出 JSON，字段 `length/color/texture/part/bangs/prompt/reason`；对 length/texture/part/bangs 做枚举白名单校正，prompt 非空校验；失败抛 `LLMError`。
- `describe_vision()`：把识别结果翻译成英文 SD prompt，并从 color 映射出 `color_en` 钉住发色，避免模型自由发挥。
- 教训：视觉模型推理也吃 `max_tokens`，单图描述 200 会返回空（全被 reasoning 消耗），需 800；候选打分 1500 也会截空，需 2500。

### 7.3 多候选生成 + AI 打分（本周新增）

- `gen_worker.py`：`job["seeds"]` 支持一次加载模型跑多个种子（种子间隔 7919，默认 4 个），避免重复加载 4 次（每次约 20 秒）；输出 `out_0..out_n`，返回 `outs/seeds/elapsed` 等。
- `redraw_variants()`：优先用视觉 prompt，否则退回本地词表； vision_prompt 与用户手写描述可拼接；返回图片列表 + 信息字典。
- `rank_candidates()`：把参考图 + 底图 + N 张候选一起发给视觉模型，按「发型相似度 60% / 脸是否本人 25% / 衣服背景是否没变 15%」打分（0–100）排序；对 index/score 做合法性校验，缺评分的候选补 0 分；失败抛 `LLMError` 由上层降级。
- 实测：4 张候选约 33–39 秒，AI 打分选出最优（86 分）。

## 8. 自动质检（modules/quality_check.py）

从接缝强度、颜色一致性、关键点位移三个可量化指标加权打分（0–100），不达标时自动修正（换算法、提颜色对齐、降变形强度），页面显示质检报告与修正记录。

## 9. 页面结构（pages/4_AI合成.py）

三层顶层标签页：

- **3 快速合成**：一句话，解析表情/光线/头发衣服颜色来源；无可执行改动时明确提示。
- **4 精细融合**：4.1 选参考角色、4.2 基础参数、4.3 高级融合参数（默认折叠）、4.4 融合结果。
- **5 局部编辑**：5.1 像素编辑（只改颜色与背景，不改造型）、5.2 生成式重绘（换发型/衣款，含 AI 看图开关、4 图对比、AI 打分、下载最优）。

所有可调参数（光照强度、边缘羽化、眼/嘴强度、颜色对齐、融合算法、嘴型变形、自动质检）均带悬浮说明，写清调高/调低效果与推荐值；高级参数区有常驻速记。

## 10. 测试

- 全量 **128/128** 通过（`python -m unittest discover -s tests`）。
  - `test_command_parser.py` 23 用例（406 条语料 + 区域角色 + 守卫）
  - `test_fidelity.py` 21 用例（强度单调性、小脸回退、跨人默认强度）
  - `test_region_transfer.py` 19 用例
  - `test_generative_edit.py` 17 用例
  - `test_vision_edit.py` 13 用例（视觉接口 mock、失败降级、批量种子规则）
- Streamlit AppTest：上传模拟/真实照片后三标签页、14 滑块、全部按钮正常，一句话解析可用，无异常。
- 像素级回归：只传嘴部时，嘴部框外改动为 0（眼睛/脸型/皮肤/背景不受影响）。
- 端到端实测：底图 + 短发参考图，AI 读图 → 4 张生成 → AI 打分，4 张全变短发、脸与衣服背景不变。

## 11. 已知限制与后续

1. 跨人笑容幅度受底图嘴型约束（为贴合脸型的有意取舍）。
2. 嘴部强度 < 0.2 牙齿偏薄，建议 0.3–0.8。
3. 生成式换发型有相似度天花板：AI 读准长短/颜色/直卷/分缝，但发尾弧度、具体蓬松度做不到 1:1（实测贴头短发 → 齐肩 bob）。结构级复刻需专用模型（如 Stable-Hair，AAAI 2025，约 6.4GB 权重 + 独立环境，尚未实施）。
4. 一句话里的区域改色只支持「取某张的颜色」，不支持直接说颜色名；生成式换发型仍需到 5.2 手动触发，未接入一句话流程。
5. 阈值（同脸 0.72、小脸 112px、质检权重）在小样本上标定，需大样本复核。
6. 下周计划：合成结果入库与来源追踪、合成入口对接照片组、一句话接入颜色名与生成式重绘、发型迁移保真度评估。
