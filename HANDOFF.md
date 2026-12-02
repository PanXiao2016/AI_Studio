# AI Studio｜新会话交接快照

## 1. 当前项目状态

- 项目：AI Studio
- 本地目录：`D:\AI_Studio`
- 主分支：`main`
- B2/B3-1 已验收基线：`7a14d8e`
- 当前最新 main 版本以 `git rev-parse HEAD` 为准
- GitHub 仓库：`PanXiao2016/AI_Studio`
- 仓库可见性：Private（以最新 GitHub 查询结果为准）

## 2. B2 队列内核冻结

B2 已完成真实环境验收并正式封存。

核心能力：
- SQLite 持久化任务管理
- 单 Worker 串行提交
- ComfyUI GPU 执行互斥
- 排队任务取消
- 8090 重启期间执行权恢复

**永久保护边界：**

严禁在后续功能开发中擅自修改 `app.py` 队列内核、任务状态机、execution_owner、数据库持久化和恢复逻辑。如确实需要调整，必须取得架构总监单独授权。

当前产品定位为 RTX 4060 8GB 单人本地 AI 创作工具，不按高并发云服务设计。

## 3. 已实测可用的四条管线

以下管线已被项目验收确认可用：

1. 关键帧生成
2. Wan2.2
3. H3：576×1024 原声视频
4. HYC Animate

后续修改必须尊重现有可用工作流，不得未经授权替换、重构或删除。

## 4. 桌面启动方式

- 桌面入口：`D:\AI_Studio\desktop.py`
- Python：`D:\AI_Studio\.venv\Scripts\pythonw.exe`
- 启动命令：`D:\AI_Studio\.venv\Scripts\pythonw.exe desktop.py`
- Windows 快捷方式：`AI Studio 工作台.lnk`
- 后端地址：`http://127.0.0.1:8090`
- ComfyUI：`http://127.0.0.1:8188`

桌面端使用 PyWebView 原生独立窗口，1440×920，支持文本选择。`desktop.py` 会识别已有 AI Studio 服务并复用；没有运行时才启动 Uvicorn。WebView2 Runtime 为运行前提。

## 5. 后续可选增强

- **B3-2：HYC Animate `crop_x` 裁切滑块** —— 用于提供前端裁切位置调节能力，尚未授权实施
- **B3-3：FFmpeg 60 秒循环合成** —— 用于扩展视频循环合成能力，尚未授权实施

两项均为候选增强，不得自动启动。

## 6. 全局执行规则

- 不修改已封存的 B2 队列内核
- 不为简单功能进行过度架构设计
- 每轮先核实 Git 状态和工作区
- 不删除、移动、覆盖既有模型、工作流和生成产物
- 不擅自 push、merge 或创建功能分支
- 严禁模拟鼠标、键盘输入及抢占用户桌面焦点
- 优先采用 API、命令行、进程和文件证据
- 所有功能先明确验收标准，再实施
