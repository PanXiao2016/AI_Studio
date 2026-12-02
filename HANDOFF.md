# AI Studio｜新会话交接快照

## 1. 当前项目状态

- 项目：AI Studio
- 本地目录：`D:\AI_Studio`
- 主分支：`main`
- B2/B3-1 已验收基线：`7a14d8e`
- B3-2（crop_x 裁切滑块）提交：`6a390b7`
- B3-3（60 秒循环合成）提交：`512ecb2`
- B4-1（SDXL 同底模 Img2Img）提交：`99285a7`
- B4-2（Qwen-Image-2.1 Base 指令编辑）提交：`97d18a7`（架构总监已正式签收）
- B4-2-R1（零 GPU 收尾与 Qoder 接管）提交：本轮提交，`git log -1` 可查
- B4-UI（Lanes & Grid 工作台 + Skill 提示词助手）提交：本轮提交，`git log -1` 可查
- 最新 main 以 `git rev-parse HEAD` 为准
- GitHub 仓库：`PanXiao2016/AI_Studio`（Private）

## 1.1 实施通道与治理（B4-2-R1 起生效）

- **本地实施 Agent 已正式切换为 Qoder**，负责源码检查、代码修改、测试、文档维护和 Git 操作。
- **原 DSH 实施通道永久停用**，不得再调用 DSH 或将任务转交 DSH。
- 架构总监（Gemini）：项目方向、范围和授权决策；**GPT-6 继续担任技术组长**：技术方案、实施指导和验收审查。

## 2. B2 队列内核冻结

B2 已完成真实环境验收并正式封存。核心能力：SQLite 持久化任务管理、单 Worker 串行提交、
ComfyUI GPU 执行互斥、排队任务取消、8090 重启期间执行权恢复。

**永久保护边界：** 严禁在后续功能开发中擅自修改 `app.py` 队列内核、任务状态机、
execution_owner、数据库持久化和恢复逻辑。如需调整必须取得架构总监单独授权。
**所有生成任务必须经 `enqueue_task` 入队，禁止绕过 B2 直接向 8188 `/prompt` 提交。**
产品定位为 RTX 4060 8GB 单人本地 AI 创作工具，不按高并发云服务设计。

## 3. 已实测可用的管线

1. 关键帧生成（T2I，WF_A：wai v170 + Velina 0.85 + add-detail 0.6 + FaceDetailer）
2. **图生图微调（I2I，B4-1 新增，同底模同 LoRA，denoise 可调）**
3. **Qwen2.1 指令编辑（B4-2 新增，独立引擎，自然语言改图）**
4. Wan2.2
5. H3：576×1024 原声视频
6. HYC Animate（含 B3-2 的 crop_x 水平裁切滑块）

## 4. 各阶段摘要（细节见对应验收报告）

- **B3-2**：`/api/drivers` 追加 `width/height/default_crop_x/crop_ok`；`/api/video` 接受可选 `crop_x`
  并按真实宽度钳制后写入 Animate 节点 16；`/api/driver-preview` 直出 512×896 JPEG（带 `X-Crop-*` 头）。
- **B3-3**：`POST /api/gallery/loop60`，每轮取前 N-1 帧重复凑 58–62 秒，音频精确切片无漂移，
  `.part` 校验后原子落盘，同视频并发 409，目标已存在 409。
- **B4-1**：`POST /api/img2img`（`image_rel` / `prompt` / `negative` / `lora` / `strength` /
  `checkpoint` / `seed` / `steps` / `cfg` / `denoise`）；模板 `templates/keyframe_i2i.json`
  为 WF_A 的 LoadImage→VAEEncode 变体；denoise 默认 0.45、范围 0.15–0.85；
  前端有关键帧页 Img2Img 面板与卡片「发送至改图」；输出写 `Keyframes/Velina_i2i*`，不覆盖原图。
  实测：480×832 / seed 520004 / 8 步 / cfg 5.5 / denoise 0.45 → 86.9 s，显存峰值 7573 MB，无 OOM。

### B4-2：Qwen-Image-2.1 Base 指令编辑（独立引擎）

- **工作流来源（只读引用，未修改）**：`C:\Users\Administrator\.dsh\skills\local-media-gen\assets\qwen21_edit.json`
  （+ `qwen21_edit_tp.json`）。SHA256 本轮前后一致。
- **模板位置**：`D:\AI_Studio\templates\qwen21_instruction_edit\`
  - `workflow.json`：6 节点 API 格式，逐字沿用源工作流 `class_type`（唯一差异：原图节点
    `LoadImage` → `LoadImageOutput`，复用 B4-1 已验证的画廊取图约定）
  - `workflow_tp.json`：引擎标识 / 组件硬绑定 / 声明式 `bindings` + `wiring` / 参数表 / LoRA 候选
- **组件硬绑定（写在模板里，不进用户参数，不做任何跨引擎回退）**：
  - UNET `qwen_image_2.1_int8_convrot.safetensors`
  - VAE `qwen_image_2.1_vae_bf16.safetensors`（**不是** Anima/Krea 用的 2.0 `qwen_image_vae`）
  - TextEncoder `qwen3vl_8b_int8_convrot.safetensors`
- **参数默认值**：steps 20 / cfg 2.5 / sampler `er_sde` / scheduler `beta` / resolution 1024。
  源工作流原为 `euler`+`simple`，本轮按任务书改为 `er_sde`+`beta`（在模板内显式登记，非静默继承）。
  **Qwen 不使用 SDXL denoise**（`denoise` 固定 1.0），也不继承 Checkpoint / LoRA / FaceDetailer。
  `width/height` **不是** `QwenImageKSampler` 的输入（已由 `/object_info` 核实）→ 不暴露假尺寸参数；
  输出几何由原图长宽比 + `resolution` 决定（832×1248 只对 832:1248 输入成立）。
- **声明式节点映射**：按 `class_type` + 角色标签定位，命中 0 个 / 多于 1 个 / 缺字段 / `wiring`
  与模板实际连线不符，一律入队前报错。Qwen 代码段内**无任何硬编码节点 ID 匹配**。
- **入队方式**：`POST /api/qwen_edit` → `enqueue_task(kind="keyframe", paradigm="qwen_edit")`
  → B2 单 Worker。未新增 Worker、未新增生成通道、未直连 `/prompt`（全文件仅 Worker 内 1 处）。
- **输出**：`SaveImage.filename_prefix = Keyframes/Velina_qwen_edit`（模板固定，客户端不可改），
  新文件入库关键帧画廊，不覆盖原图。
- **LoRA**：源工作流无 `LoraLoader` 节点 → 本轮**不暴露 LoRA 选择**（模板已按引擎过滤出 10 个
  盘上存在的 Qwen 候选，但 `lora_supported=false`），未擅自改动原始工作流结构。
- **一次真实 GPU 实测**（seed 520004，指令「改为自然温柔的微笑，其余保持一致」）：
  task `cec2d9858a7947928b6bac12b3747334` / prompt `09a7f59d-cfbd-4293-a9bf-88ef3597db66`；
  执行 **146.73 s**（ComfyUI 自报 146.74 s，20 步 ≈5.4 s/it）；输出
  `D:\AI_Output\ComfyUI\Keyframes\Velina_qwen_edit_00001_.png`，**768×1344**，1,573,804 B；
  画廊 12 → 13 张；**无 OOM**；原图 SHA256 前后均为 `E8C0FC0F…040A`（未变）。
  ⚠️ **Peak VRAM 未取得实测值**（ComfyUI 0.44.2 日志不记录显存峰值，且该轮未做采样），
  仅可确认无 OOM 与 146.73 s 内未发生显存溢出；详见 B4-2 验收报告第 4 节。

## 5. 桌面启动方式

- 桌面入口：`D:\AI_Studio\desktop.py`
- Python：`D:\AI_Studio\.venv\Scripts\pythonw.exe`
- 启动命令：`D:\AI_Studio\.venv\Scripts\pythonw.exe desktop.py`
- Windows 快捷方式：`AI Studio 工作台.lnk`
- 后端地址：`http://127.0.0.1:8090`；ComfyUI：`http://127.0.0.1:8188`
- PyWebView 原生独立窗口，1440×920；`desktop.py` 会复用已有服务，没有运行时才启动 Uvicorn

## 6. 后续可选增强

ControlNet / IP-Adapter 均**未授权**，不得自动启动。
B4-0 盘点结论：ControlNet 有 openposeSDXL 权重但缺 `controlnet_aux` 预处理器；IP-Adapter 仅剩 SD1.5 残件，当前不可用。
B4-2 遗留：Qwen 指令编辑的 **Peak VRAM 尚未取到实测值**；Qwen 工作流未接入 LoRA（源工作流无 `LoraLoader`）。

## 7. 全局执行规则

- 不修改已封存的 B2 队列内核
- 不为简单功能进行过度架构设计
- 每轮先核实 Git 状态和工作区
- 不删除、移动、覆盖既有模型、工作流和生成产物
- 不擅自 push、merge 或创建功能分支
- 严禁模拟鼠标、键盘输入及抢占用户桌面焦点
- 优先采用 API、命令行、进程和文件证据
- 所有功能先明确验收标准，再实施

## 8. 验收档案与阅读顺序（必读）

- B4-0 资产报告索引：`B4-0_ASSET_REPORT_INDEX.md`（七份历史资料绝对路径）
- B4-UI 详细报告：`B4-UI_ACCEPTANCE_REPORT.md`（本轮提交）
- B4-2 详细报告：`B4-2_ACCEPTANCE_REPORT.md`（本轮提交）
- B4-1 详细报告：`B4-1_ACCEPTANCE_REPORT.md`（Commit `99285a7`）
- B3-2 详细报告：`B3-2_ACCEPTANCE_REPORT.md`（Commit `6a390b7`）
- B3-3 详细报告：`B3-3_ACCEPTANCE_REPORT.md`（Commit `512ecb2`）
- 新 Agent 顺序：① 先读本文件；② 再读当前任务所属阶段的验收报告；
  ③ 改功能前先 `git show <sha>` 看对应 Commit 的实际代码；④ 不重复历史已完成的实测；
  ⑤ 不把未验证事项标记成通过

## 9. B4-2-R1：零 GPU 收尾与 Qoder 接管（2026-12-02）

基线 `main@97d18a7536b2aba2345f54ca2dcb234b8c2f3117`，全程 **0 次 GPU 生成、0 次
`enqueue_task`、0 次 ComfyUI `/prompt`**；B2 队列封存边界未修改（`app.py` 本轮零改动）。
详细证据见 `B4-2_ACCEPTANCE_REPORT.md` 第 8 节。

1. **probe 完整调用链安全核查：通过（只读安全）**。`qwen_edit_probe`（app.py:2230）→
   `build_qwen_workflow`（app.py:2126）及全部辅助函数逐一追踪：仅模板读取、JSON 解析、
   声明式绑定、参数/组件校验与内存深拷贝组装；唯一外部请求是 `GET /object_info`
   （`object_info` app.py:1224 → `http_json` payload=None 即 GET）。无 enqueue_task、
   无 `/prompt`、无数据库/文件写入、无 execution_owner/任务状态改动；`vram_guard`
   （含 `/free`）唯一调用点在 Worker 内（app.py:897），不在 probe 链上。
2. **Qwen 输出尺寸口径**：由工作流按输入图片及内部缩放规则自动确定，**不承诺固定
   832×1248**。前端 `index.html` Qwen 面板静态「832 × 1248」已改为自适应说明并保留
   实测案例（480×832 输入 → 768×1344 输出）；未新增宽高输入框，未改工作流/采样默认值。
   模板 `ui_defaults` 中 width/height 仍为只读展示登记（按红线未改模板），前端不渲染该两值。
3. **无 GPU 运行期自检（复用运行中的 8090 服务，未重启）**：
   - `GET /api/qwen_edit/meta` → 200，`bindings_ok=true`、`components_ok=true`，
     引擎 `qwen21_instruction_edit`，三组件硬绑定正确。
   - `POST /api/qwen_edit/probe` → 200，`dry=true`、6 节点、角色映射与 B4-2 报告一致、
     中文指令 UTF-8 往返完好；调用前后任务列表逐字节一致（9 条）、ComfyUI 队列 0/0、
     `studio.db`/`-wal`/`-shm` 大小与 mtime 不变、两份模板 SHA256 不变、画廊 13 张无新增。
     （首次请求因客户端 shell 编码导致 body 解析 400，未触及业务逻辑；改用 UTF-8 文件体重试成功。）
   - **非法参数拦截**：`POST /api/qwen_edit` 带 `denoise:0.45` → 400
     `qwen_param_not_allowed`（`unknown=["denoise"]`），在 `enqueue_task` 之前拒绝
     （白名单校验 app.py:1966 先于入队 app.py:2252）；前后队列/DB 零变化。
   - **SDXL/Qwen 路由共存**：SDXL 原有路由全部保留（`GET /api/meta` 实测 200），
     Qwen 三路由独立注册于 `/api/qwen_edit*`，无同路径同方法冲突；Qwen 独立模板、
     独立参数，不继承 SDXL denoise/checkpoint/lora。
4. **前端静态检查（脚本级）**：Qwen 面板/原图选择/快捷指令/画廊「发送至 Qwen 编辑」/
   SDXL 面板与「发送至改图」入口全部在位；内联 JS `node --check` 通过；本轮 diff 仅
   `index.html` 尺寸文案 2 行。**未做真实浏览器点击验收，未做真实 GPU 生成验收**。
5. `.workbuddy-ai/` 保留未动（未跟踪目录，不入库）。

## 10. B4-UI：Lanes & Grid 工作台 + Skill 提示词助手（2026-12-02）

基线 `main@ae1772116cfd808c3c3a9d213dd837e3d7c9eec5`，全程 **0 次真实生成、0 次新增
enqueue_task 调用、0 次 ComfyUI /prompt 提交**；ComfyUI 未重启；B2 内核字节级未改。
详细证据见 `B4-UI_ACCEPTANCE_REPORT.md`（157/157 项检查通过）。

1. **前端重构**（`index.html`，+890/−289）：上下两分区（图像：SDXL T2I / SDXL Img2Img /
   Qwen Edit；视频：Wan 循环 / H3 原声 / Animate），六条跑道共用同一套六列网格
   （Workflow|Engine|Inputs|Params|Status|Output）。全部既有控件 ID、处理函数、请求体
   字段/默认值/防抖语义保留（DOM 桩 62 项断言）。Wan 跑道内含 flf/i2v/t2v 页签，H3 跑道
   内含 h3/ref2v 页签，Animate 固定；参数不强制统一（Qwen 无 denoise，Animate 保留
   crop_x 滑块 + 140ms 防抖实时预览）。顶部常驻 B2 状态条只读自 `/api/tasks`（2.5s 轮询
   + 既有 WS），不可达时如实显示。历史画廊保留全部既有能力。
2. **跨跑道接力**：图像跑道 Output 列与画廊图片卡片新增 `→ H3 原声 / → Animate / → Wan 循环`，
   只填对应跑道真实参考图槽（h3Slot/animSlot/slotStart）+ 预览 + 平滑滚动 + toast，
   **绝不自动提交**；各槽互不串扰（实测断言）。
3. **后端新增**（`app.py`，+559/−0 单一插入块）：`POST /api/prompt/assist`，六工作流
   白名单 + 六套确定性离线 Skill（Danbooru 标签 / 重绘 local·global / Qwen 中文四段式 /
   Wan 无缝循环 / H3 竖屏原声 / Animate 外观-only）。**不入队、不触 GPU、不写文件**；
   ref_image 走既有安全路径校验，只回显内部 rel。角色触发词仅来自真实预设且用户点名。
   外部 OpenAI-compatible / Ollama 为可选通道：B2 空闲只读前置、env 配置、20s 超时、
   失败一律离线回退；Ollama 需显式 `AI_STUDIO_OLLAMA_CPU_ONLY=1` 且 `num_gpu=0`；
   外发只含意图文本，绝不外发图片/路径/Key。
4. **前端助手联动**：每跑道意图输入 + ✨按钮 + 3 个快捷场景词 + 预览/应用/撤销；
   空字段直填、非空须显式替换、可撤销、失败不清空用户内容；i2i edit_scope 只传助手。
5. **本轮修复**：H3 Skill 对「无背景音乐」的否定语义误加配乐 → 显式否定优先（NO_MUSIC_KEYS）。
6. **UI 默认值（B4-UI-R1 已更正）**：I2I 跑道步数默认恢复为 **28**（曾短暂设为 8，属未经授权的请求行为变化，已修正）；
   视频跑道负向框独立（初始值同 DEFAULT_NEG）。API 语义均未改，详见 §11。
7. **未验证项**（不得视为通过）：真实浏览器点击、真实生成回归、外部 LLM 真实服务连通。
   验证脚本为本地未跟踪 dotfile：`.b4_ui_verify.py` / `.b4_ui_http_verify.py` /
   `.b4_ui_fe_verify.js` / `.b4_ui_http_evidence.json`。
8. 8090 现以无窗口 uvicorn 后台进程运行新代码；`desktop.py` 未改，桌面启动会自动附着复用。

## 11. B4-UI-R1：默认请求行为核验与修正（2026-12-03）

- 核验结论：Img2Img 前端默认 steps 从基线 28 变为 8，属未经授权的请求行为变化；
  已保留 Qoder 中断前的修正，将 `#i2iSteps` 恢复为 **28**，`genI2I()` 仍显式发送数值型 `steps`。
- 后端 `I2IReq.steps = 8`（`app.py:1532`）**保持不变**：正常前端请求显式传 steps，不使用该缺省值。
- 视频负向提示词行为与基线一致：Wan / H3 / Animate 均显式发送字段 `negative`，
  默认 `DEFAULT_NEG`，用户留空发送空字符串 `""`（非 null、非省略）；H3 工作流不注入 negative 的既有行为保持原状。
- 控件 ID 从共享 `#neg` 拆为 `#wanNeg` / `#h3Neg` / `#animNeg` 仅属 UI 结构变化，不改变请求 payload 与后端处理。
- 本轮**未修改** B2 队列内核、`app.py`、工作流模板与六条生成接口；**零 GPU 生成**，
  未重跑 B4-UI 157 项测试，未做浏览器实测，未重启服务。
- 详细逐项对照见 `B4-UI_ACCEPTANCE_REPORT.md` §10。
