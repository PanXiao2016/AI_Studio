# B4-2 验收报告：Qwen-Image-2.1 Base 自然语言指令编辑引擎

| 项 | 值 |
|---|---|
| 阶段 | B4-2 |
| 状态 | **通过（端到端 6 项全部达到）**；Peak VRAM 单项**未取得实测值**，已如实标注 |
| 实施基线 | `main@99285a7912b326c1371c3f739e3e89b59695774c` |
| Commit | 本报告随本轮提交入库，SHA 见 `git log -1 --format=%H` |
| GPU | RTX 4060 8 GB（ComfyUI 0.44.2 @ 8188） |
| 验收日期 | 2026-12-02 |

## 1. 目标与实现范围

在**不动 B2 队列内核**的前提下，把盘上已有的 Qwen-Image-2.1 Base 指令编辑工作流接入 AI Studio：
一张原图 + 一句自然语言指令 → 保身份/发型/服装/画风/构图地改表情、背景、动作。

| # | 交付物 | 位置 |
|---|---|---|
| 1 | 独立 Qwen 模板（工作流 + 绑定声明） | `D:\AI_Studio\templates\qwen21_instruction_edit\workflow.json`<br>`D:\AI_Studio\templates\qwen21_instruction_edit\workflow_tp.json` |
| 2 | 后端引擎 + 声明式绑定 + API | `D:\AI_Studio\app.py`（新增约 470 行，集中在 `RevealReq` 之前） |
| 3 | 前端独立面板 + 画廊快捷入口 | `D:\AI_Studio\index.html` |
| 4 | 移交快照 / 本报告 | `D:\AI_Studio\HANDOFF.md` / `D:\AI_Studio\B4-2_ACCEPTANCE_REPORT.md` |

**工作流来源**：`C:\Users\Administrator\.dsh\skills\local-media-gen\assets\qwen21_edit.json`
（+ `qwen21_edit_tp.json`）。本轮**只读引用**，前后 SHA256 一致（`361292bed4937009…aaef0`）。

### 1.1 模板与源工作流的差异（唯一一处）

| 节点 | 源工作流 | 本模板 | 原因 |
|---|---|---|---|
| 2 | `LoadImage` | `LoadImageOutput` | 复用 B4-1 已验证的画廊取图约定（`Keyframes/x.png [output]`）；上传图仍走 `LoadImage`，作为模板内登记的别名声明 |

其余 5 个节点的 `class_type`、连线、loader 组件逐字沿用。采样器按任务书由 `euler`/`simple` 改为
`er_sde`/`beta`（在模板内**显式登记**，不是静默继承）。

## 2. 架构与隔离

### 2.1 组件硬绑定（写在模板里，不进用户参数，无跨引擎回退）

| 角色 | 文件 | 盘上大小 | `/object_info` combo 校验 |
|---|---|---|---|
| UNET | `qwen_image_2.1_int8_convrot.safetensors` | 7,256,783,064 B | ✅ 在 `QwenImageModelLoader.unet_name` |
| VAE | `qwen_image_2.1_vae_bf16.safetensors` | 675,509,688 B | ✅ 在 `vae_name` |
| TextEncoder | `qwen3vl_8b_int8_convrot.safetensors` | 9,350,798,360 B | ✅ 在 `clip_name` |

- 组件缺失 / 不在 combo → `409 qwen_component_missing`，**入队前**拒绝，不做任何自动替换。
- 实测：SDXL checkpoint、Krea GGUF、缺失 TE、Flux VAE 四种跨引擎组件均被 409 拒绝。
- Anima/Krea 用的 2.0 `qwen_image_vae` 与 Qwen2.1 的 `_bf16` 是两份文件，模板固化后者，测试断言二者不等。

### 2.2 声明式节点映射

- 定位依据：`class_type` + 可选角色标签（`_meta.title` 前缀）+ `require_inputs`。
- 失败语义：`role_not_found` / `role_ambiguous`（同类多节点未消歧）/ `missing_input` /
  `wiring_mismatch`（声明连线与模板实际连线不符）——全部入队前抛错。
- Qwen 代码段（467 行）**零硬编码节点 ID**，已用自动化断言检查 `nid == "4"` 一类写法不存在。
- 运行时解析结果（零 GPU，来自 `POST /api/qwen_edit/probe`）：
  `{"input_image":"2","components_loader":"1","instruction_encoder":"3","sampler":"4","decode":"5","save":"6"}`

### 2.3 参数与 API

- 白名单：`image_rel` / `instruction` / `negative` / `steps` / `cfg` / `seed`
  （另接受模板已声明的 `sampler_name` / `scheduler` / `resolution`，均需通过节点 combo / 范围校验）。
- 默认值：steps **20** / cfg **2.5** / sampler **er_sde** / scheduler **beta** / resolution **1024**。
- **Qwen 不使用 SDXL denoise**：`denoise` 固定 1.0；请求体里带 `denoise`/`checkpoint`/`lora`/`strength`/
  `width`/`height`/`node_id`/`filename_prefix` 一律 `400 qwen_param_not_allowed`。
- 关于 **832×1248**：`QwenImageKSampler` 本机节点定义**没有** width/height 输入（已由 `/object_info` 核实）。
  832×1248 是 832:1248 输入在 `resolution=1024` 下的输出几何，已作为**只读展示**写入模板 `ui_defaults`，
  未伪造可编辑尺寸参数。本轮实测输出为 768×1344，原因见第 4.4 节。

### 2.4 LoRA 隔离

- 源工作流**无 `LoraLoader` 节点** → 本轮不暴露 LoRA 选择（`lora_supported=false`），
  未擅自修改原始工作流结构来加未经验证的 LoRA 接线。
- 模板登记了按引擎过滤的 Qwen 候选（10 个，均已逐一确认在盘）：
  `qwen21-nsfw-image-edit` / `chatrlabs-omni-lora-v0.1-bf16` / `pussyV2` / `qwen2.1_penisV01_000004956` /
  `thesealpacas-nsfw-v2` / `NSFW Qwen by TheseAlpacas V2` / `qwen-image-2.1-consistency` /
  `elusarcas-qwen2-1-detailer-v1` / `QI2.1_AnyAngle` / `Anime2Real _Alpha`。
- 明确排除：`femaledVaginus`（盘上缺失）、`VNCCS_QI2_PoseStudioV1.1`（盘上缺失）、
  以及 SDXL `Velina_ZZZ_Illustrious_v09`、`add-detail-xl`、Anima `nsfw_girls_anima`、Krea `krea2_identity_edit_v2_r128`。

### 2.5 B2 队列接入与封存边界

- 入队路径：`POST /api/qwen_edit` → `enqueue_task(kind="keyframe", paradigm="qwen_edit")` → B2 单 Worker。
- **未新增** Worker / 队列 / 生成通道；全文件 `/prompt` 调用点仍**只有 1 处**（Worker 内部）。
- 封存核验（自动化哈希比对，`P1-2 / B2：持久化队列` → `@app.get("/api/meta")`，840 行）：

  | 对象 | 基线 SHA256 | 本轮 SHA256 | 结论 |
  |---|---|---|---|
  | B2 内核段 | `5e78e9de58a0b9677b6b72f57f9d1297c36f7de0fbef826ba5f48322549cdf30` | 同左 | **字节级一致** |
  | `TaskStore` 类 | — | — | **一致** |
  | `enqueue_task` / `_worker_once` / `worker_loop` / `finish_task` / `cancel_task` / `recover_tasks` | — | — | **逐字一致** |

- 冻结区间内的**仅有两行**改动：新增常量 `STAGES_QWEN = {}`；`stage_table` 增加
  `if keyframe and paradigm == "qwen_edit": return STAGES_QWEN` 分派（SDXL 关键帧仍返回 `STAGES_A`）。
- SDXL 功能：`gen_keyframe` / `gen_img2img` 与基线**逐字一致**；`keyframe_i2i.json`、WF_A 均未改动。

## 3. GPU 前非生成验证

### 3.1 后端（`D:\AI_Studio\.b4_2_verify.py`，20/20 通过）

覆盖：模板/源工作流 JSON 解析与节点结构一致；6 角色唯一定位；歧义/类型不符/缺字段/角色标签消歧；
原图与中文指令写入；组件一致性 + 缺失与跨引擎拒绝；默认参数映射；`er_sde`/`beta` 为显式登记；
LoRA 候选过滤；**入队前拒绝矩阵**（空指令、9 类非法参数、类型、越界、非法路径、不存在图片、越界图片、
非法 sampler/scheduler）；seed 随机；`enqueue_task` 唯一入口；无硬编码节点 ID；输出前缀固定且不复用原图；
模板缓存不被污染。

### 3.2 前端（`D:\AI_Studio\.b4_2_fe_verify.js`，15/15 通过）

方法：把 `index.html` 内联脚本原样载入 Node + DOM 桩执行，`fetch` 替换为记录桩，**未开浏览器、未模拟键鼠**。

覆盖：独立面板存在且**不含** `denoise`/`checkpoint`/`lora`/`preset`；默认值 20/2.5/er_sde/beta/832×1248；
画廊同时保留「发送至改图」「起」「终」并新增「发送至 Qwen 编辑」；`sendToQwen` 只带入原图+定位**不触发生成**；
快捷模板只填框不提交；空指令/未选原图被拦下；提交体为 Qwen 独立字段（无 denoise/checkpoint/lora/strength）；
非 Qwen 任务的 WS 状态不污染 Qwen 面板；Qwen 任务完成后按钮复位并显示产物。

### 3.3 运行期零 GPU 复核（8090 已重启新代码）

服务重启后（8188 队列 `running=0 pending=0`、8090 无活动任务）执行：
`GET /api/qwen_edit/meta` → `bindings_ok=true` `components_ok=true`；8 组非法请求全部
`400/404` 且**未产生任何任务**；`POST /api/qwen_edit/probe` 组装结果 6 节点、参数全部落位、
中文指令 UTF-8 往返完好（`将人物的表情调整为自然、温柔的微笑`，len=17）。

## 4. 唯一一次真实 GPU 端到端验收

### 4.1 输入

| 项 | 值 |
|---|---|
| 路径 | `D:\AI_Output\ComfyUI\Keyframes\Velina_480x832_00010_.png` |
| 尺寸 / 大小 | 480×832 / 592,602 B |
| SHA256（前） | `E8C0FC0F7BED7BA689FCEBF9E11BB02117DE17258E215C36C1B752272D4D040A` |
| SHA256（后） | **同左（原图未被修改）** |
| 编辑指令 | 「将人物的表情调整为自然、温柔的微笑，保持人物身份、发型、服装、整体画风与构图尽可能一致，不要改变其他无关细节。」 |
| 参数 | steps 20 / cfg 2.5 / er_sde / beta / resolution 1024 / **seed 520004**（显式固定，便于复现） |

### 4.2 提交与执行

| 项 | 值 |
|---|---|
| API 接收 | `202 queued`，task_id `cec2d9858a7947928b6bac12b3747334`，position 1 |
| 提交时间 | 2026-12-02 22:01:22（本地），epoch 1796220082.71 |
| B2 入队 | `created_at → submitted_at` = 0.12 s |
| Worker 实际执行 | `submitted → started` = 2.16 s；ComfyUI 侧 `execution_start` = 1796220084.981 |
| prompt_id | `09a7f59d-cfbd-4293-a9bf-88ef3597db66` |
| 执行耗时 | **146.73 s**（`started_at → finished_at`）；ComfyUI 日志自报 `Prompt executed in 146.74 seconds` |
| 采样 | 20/20 步，**≈5.40 s/it**（日志 `20/20 [01:47<00:00, 5.40s/it]`） |
| 状态流转 | `queued → running(编辑指令编码) → running(指令编辑采样) → succeeded / 完成` |
| 节点时间线 | 节点1 `加载Qwen2.1组件` 0.0s → 2 `读取原图` 1.43 → 3 `编辑指令编码` 1.50 → 4 `采样` 25.51 → 5 `VAE解码` 144.11 → 6 `保存图片` 146.56 |

### 4.3 产物

| 项 | 值 |
|---|---|
| 完整路径 | `D:\AI_Output\ComfyUI\Keyframes\Velina_qwen_edit_00001_.png` |
| 分辨率 | **768×1344** |
| 大小 | 1,573,804 B |
| SHA256 | `07BA187BD225F9AE8EAC890DC0630BF50FD57EEFCB603ACB26E3D099052D3ECA` |
| 内嵌 prompt 校验 | steps 20 / cfg 2.5 / er_sde / beta / seed 520004 / denoise 1.0 / resolution 1024 —— **与请求 100% 一致** |
| 画廊入库 | `/api/keyframes` 12 → **13**，新条目 `Keyframes/Velina_qwen_edit_00001_.png` |
| 是否覆盖原图 | **否**（前缀 `Velina_qwen_edit`，原图 SHA256 未变） |

### 4.4 输出尺寸说明（**与任务书默认表不同，如实记录**）

- 输入 480×832 长宽比 = **0.5769**；输出 768×1344 长宽比 = **0.5714** → 输出**跟随原图长宽比**。
- 832×1248 的长宽比是 **0.6667**，只对 832:1248 的输入成立；480:832 输入在 `resolution=1024`
  的等比缩放下即 768×1344。
- 由于 `QwenImageKSampler` 无 width/height 输入，**无法**在不改动工作流结构的前提下强制 832×1248。
  本轮**没有**为了凑尺寸去伪造参数或改工作流，因此实测输出以此为准。

### 4.5 VRAM 与 OOM

| 项 | 值 |
|---|---|
| **OOM** | **无**（日志扫描 `OutOfMemoryError` / `Allocation on device` / `CUDA error` / `CUDA out of memory`：0 命中） |
| **Peak VRAM** | **未取得实测值（如实声明，不使用推测值）** |
| 现有证据 | ComfyUI 日志含 `Model QwenImage21TEModel_ … 8916MB Staged`、`Model QwenImage21 prepared for dynamic VRAM loading. 6920MB Staged`、`Model KVCacheModel … 4063MB Staged`、`Model WanVAE … 644MB Staged` —— 这些是**分阶段权重装载量**，**不是**峰值占用 |
| 显存总量 | 8,187 MiB（`/system_stats`：`RTX 4060, total_mib=8187`） |
| 为什么缺 | ComfyUI 0.44.2 日志**不记录显存峰值**；本轮按红线**只允许 1 次 GPU 生成**，无法为采样显存而追加任务；验收前 8090 重启导致 `vram_guard` 记录为 `fallback: JSONDecodeError`（未取到基线值）；任务结束后 `nvidia-smi` 为轻载态（`2459 MiB used`），**不能**冒充峰值 |
| 可确证的下限结论 | 在 8,187 MiB 卡上，146.73 s 内完成 8,916 MB TE + 6,920 MB UNET + 4,063 MB KV + 644 MB VAE 的分阶段装载与 20 步采样，**未发生 OOM** ⇒ 依赖 ComfyUI 的动态 VRAM 装载/CPU offload |

### 4.6 端到端六项判定

| # | 环节 | 结果 | 证据 |
|---|---|---|---|
| 1 | API 接收成功 | ✅ | HTTP 202，返回 task_id |
| 2 | B2 成功入队 | ✅ | `created_at→submitted_at` 0.12 s，position 1 |
| 3 | Worker 实际执行 | ✅ | `submitted→started` 2.16 s，状态转 running 且阶段正确 |
| 4 | ComfyUI 实际生成 | ✅ | prompt_id `09a7f59d…`，`execution_start`→`Prompt executed in 146.74 seconds` |
| 5 | 产物成功保存 | ✅ | 1,573,804 B PNG，768×1344，SHA256 `07BA187B…` |
| 6 | 画廊成功入库 | ✅ | `/api/keyframes` 12 → 13 |

**结论：端到端通过。**

### 4.7 GPU 额度遵守

| 项 | 值 |
|---|---|
| 授权额度 | 1 次真实生成 |
| 实际提交生成任务数 | **1**（`cec2d9858a7947928b6bac12b3747334`） |
| 是否重试 / 补测 / 边界测试 | **否** |
| 旁证 | 22:00 之后创建的任务仅此 1 条；`Velina_qwen_edit*` 产物仅 1 个；ComfyUI `/history` 当日仅 3 条（另 2 条为 B4-1 历史任务，时间戳早于本轮） |

## 5. 证据分级

| 结论 | 证据类型 | 强度 |
|---|---|---|
| Qwen 指令编辑能跑通、耗时、无 OOM | 真实 GPU 任务 + `/api/tasks` + ComfyUI 日志 + `/history` | 强 |
| 参数（20/2.5/er_sde/beta/seed/denoise=1.0）真实落地 | 产物 PNG 内嵌 prompt 逐字段比对 | 强 |
| 组件硬绑定、未混用 SDXL/Anima/Krea 组件 | 模板固化 + `/object_info` combo + 日志实际加载路径 | 强 |
| B2 内核未改 | 840 行区间 SHA256 字节级比对 + 函数逐字比对 | 强 |
| 入队前拒绝矩阵 | 进程内 + 运行期 HTTP 双层实测 | 强 |
| 输出不覆盖原图、入库画廊 | 文件 SHA256 + `/api/keyframes` 计数 | 强 |
| 前端面板与跳转逻辑 | 真实页面脚本 + DOM 桩执行 | 中（逻辑层，**未做真实浏览器点击**） |
| SDXL 无回归 | 代码逐字一致（本轮未实跑 SDXL） | 中（代码级，非运行级） |
| Peak VRAM | **未取得** | — |

## 6. 未验证 / 已知限制

1. **Peak VRAM 无实测值**（原因见 4.5）。若需该数字，须在**获得新授权**后，于任务运行期间采样
   `nvidia-smi` 或启用 ComfyUI 显存日志，且不得以本轮额度补测。
2. **前端未做真实浏览器点击验收**（仅脚本级 + DOM 桩），未开启任何 GUI 自动化。
3. **SDXL 未实跑回归**：B4-1 的 T2I/I2I 本轮未运行，仅以「代码逐字未变」为依据。
4. **输出尺寸不等于 832×1248**：由原图长宽比决定（见 4.4），未新增尺寸控制能力。
5. **Qwen 未接入 LoRA**：源工作流无 `LoraLoader`，本轮按规矩不暴露、不改结构。
6. 只测了 480×832 竖图一种输入几何；其它长宽比、其它 `resolution` 均未实测。
7. **质量评估不由 Agent 代判**：产物视觉效果请由人工查看原图/产物后判断，本报告不做画面内容结论。
8. `vram_guard` 在本次任务中因 8090 重启返回 `fallback`，属既有 B2 行为（未修改），本轮未取到基线显存值。

## 7. 复现

```bash
# 1) 零 GPU 组装自检（不入队、不提交 ComfyUI）
curl -X POST http://127.0.0.1:8090/api/qwen_edit/probe -H "Content-Type: application/json" -d '{
 "image_rel":"Keyframes/Velina_480x832_00010_.png",
 "instruction":"将人物的表情调整为自然、温柔的微笑","seed":520004}'

# 2) 真实生成（会计入队列并占用 GPU，提交前需当轮授权）
curl -X POST http://127.0.0.1:8090/api/qwen_edit -H "Content-Type: application/json" -d '{
 "image_rel":"Keyframes/Velina_480x832_00010_.png",
 "instruction":"将人物的表情调整为自然、温柔的微笑，保持人物身份、发型、服装、整体画风与构图尽可能一致，不要改变其他无关细节。",
 "negative":"","steps":20,"cfg":2.5,"seed":520004}'
```
