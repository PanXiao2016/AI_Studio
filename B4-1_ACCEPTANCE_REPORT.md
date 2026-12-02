# B4-1 验收报告：SDXL 同底模 Img2Img 图像微调

| 项 | 值 |
|---|---|
| 阶段 | B4-1（路线 B：沿用 WF_A 的 SDXL 底模） |
| 状态 | **通过**（单张真机验证通过 + 前后端接线完成） |
| Commit | 本报告随本轮提交入库，SHA 见 `git log -1 --format=%H` |
| 父提交 | `0f584ad91c670faf48abad82610d47af6a0545f4` |
| 改动文件 | `app.py`（+57/−0）、`index.html`（+67/−4）、新增 `templates/keyframe_i2i.json`、新增 `B4-0_ASSET_REPORT_INDEX.md`、本报告、`HANDOFF.md` |
| 验收日期 | 2026-12-02 |
| GPU | RTX 4060 8 GB（ComfyUI 0.44.2 @ 8188） |

> 证据分级见第 8 节。**未做真实浏览器点击验收**；前端结论来自「真实页面脚本 + DOM 桩」执行与 HTML 源码核对。

## 1. 功能目标与实现范围

在现有「关键帧抽卡」工作区增加一条**同底模图生图**分支：以已有 Velina 关键帧为参考，
用同一套 SDXL Checkpoint + Velina LoRA + add-detail LoRA + 正负提示词 + 采样器，通过 `denoise` 控制重绘幅度，
产出新图并进入原有关键帧图库。

实现范围：

1. 新增 API 模板 `templates/keyframe_i2i.json`（12 节点，API 格式）。
2. 新增 `POST /api/img2img`，统一走 `enqueue_task` → B2 单 Worker 队列。
3. 前端：Img2Img 面板（参考图槽 + denoise 滑块 + 开始改图）、关键帧卡片新增「发送至改图」。
4. **未改动**：WF_A（`Workflow_A_Keyframe_480x832.json`）、`/api/keyframe` 函数体、T2I 按钮与参数区、B2 队列内核。

### 1.1 工作流结构（相对 WF_A 的唯一差异）

```
WF_A : Checkpoint → LoRA×2 → CLIP×2 → EmptyLatentImage ─┐
                                                        └→ KSampler(denoise=1.0) → VAEDecode → FaceDetailer → SaveImage

I2I  : Checkpoint → LoRA×2 → CLIP×2 → LoadImage → VAEEncode ─┐
                                                             └→ KSampler(denoise 可调) → VAEDecode → FaceDetailer → SaveImage
```

- 节点 6 `EmptyLatentImage` → `LoadImage`；新增节点 12 `VAEEncode(pixels=6, vae=1:2)`；
- 节点 7 `KSampler.latent_image` 改接 `["12",0]`，`denoise` 可调；
- 节点 1/2/3/4/5/8/9/10/11 的参数**原样保留**（FaceDetailer 的 31 个参数逐字沿用）；
- `SaveImage.filename_prefix` 改为 `Keyframes/Velina_i2i`，与 T2I 的 `Keyframes/Velina_480x832` 区分，天然不覆盖原图。

## 2. 单张真机验证（核心闸门）

### 2.1 输入

| 项 | 值 |
|---|---|
| 路径 | `D:\AI_Output\ComfyUI\Keyframes\Velina_480x832_00010_.png` |
| 尺寸 / 大小 | 480×832 / 592,602 B |
| SHA256 | `e8c0fc0f7bed7ba689fcebf9e11bb02117de17258e215c36c1b752272d4d040a` |
| 生成后校验 | SHA256 未变（输入图未被修改） |

参数来源：**从该 PNG 内嵌的 `prompt`（API 工作流）字段直接恢复**，非推测：

| 参数 | 值 |
|---|---|
| Checkpoint | `waiIllustriousSDXL_v170.safetensors` |
| 角色 LoRA | `Velina_ZZZ_Illustrious_v09.safetensors` @ 0.85 / 0.85 |
| 细节 LoRA | `add-detail-xl.safetensors` @ 0.6 / 0.6 |
| 正向 | `masterpiece, best quality, absurdres, 2.5d style, semi-realistic anime, 1girl, solo, long braid, amber eyes, hooded cloak, forest, morning mist` |
| 负向 | `lowres, bad anatomy, ... blurry, 3d render, flat color`（与 WF_A 默认一致） |
| 采样 | seed **520004** / steps **8** / cfg **5.5** / euler_ancestral / normal |
| denoise | **0.45**（本轮设定） |

### 2.2 执行（经 B2 队列）

| 项 | 值 |
|---|---|
| task_id | `a180287035954538b05a5aa89743a9b0` |
| prompt_id | `b03024f1-c659-4dff-8c6a-2b06270b3bb6` |
| 提交时间 | 1796215319.17（epoch） |
| 开始 → 结束 | 1796215319.41 → 1796215406.29，**86.9 s**（含冷载模） |
| 状态 | `succeeded` / 完成 |
| OOM | **无** |
| 显存峰值 | **7,573 MB used**（2 s 采样一次；提交前空闲 7,107 MB / 总 8,187 MB） |
| 输出 | `D:\AI_Output\ComfyUI\Keyframes\Velina_i2i_00001_.png` |
| 输出尺寸 / 大小 | 480×832 / 616,329 B |
| 输出 SHA256 | `444f02eeb83046ee3d3990879f177ffdbf28e2a500feae2be0cdeb0e58544a45` |

### 2.3 意外事件（必须记录）

为验证 `denoise` 边界钳制，我用 `denoise=9` 发了一次**预期应被拒绝**的请求，实际被钳制为 0.85 并**真实入队执行**，
产生第二个 GPU 任务（`1a80937180fb433aab35998171598d12`，36.8 s，输出 `Velina_i2i_00002_.png`）。

- 该任务提交时状态已为 `submitted`，`POST /api/tasks/{id}/cancel` 返回 `409 cancel_running_unsupported`，无法撤回。
- 副作用：**多跑了一张 0.85 的图**，超出「本轮一次 GPU 生成」的授权额度。
- 处置：保留文件未删除，**不作为验收证据**；本轮验收数据仍以 0.45 那张为准。
- 附带结论：`denoise` 钳制逻辑生效（9 → 0.85）。

## 3. 角色一致性

### 3.1 自动化技术检查

- 分辨率一致（480×832 → 480×832），无缩放；
- 构图未偏移（同 seed、同 latent 来源、denoise 0.45）；
- 输入文件 SHA256 前后一致，未被覆盖；
- 无 OOM、无 FaceDetailer 检测失败。

### 3.2 Agent 视觉观察（非最终结论）

| 特征 | 输入 `Velina_480x832_00010_` | 输出 `Velina_i2i_00001_` | 判断 |
|---|---|---|---|
| 发色 / 发型 | 深棕长发 + 单侧麻花辫 | 同 | 保持 |
| 瞳色 | 琥珀 / 金色 | 同 | 保持 |
| 脸型 / 五官 | 尖下巴、细长眼 | 同，眼型略更清晰 | 保持，细节更锐 |
| 服装 | 红色连帽斗篷 + 白边 + 米色系带长裙 | 同，胸前系带更清晰 | 保持 |
| 背景 / 光线 | 森林逆光、暖色调 | 同 | 保持 |
| 构图 | 半身居中偏右 | 同 | 保持 |

观察到的差异：面部与布料细节更"实"（FaceDetailer 重绘 + 0.45 重绘量），斗篷帽檐形状略更圆，
背景叶片对比略强。**未见五官崩坏、未见第二个人、未见明显身份漂移。**

### 3.3 用户最终确认

**待用户肉眼确认**。本报告不代替用户判断。

## 4. 前端接线

| 项 | 实现 |
|---|---|
| Img2Img 面板 | 关键帧卡片下方新增「图生图微调（Img2Img）」区块，含参考图槽 + denoise 滑块 + 开始改图 |
| Denoise 滑块 | `min=0.15` / `max=0.85` / `step=0.05` / `default=0.45`，实时显示数值（`0.45`） |
| 发送至改图 | 关键帧卡片悬停浮层新增按钮，点击带入参考图、切换预览、denoise 复位 0.45、滚动定位 |
| 提交 | `genI2I()` 复用上方 Checkpoint / LoRA / 强度 / 正负提示词 / 步数 / CFG / 种子，附 `denoise` |
| 入库 | 输出写 `Keyframes/`，任务完成时 `kind=keyframe` 触发 `loadKeyframes()` 自动刷新 |
| T2I 未受影响 | `btnA` 文案与 `genKeyframes()` 均未改动；参数区结构不变 |

验证方式（**无浏览器、无键鼠**）：把页面内联脚本原样载入 Node + DOM 桩执行，结果：

```
slider(HTML): min=0.15 max=0.85 step=0.05 value=0.45
cards: 11 | 发送至改图: 11 | sendToI2I 绑定: 11 | 起/终 仍在: 11/11
after sendToI2I: {ref:"Keyframes/Velina_480x832_00010_.png", img:"/media/...", dn:"0.45"}
submit: {"image_rel":"Keyframes/Velina_480x832_00010_.png", ... ,"denoise":0.55}
```

即滑块值原样进入请求体（测试用 0.55，实际默认 0.45）。

## 5. 产品验收（9 项）

| # | 项 | 结果 | 依据 |
|---|---|---|---|
| 1 | 原有 T2I 关键帧无回归 | **未实跑验证**（见下） | `/api/keyframe` 函数体、WF_A 文件、`btnA`/`genKeyframes` 均未改动（`git diff` 可证） |
| 2 | 画廊发送至改图正确带入参考图 | 通过 | 脚本执行：`S.ref` 与 `imgRef.src` 正确 |
| 3 | denoise 默认 0.45 | 通过 | HTML `value="0.45"`；`sendToI2I` 复位 0.45 |
| 4 | 提交内容与滑块一致 | 通过 | 脚本执行：滑块 0.55 → 请求体 `denoise:0.55` |
| 5 | 经 B2 Worker 串行执行 | 通过 | 任务状态流转 queued→submitted→succeeded，`/api/tasks` 可见；`prompt_id` 由队列写入 |
| 6 | 输出不覆盖输入 | 通过 | 输出 `Velina_i2i_00001_.png`，输入 SHA256 未变 |
| 7 | 结果进入画廊 | 通过 | `/api/keyframes` 由 10 → 12 张，含两张 i2i |
| 8 | GPU 无 OOM | 通过 | 峰值 7,573 MB / 8,187 MB，无 OOM 报错 |
| 9 | B2 内核无变化 | 通过 | 见第 6 节 |

**第 1 项说明**：为遵守「本轮一次 GPU 生成」的额度（且已因意外多跑一张），**未再实跑 T2I**。
T2I 非回归仅以「代码路径未改」为依据，属**代码级证据，不是运行级证据**，不得当作已实跑通过。

## 6. B2 队列内核保护证据

- 保护区间：`app.py`「P1-2 / B1 数据层常量」→ `@app.get("/api/meta")`。
- 改动前后 SHA256 均为 `5d78d10c8901fa0f539437650c7d1fd1d8193e8eee8b67d4a21df7678b707166`。
- `git diff -U0 app.py` 仅两处：`TPL_I2I` 常量、`gen_keyframe` 之后新增 56 行（`I2IReq` + `/api/img2img`）。
- 新接口只调用 `enqueue_task`，**没有**直接向 `/prompt` 提交，**没有**新建 Worker/队列。
- 未改：TaskStore、SQLite schema、execution_owner、状态机、worker/monitor/reconcile。

## 7. 未验证 / 已知限制

1. **真实浏览器界面点击**未做（按钮仅脚本级执行验证）。
2. **T2I 回归未实跑**（见第 5 节说明）。
3. `denoise` 0.15–0.85 的**效果曲线**未测：本轮只有 0.45（验收）与 0.85（意外）两张样本。
4. 角色一致性为 **Agent 单次视觉观察**，未经多 seed / 多次重复统计。
5. 竖图以外的尺寸（如 832×1216 或成片截图）未测。
6. 未做并发/连续多张压力测试。
7. `steps=8` 沿用原图参数（原图即 8 步）；若用户改用 28 步，耗时与观感会变化，未测。

## 8. 证据分级

| 结论 | 证据类型 | 强度 |
|---|---|---|
| 单张 I2I 能跑通、耗时、显存、无 OOM | 真实 GPU 任务 + `/api/tasks` 记录 + nvidia-smi 采样 | 强 |
| 参数从 API 到节点落地 | 模板 JSON + 任务 params_json（denoise 0.85 钳制可见） | 强 |
| 输出不覆盖输入、进画廊 | 文件 SHA256 + `/api/keyframes` | 强 |
| 路径安全（`../`、不存在、空值） | 真实 HTTP 400/404 | 强 |
| 前端滑块/带入/提交体 | 页面脚本 + DOM 桩 + HTML 源码 | 中（逻辑层） |
| T2I 无回归 | 代码未变（未实跑） | 弱（代码级） |
| 角色一致性 | Agent 视觉观察 | 中（主观，待用户确认） |

## 9. 复现

```bash
# 单张 I2I（经 B2 队列，会真实占用 GPU）
curl -X POST http://127.0.0.1:8090/api/img2img -H "Content-Type: application/json" -d '{
 "image_rel":"Keyframes/Velina_480x832_00010_.png",
 "checkpoint":"waiIllustriousSDXL_v170.safetensors",
 "lora":"Velina_ZZZ_Illustrious_v09.safetensors","strength":0.85,
 "seed":520004,"steps":8,"cfg":5.5,"denoise":0.45,
 "prompt":"masterpiece, best quality, absurdres, 2.5d style, semi-realistic anime, 1girl, solo, long braid, amber eyes, hooded cloak, forest, morning mist"}'
```
