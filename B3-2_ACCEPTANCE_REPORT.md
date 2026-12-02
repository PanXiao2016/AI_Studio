# B3-2 验收报告：Animate 驱动视频水平取景（crop_x）滑块与预览

| 项 | 值 |
|---|---|
| 阶段 | B3-2 |
| 状态 | **通过**（功能验收完成，已提交） |
| Commit | `6a390b79e3333bc186d0570f8623629603ea8a76` |
| 提交时间 | 2026-12-02 19:12:38 +0800 |
| 提交说明 | `feat(b3-2): add horizontal crop_x slider and preview for Animate drivers` |
| 基线 | `ffe33564534d4c43f3eb487a3e71abe01445eb34`（B3-1） |
| 改动文件 | `app.py`（+56/−5）、`index.html`（+76/−2），合计 +132/−7 |
| 验收日期 | 2026-12-02 |
| 验收方式 | 真实 HTTP 请求 + 本地 FFmpeg 字节级复核 + 前端脚本执行；**未做真实界面点击验收** |

> 证据分级见本文第 10 节。凡标注「前端脚本测试」的结论，均**不是**真实浏览器界面验收。

## 1. 功能目标与实现范围

用户在「动作迁移（Animate）」标签页选择 HYC 驱动视频后，用水平滑块调整人物在 512×896 裁切框中的水平位置；
调整结果经后端 FFmpeg 真实裁切预览确认，并在提交 Animate 任务时把 `crop_x` 传入工作流，替换原本固定居中的水平坐标。

实现范围（仅此四处，均在 Animate 专属路径上）：

1. `GET /api/drivers` 追加 `width` / `height` / `default_crop_x` / `crop_ok`（原有字段全部保留）。
2. `POST /api/video` 的 `crop_x` 由「固定 0」改为「可选 `int | None`」，缺省沿用居中，传入则按真实宽度钳制。
3. 新增 `GET /api/driver-preview`，返回真实 512×896 裁切 JPEG（内存直出）。
4. `index.html`：动作迁移页新增滑块 + 预览图，提交时携带 `crop_x`。

未改动：`templates/animate_wan2.json`、裁切窗口 512×896、纵向居中逻辑、输出尺寸 464×816、模型配置、
其他范式工作流、`desktop.py`、SQLite 结构。

## 2. 测试素材与元数据（真实文件）

- 完整路径：`D:\Downloads\HYC\V001_G1_性交.mp4`
- 大小：2,453,001 字节
- 编码：h264 / 960×960 / 32 fps（32/1）/ 161 帧 / 5.031250 s
- 旋转元数据：无（ffprobe 未输出 rotation side data）
- 该文件为只读使用：未复制、未移动、未改名、未改写

`/api/drivers` 实测返回记录（86 条中的 960×960 两条）：

```json
{"name":"V001_G1_性交.mp4","dir":"D:\\Downloads\\HYC","size":2453001,"w":960,"h":960,
 "width":960,"height":960,"default_crop_x":224,"crop_ok":true,"crop":[224,32]}
```

- `width` = 960，`height` = 960，`default_crop_x` = 224 = ⌊(960−512)/2⌋
- 合法 `crop_x` 范围：**0 – 448**（= width − 512）
- 纵向 `crop_y` 恒为 ⌊(960−896)/2⌋ = **32**
- 全库 86 条驱动中 `crop_ok=true` 的为 62 条；尺寸不足者被标记为 `crop_ok=false`

## 3. 接口行为

### 3.1 `GET /api/drivers`
保留原有 `name/dir/size/w/h/crop`，只追加 4 个字段；结果缓存 30 秒（原有行为，未改）。
首次全量探测 86 条耗时约 4.4 s，命中缓存后约 8 ms（探测逻辑为原有 `probe_wh`，未新增依赖）。

### 3.2 `POST /api/video`（paradigm=`animate`）
- `crop_x` 缺省（不传 / null）→ 使用居中值（960 视频为 224），与旧行为一致。
- 传入 `crop_x` → 按驱动视频真实宽度钳制：`min(max(crop_x, 0), width − 512)`。
- 钳制后的值写入 `templates/animate_wan2.json` 节点 **16 `ImageCrop.x`**（`app.py` 中 `api["16"]["inputs"]["x"] = cx`）。
- 纵向 `y` 仍取居中；`width/height` 仍为 512/896；输出尺寸仍 464×816 / 33 帧。
- `dry=true` 时返回新增字段 `crop_node`（节点 16 的完整 inputs），用于追踪参数落地，不入队。

### 3.3 `GET /api/driver-preview?name=<文件名>&crop_x=<int>`
- `name` 只能命中 `DRIVER_DIRS` 内的既有文件（经 `safe_resolve`），**不接受任意路径**。
- 步骤：`probe_wh` 取真实宽高 → 尺寸不足返回 400 → 钳制 `crop_x` → `crop_y=(h−896)/2` →
  `ffmpeg -frames:v 1 -vf crop=512:896:crop_x:crop_y -f image2pipe -vcodec mjpeg -q:v 3 -` → 直接返回 JPEG 二进制。
- 不落盘、不建任务、不走 GPU、不做 scale。
- 响应头回传实际值：`X-Crop-X / X-Crop-Y / X-Crop-W / X-Crop-H / X-Crop-Ms`。

## 4. 真实 HTTP 实测：crop_x=100 与 340

请求方式：`curl -G "http://127.0.0.1:8090/api/driver-preview" --data-urlencode "name=V001_G1_性交.mp4" -d "crop_x=<X>" -o <out> -D <hdr>`

| 项目 | crop_x=100 | crop_x=340 |
|---|---|---|
| HTTP 状态 | 200 OK | 200 OK |
| `X-Crop-X`（实际采用） | 100 | 340 |
| `X-Crop-Y` | 32 | 32 |
| `X-Crop-W` / `X-Crop-H` | 512 / 896 | 512 / 896 |
| `X-Crop-Ms`（服务端 FFmpeg 耗时） | 94 ms | 94 ms |
| 端到端请求耗时（curl time_total） | **159 ms** | **153 ms** |
| 响应字节数 | 27,785 | 43,676 |
| 输出图片尺寸（ffprobe 实测） | 512×896 | 512×896 |
| SHA256 | `b62afe50a0215a41525ec05c2d26eeab6eab7414f40be46f3cde41f3601bc6ec` | `889c86a1109aa44df02c26775c79fd054a5dfb9713cbf13bbd4b9efb09ddb710` |
| 两张图是否不同 | 是（SHA256 不同） | — |

首次（进程冷启动）同参数请求耗时为 315 ms / 189 ms，`X-Crop-Ms` 为 217 / 120，均 < 500 ms 目标。
响应头原始记录保存在 `C:\Users\Administrator\AppData\Local\Temp\b3_2\h2_100.txt`、`h2_340.txt`。

产物文件（临时目录，未写入 Git 仓库）：
- `C:\Users\Administrator\AppData\Local\Temp\b3_2\prev_100.jpg`（27,785 B）
- `C:\Users\Administrator\AppData\Local\Temp\b3_2\prev_340.jpg`（43,676 B）

## 5. 本地 FFmpeg 复核：确认「无拉伸、坐标精确」

对同一源片用与接口完全相同的参数本地复现：
`ffmpeg -nostdin -v error -i <src> -frames:v 1 -vf "crop=512:896:<X>:32" -f image2pipe -vcodec mjpeg -q:v 3 -`

| 坐标 | 本地复现 SHA256 | 与接口返回 |
|---|---|---|
| x=100 | `b62afe50…f3601bc6ec` | **字节完全一致** |
| x=340 | `889c86a1…b09ddb710` | **字节完全一致** |
| x=0 | `be1d9710…608c85bf` | 与 `crop_x=-1` 的返回一致 |
| x=448 | `0fb7108d…bfc40ca5a4` | 与 `crop_x=999` 的返回一致 |

字节级一致说明：接口输出的就是「按指定坐标裁 512×896」的结果，没有缩放、没有重采样、没有二次压缩差异。

## 6. 边界钳制验证（真实 HTTP）

| 请求 crop_x | HTTP | `X-Crop-X` | 说明 |
|---|---|---|---|
| −1 | 200 | **0** | 下界钳制，未触发 FFmpeg 越界 |
| 999 | 200 | **448** | 上界钳制到 width−512 |
| 缺省 | — | 224 | dry run 证明节点 16 取居中 |

边界产物：`edge_-1.jpg`（21,657 B，`X-Crop-Ms` 398，端到端 477 ms）、`edge_999.jpg`（42,646 B，`X-Crop-Ms` 121，端到端 187 ms）。
两次均 200，无 FFmpeg 报错。

## 7. 参数落地验证（dry run，未入队、未调 GPU）

`POST /api/video`，`paradigm=animate`，`dry=true`，同一驱动视频：

| 请求 crop_x | 返回 `crop` | 返回 `crop_node`（节点 16） |
|---|---|---|
| 未传 | `[224, 32]` | `x=224, y=32, width=512, height=896` |
| 340 | `[340, 32]` | `x=340, y=32` |
| 999 | `[448, 32]` | `x=448, y=32` |
| −1 | `[0, 32]` | `x=0, y=32` |

即「API 参数 → 工作流节点 16」为同一个有效值，不存在「收参数但没应用」。

## 8. 异常处理实测

| 场景 | 结果 |
|---|---|
| 尺寸不足：1024×608 驱动 | `400`，`视频尺寸 1024×608 不足以裁切 512×896` |
| 不存在的文件名 `no_such.mp4` | `404`，`驱动素材不存在` |
| 路径穿越 `../../../../Windows/win.ini` | `404`，`驱动素材不存在` |
| 绝对路径 `C:\Windows\win.ini` | `404`，`驱动素材不存在` |

均未发生任意文件读取，未发生越界裁切。

## 9. 前端接线（脚本级验证，非真实界面）

`index.html` 动作迁移区块新增：滑块 `#cropX`、数值 `#cropVal`、上限标签 `#cropMax`、预览 `#cropPrev`、容器 `#cropWrap`。

- 显示条件：仅当所选驱动 `crop_ok=true` 且 `width ≥ 512`、`height ≥ 896` 时显示；否则隐藏（含上传 MP4 路径）。
- `min = 0`，`max = width − 512`（960 视频为 **448**），`step = 1`，初始值 = `default_crop_x`（**224**），显示为「224 px」。
- 拖动：`oninput` 立即更新数值 → **140 ms 防抖** → 请求 `/api/driver-preview`；新请求发出前 `AbortController.abort()` 取消上一个未完成请求。
- 预览绑定：响应 `blob` → `URL.createObjectURL` → `#cropPrev.src`，并把 `X-Crop-X` 写入 `dataset.cropX` 供核对。
- 提交：`genVideo()` 在 animate 分支中，当 `S.driverName` 存在且滑块容器可见时附加
  `body.crop_x = +$("cropX").value`；未选内嵌驱动（上传 MP4）时不附加。

验证方式：把页面内联脚本原样载入 Node，用 DOM 桩执行（**不启动浏览器、不模拟键鼠**）：

```
drivers cached = 86
after pickDriver: {"min":0,"max":448,"val":224,"txt":"224 px","maxTxt":448,"hidden":false}
default preview: {"src":"blob:stub","applied":"224","msgHidden":true}
after input value: 340 px
after debounce: {"applied":"340","src":"blob:stub"}
preview requests: crop_x=224, crop_x=340        ← 仅 2 次，防抖生效
submit bodies: {... "driver_name":"V001_G1_性交.mp4","width":464,"height":816,"length":33,"crop_x":340}
```

提交体为拦截记录，**未真正入队**，未产生 GPU 任务。

## 10. 证据分级

| 结论 | 证据类型 | 强度 |
|---|---|---|
| 裁切坐标、尺寸、无拉伸、边界钳制 | 真实 HTTP + 本地 FFmpeg 字节级比对 | 强 |
| `crop_x` 落到节点 16 | 真实 HTTP dry run 返回节点 inputs | 强 |
| 异常与路径安全 | 真实 HTTP | 强 |
| 滑块 min/max/默认/防抖/取消/提交体 | 前端脚本 + DOM 桩执行 | 中（逻辑层，非界面层） |
| 拖动滑块的视觉与手感、预览图观感 | **未验证** | — |
| 真实 Animate 生成后的构图效果 | **未验证**（本轮不提交耗时任务） | — |

## 11. B2 队列内核保护证据

- 保护区域定义：`app.py` 中「P1-2 / B1 数据层常量」至 `@app.get("/api/meta")`（B2 数据层、TaskStore、状态机、Worker、recovery 全在此区间）。
- 改动前后该区间 SHA256 均为：`5d78d10c8901fa0f539437650c7d1fd1d8193e8eee8b67d4a21df7678b707166`
- B3-2 提交 `git show --stat`：仅 `app.py`(+56/−5)、`index.html`(+76/−2)。
- `git diff` 触达位置仅为：`Response` 导入、`CROP_W/CROP_H` 常量、`VideoReq.crop_x`、`gen_video` 的 animate 分支、`drivers()`、新增 `driver_preview()`。
- 未修改：`desktop.py`、`HANDOFF.md`（B3-2 提交时）、SQLite schema、其他工作流模板。

## 12. 未完成 / 未验证（不得当作通过）

1. **未做真实浏览器界面测试**：滑块的拖动体验、预览刷新观感未经人工确认。
2. **未跑真实 Animate GPU 生成**：`crop_x` 对成片人物构图的实际效果未经肉眼验收（仅证明参数正确传入）。
3. **上传 MP4 路径**：前端按设计只对内嵌驱动素材显示滑块；上传视频即使传 `crop_x` 也只在后端做钳制，未做界面验证。
4. 未测非 960×960 的驱动（如 608×896、1920×1080）在界面上的滑块范围表现（后端逻辑通用，但未逐一实测）。
5. 原始详细记录（如逐条 curl 输出全文）未单独归档，本文表格数据来自当轮实测记录与保留的响应头文件。

## 13. 复现步骤

```bash
# 1) 驱动元数据
curl -s "http://127.0.0.1:8090/api/drivers" | python -c "import sys,json;[print(i) for i in json.load(sys.stdin) if i.get('width')==960]"

# 2) 预览（两次）
curl -s -G "http://127.0.0.1:8090/api/driver-preview" --data-urlencode "name=V001_G1_性交.mp4" -d "crop_x=100" -D - -o prev_100.jpg
curl -s -G "http://127.0.0.1:8090/api/driver-preview" --data-urlencode "name=V001_G1_性交.mp4" -d "crop_x=340" -D - -o prev_340.jpg

# 3) 本地同参数复核（应与上面 SHA256 一致）
ffmpeg -nostdin -v error -i "D:\Downloads\HYC\V001_G1_性交.mp4" -frames:v 1 \
  -vf "crop=512:896:100:32" -f image2pipe -vcodec mjpeg -q:v 3 - | sha256sum

# 4) 参数落地（dry run，不入队）
curl -s -X POST http://127.0.0.1:8090/api/video -H "Content-Type: application/json" \
  -d '{"paradigm":"animate","image_rel":"Keyframes/<任一关键帧>.png","driver_name":"V001_G1_性交.mp4","dry":true,"crop_x":340}'
```
