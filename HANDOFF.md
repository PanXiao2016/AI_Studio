# AI Studio｜新会话交接快照

## 1. 当前项目状态

- 项目：AI Studio
- 本地目录：`D:\AI_Studio`
- 主分支：`main`
- B2/B3-1 已验收基线：`7a14d8e`
- B3-2（crop_x 裁切滑块）提交：`6a390b7`
- B3-3（60 秒循环合成）提交：`512ecb2`
- 最新 main 以 `git rev-parse HEAD` 为准
- GitHub 仓库：`PanXiao2016/AI_Studio`（Private）

## 2. B2 队列内核冻结

B2 已完成真实环境验收并正式封存。核心能力：SQLite 持久化任务管理、单 Worker 串行提交、
ComfyUI GPU 执行互斥、排队任务取消、8090 重启期间执行权恢复。

**永久保护边界：** 严禁在后续功能开发中擅自修改 `app.py` 队列内核、任务状态机、
execution_owner、数据库持久化和恢复逻辑。如需调整必须取得架构总监单独授权。
产品定位为 RTX 4060 8GB 单人本地 AI 创作工具，不按高并发云服务设计。

## 3. 已实测可用的管线

1. 关键帧生成
2. Wan2.2
3. H3：576×1024 原声视频
4. HYC Animate（含 B3-2 的 crop_x 水平裁切滑块）

## 4. B3-2：Animate 水平取景（crop_x）

- `GET /api/drivers` 追加 `width/height/default_crop_x/crop_ok`，原有字段保留
- `POST /api/video` 接受可选 `crop_x`，按驱动视频真实宽度钳制到 `[0, width-512]`，
  写入 `templates/animate_wan2.json` 节点 16 `ImageCrop.x`；不传则沿用居中
- 新增 `GET /api/driver-preview?name=&crop_x=`，FFmpeg 直出 512×896 JPEG（不落盘、不走 GPU），
  响应头 `X-Crop-X/Y/W/H/Ms` 供核对；耗时约 0.15–0.3 秒
- 前端：动作迁移页滑块（min 0 / max width-512 / 默认居中），140ms 防抖 + AbortController

## 5. B3-3：成片一键 60 秒循环合成

- `POST /api/gallery/loop60`，body `{"filename":"xxx.mp4"}`，只接受 `D:\AI_Output\ComfyUI` 内文件
- 循环语义：每轮取源片前 N-1 帧（丢末帧冗余重叠）再重复 L 次，凑 58–62 秒
- 音频按同一有效循环时长切片后精确重复，无逐轮累积漂移；有音轨才输出音轨
- 输出 `原文件名_60s_loop.mp4` 同目录，libx264 / crf 18 / yuv420p，保持原宽高；
  先写 `.part` 并 ffprobe 复核，通过后原子替换；不覆盖已有 `_60s_loop.mp4`（409）
- 同一视频并发提交返回 409；全程 CPU，不进 B2 队列、不占 GPU
- 已验收：`H3_I2V_Audio_00002-audio.mp4`（960KB / 73 帧 / 24fps / 带 AAC）→
  `H3_I2V_Audio_00002-audio_60s_loop.mp4`，60.000s / 1440 帧 / 576×1024 / 19.4MB，解码无错误

## 6. 桌面启动方式

- 桌面入口：`D:\AI_Studio\desktop.py`
- Python：`D:\AI_Studio\.venv\Scripts\pythonw.exe`
- 启动命令：`D:\AI_Studio\.venv\Scripts\pythonw.exe desktop.py`
- Windows 快捷方式：`AI Studio 工作台.lnk`
- 后端地址：`http://127.0.0.1:8090`；ComfyUI：`http://127.0.0.1:8188`
- PyWebView 原生独立窗口，1440×920；`desktop.py` 会复用已有服务，没有运行时才启动 Uvicorn

## 7. 后续可选增强

B3-2、B3-3 均已完成。新功能须先取得授权，不得自动启动。

## 8. 全局执行规则

- 不修改已封存的 B2 队列内核
- 不为简单功能进行过度架构设计
- 每轮先核实 Git 状态和工作区
- 不删除、移动、覆盖既有模型、工作流和生成产物
- 不擅自 push、merge 或创建功能分支
- 严禁模拟鼠标、键盘输入及抢占用户桌面焦点
- 优先采用 API、命令行、进程和文件证据
- 所有功能先明确验收标准，再实施

## 9. 验收档案与阅读顺序（必读）

- B3-2 详细报告：`B3-2_ACCEPTANCE_REPORT.md`（Commit `6a390b7`）
- B3-3 详细报告：`B3-3_ACCEPTANCE_REPORT.md`（Commit `512ecb2`）
- 新 Agent 顺序：① 先读本文件；② 再读当前任务所属阶段的验收报告；
  ③ 改功能前先 `git show <sha>` 看对应 Commit 的实际代码；④ 不重复历史已完成的实测；
  ⑤ 不把未验证事项标记成通过
