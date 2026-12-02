# AI Studio｜新会话交接快照

## 1. 当前项目状态

- 项目：AI Studio
- 本地目录：`D:\AI_Studio`
- 主分支：`main`
- B2/B3-1 已验收基线：`7a14d8e`
- B3-2（crop_x 裁切滑块）提交：`6a390b7`
- B3-3（60 秒循环合成）提交：`512ecb2`
- B4-1（SDXL 同底模 Img2Img）提交：本轮提交，`git log -1` 可查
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
3. Wan2.2
4. H3：576×1024 原声视频
5. HYC Animate（含 B3-2 的 crop_x 水平裁切滑块）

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

## 5. 桌面启动方式

- 桌面入口：`D:\AI_Studio\desktop.py`
- Python：`D:\AI_Studio\.venv\Scripts\pythonw.exe`
- 启动命令：`D:\AI_Studio\.venv\Scripts\pythonw.exe desktop.py`
- Windows 快捷方式：`AI Studio 工作台.lnk`
- 后端地址：`http://127.0.0.1:8090`；ComfyUI：`http://127.0.0.1:8188`
- PyWebView 原生独立窗口，1440×920；`desktop.py` 会复用已有服务，没有运行时才启动 Uvicorn

## 6. 后续可选增强

B4-2 / ControlNet / IP-Adapter 均**未授权**，不得自动启动。
B4-0 盘点结论：ControlNet 有 openposeSDXL 权重但缺 `controlnet_aux` 预处理器；IP-Adapter 仅剩 SD1.5 残件，当前不可用。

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
- B4-1 详细报告：`B4-1_ACCEPTANCE_REPORT.md`（本提交）
- B3-2 详细报告：`B3-2_ACCEPTANCE_REPORT.md`（Commit `6a390b7`）
- B3-3 详细报告：`B3-3_ACCEPTANCE_REPORT.md`（Commit `512ecb2`）
- 新 Agent 顺序：① 先读本文件；② 再读当前任务所属阶段的验收报告；
  ③ 改功能前先 `git show <sha>` 看对应 Commit 的实际代码；④ 不重复历史已完成的实测；
  ⑤ 不把未验证事项标记成通过
