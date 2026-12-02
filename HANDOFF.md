# AI Studio｜新会话交接快照

## 1. 当前项目状态

- 项目：AI Studio
- 本地目录：`D:\AI_Studio`
- 主分支：`main`
- B2/B3-1 已验收基线：`7a14d8e`
- B3-2（crop_x 裁切滑块）提交：`6a390b7`
- B3-3（60 秒循环合成）提交：`512ecb2`
- B4-1（SDXL 同底模 Img2Img）提交：`99285a7`
- B4-2（Qwen-Image-2.1 Base 指令编辑）提交：本轮提交，`git log -1` 可查
- 最新 main 以 `git rev-parse HEAD` 为准
- GitHub 仓库：`PanXiao2016/AI_Studio`（Private）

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
- B4-2 详细报告：`B4-2_ACCEPTANCE_REPORT.md`（本轮提交）
- B4-1 详细报告：`B4-1_ACCEPTANCE_REPORT.md`（Commit `99285a7`）
- B3-2 详细报告：`B3-2_ACCEPTANCE_REPORT.md`（Commit `6a390b7`）
- B3-3 详细报告：`B3-3_ACCEPTANCE_REPORT.md`（Commit `512ecb2`）
- 新 Agent 顺序：① 先读本文件；② 再读当前任务所属阶段的验收报告；
  ③ 改功能前先 `git show <sha>` 看对应 Commit 的实际代码；④ 不重复历史已完成的实测；
  ⑤ 不把未验证事项标记成通过
