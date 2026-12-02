# B3-3 验收报告：成片画廊一键 60 秒循环合成

| 项 | 值 |
|---|---|
| 阶段 | B3-3 |
| 状态 | **通过**（真实 HTTP + FFmpeg 实测完成，已提交） |
| Commit | `512ecb20902257c164945a1de87f47fcfe948c5c` |
| 提交时间 | 2026-12-02 19:16:43 +0800 |
| 提交说明 | `feat(b3-3): add one-click 60s seamless loop export in gallery` |
| 父提交 | `6a390b79e3333bc186d0570f8623629603ea8a76`（B3-2） |
| 改动文件 | `app.py`（+184/−0）、`index.html`（+24/−6）、`HANDOFF.md`（+36/−32） |
| 验收日期 | 2026-12-02 |
| 验收方式 | 真实 HTTP 请求 + 产物 ffprobe 复核 + FFmpeg 全解码检查 + 前端脚本执行；**未做真实界面点击验收** |

> 证据分级见第 12 节。标注「前端脚本测试」的结论均非真实浏览器界面验收。

## 1. 功能目标与接口

在成片画廊的每条视频卡片下增加「合成 60s 循环」按钮，一键把短片合成为约 60 秒的无缝循环长片，
输出到与原片同目录，不覆盖、不改动原片。

### 1.1 `POST /api/gallery/loop60`

请求体：`{"filename": "example.mp4"}`（字段名 `filename`，只接受文件名，不接受路径）
成功响应（200）：

```json
{"ok":true,"source":"…","output":"…_60s_loop.mp4","path":"D:\\AI_Output\\ComfyUI\\…",
 "width":576,"height":1024,"fps":"24/1","src_frames":73,"loop_frames":72,"loops":20,
 "duration":60.0,"has_audio":true,"audio_duration":60.0,"size":19405139,"elapsed":9.23}
```

错误码：`400` 路径非法/尺寸或帧率无法读取/无法凑到 58–62 秒；`404` 文件不存在；
`409` 目标已存在或同一视频正在合成；`500` FFmpeg 失败或输出校验失败；`504` 合成超时（>1800 s）。

### 1.2 前端

`loadVideos()` 渲染的每张卡片新增按钮「合成 60s 循环」→ `loop60(btn, name)`：
按钮禁用 + 文案「正在合成…」→ POST → 成功后 `loadVideos()` 刷新并提示「已生成 60.0 秒循环片：<文件名>」；
失败提示具体错误并恢复按钮。仅当前卡片进入处理中状态，不阻塞画廊其他卡片。

## 2. 文件路径安全机制

- 入口统一走项目既有 `safe_resolve(OUT_ROOT, filename, exts=(".mp4",))`，`OUT_ROOT = D:\AI_Output\ComfyUI`。
- 拒绝：空字节、首尾空白、绝对路径、盘符相对路径（`C:foo`）、任何 `..` 分量。
- `resolve()` 后必须仍在 `OUT_ROOT` 之内（`Path.is_relative_to`，非字符串前缀判断）。
- 必须存在且为普通文件，扩展名限 `.mp4`。
- 输出路径由源文件名派生（`<stem>_60s_loop.mp4`），**不接受调用方指定输出路径**，因此不会写出目录之外。
- 目标已存在直接 `409`，不覆盖任何既有文件；源文件全程只读。

实测（真实 HTTP）：

| 请求 filename | HTTP | 返回 |
|---|---|---|
| `../H3_I2V_Audio_00002-audio.mp4` | 400 | 路径不允许包含上级引用 |
| `D:\AI_Output\ComfyUI\H3_I2V_Audio_00002-audio.mp4` | 400 | 只接受相对路径 |
| `nope.mp4` | 404 | 文件不存在 |
| 已存在产物的源名（重复提交） | 409 | 目标文件已存在，不覆盖 |

## 3. ffprobe 元数据提取

`probe_video_detail()` 使用项目既有 ffprobe（无新增依赖）：

- 视频：`-select_streams v:0 -count_frames -show_entries stream=width,height,r_frame_rate,avg_frame_rate,nb_read_frames,duration`
  - 帧数取 **`nb_read_frames`（实际解码计数）**，不用「时长×帧率」推算。
  - 帧率用 `Fraction("30000/1001")` 解析分数形式，不当作 30 fps。
  - 优先 `avg_frame_rate`，无效时回退 `r_frame_rate`；两者都读不到 → `400 无法读取帧率`，不猜循环次数。
- 音频：`-select_streams a:0 -show_entries stream=codec_name,sample_rate,channels,duration`，无音轨则返回 `None`。

## 4. 有效帧序列与循环次数计算

1. `N` = 实测总帧数；`valid = N − 1`（每轮有效帧数）。
2. `per_loop = valid / fps`（每轮有效时长，秒）。
3. `loops = max(1, round(60 / per_loop))`；若 `loops × per_loop < 58` 则 +1，若 `> 62` 则 −1。
4. 若修正后仍不在 58–62 秒内 → `400`，不输出超范围结果。

两例实测：

| 源片 | N | fps | valid | per_loop | loops | 理论总长 | 实测输出 |
|---|---|---|---|---|---|---|---|
| H3_I2V_Audio_00002-audio | 73 | 24 | 72 | 3.000 s | 20 | 60.000 s | 60.000 s / 1440 帧 |
| wa2_test_00002 | 33 | 16 | 32 | 2.000 s | 30 | 60.000 s | 60.000 s / 960 帧 |

输出帧数 = `loops × valid` 精确成立（1440 = 20×72；960 = 30×32），可作为「每轮确实只取 N−1 帧」的证据。

## 5. 每轮末尾冗余帧的处理

不是「整片拼完再裁最后一帧」，而是**在帧序列层面每轮都丢末帧**：

```
-stream_loop <loops-1> -i <src>
[0:v]select=not(eq(mod(n,N),N-1)),setpts=N/(<fps_num>/<fps_den>*TB)[v]
```

输入被解复用器循环 `loops` 次，总帧 `loops×N`；`select` 丢弃所有满足 `n mod N = N-1` 的帧，
即**每一轮的最后一帧**，剩 `loops×(N-1)` 帧；`setpts` 重排为恒定帧率时间戳，再用 `-r <fps>` 输出。

因此循环接缝处不会出现「上一轮末帧 = 下一轮首帧」的重复帧，也不存在只裁最终片尾、轮内仍冗余的问题。

## 6. 视频编码参数

```
-c:v libx264 -crf 18 -pix_fmt yuv420p -r <源帧率> -movflags +faststart
```

- 保持源宽高，**不做任何 scale**（实测输出 576×1024、464×816 与源一致）。
- 全程 CPU（libx264），未使用 NVENC / GPU。
- 先写 `<目标名>.part`（`-f mp4` 显式指定容器），ffprobe 复核通过后 `os.replace` 原子替换为正式文件名；
  任何异常/超时都会删除 `.part`，不会留下看似完整的半成品。

## 7. 音频循环与同步

源片有音轨时使用**第二个输入**（同一文件、不循环），对音频单独做精确切片与重复：

```
[1:a]atrim=0:<per_loop>,apad=whole_dur=<per_loop>,asetpts=N/SR/TB,aloop=loop=<loops-1>:size=<samples>[a]
```

- `samples = round(per_loop × sample_rate)`，`aloop` 按**采样点**重复，不做整段 `-stream_loop`，
  因此每轮音频长度严格等于视频每轮时长，**不存在逐轮累积漂移**。
- `apad` 保证源音频短于 `per_loop` 时也补足样本数，避免 `aloop` 长度不足。
- 输出 `-c:a aac -b:a 192k`，并加 `-shortest` 防止音视频长度不一致。
- 无音轨时不加 `-map [a]`，**不生成空音轨**。

实测：源 AAC 3.040 s / 32 kHz / 2ch → 输出 AAC 60.000 s / 32 kHz / 2ch，与视频 60.000 s 完全等长。

## 8. 真实 HTTP 测试数据

### 8.1 主用例（带音轨）

```
POST /api/gallery/loop60  {"filename":"H3_I2V_Audio_00002-audio.mp4"}
HTTP 200   端到端 total=12.83 s   服务端 elapsed=9.23 s
```

- 源片：`D:\AI_Output\ComfyUI\H3_I2V_Audio_00002-audio.mp4`
  - 961,687 B / SHA256 `2d263e8084c6cd4547d8acda381cf3adcdf3aad6470d555ba51696ec6f9fe985`
  - h264 / 576×1024 / 24 fps / 73 帧 / 3.041667 s / AAC 32 kHz 2ch 3.040 s
- 输出：`D:\AI_Output\ComfyUI\H3_I2V_Audio_00002-audio_60s_loop.mp4`
  - 19,405,139 B（18.51 MiB）/ SHA256 `d0accb0a5ec3a7af403076b5f3cf3cb4e0acae0cd0dc54d8a2f6e2b1e334d392`
  - h264 / 576×1024 / 24 fps（24/1）/ **1440 帧** / **60.000000 s**
  - AAC / 32 kHz / 2ch / **60.000000 s**（ffprobe 音频包计数 1875）
- 参数：`src_frames=73`、`loop_frames=72`、`loops=20`、`has_audio=true`、`audio_duration=60.0`

### 8.2 次用例（无音轨分支）

```
POST /api/gallery/loop60  {"filename":"wa2_test_00002.mp4"}
HTTP 200   服务端 elapsed=5.09 s
```

- 源片：`D:\AI_Output\ComfyUI\wa2_test_00002.mp4`
  - 1,471,362 B / SHA256 `4f69a41a2f4fb25bf63586f0f3fbcd2849134d54818015a16e5f78715d2eb7fe`
  - h264 / 464×816 / 16 fps / 33 帧 / 2.0625 s / **无音轨**
- 输出：`D:\AI_Output\ComfyUI\wa2_test_00002_60s_loop.mp4`
  - 16,215,269 B（15.46 MiB）/ SHA256 `eb511bbc7c6450906e37a3a9ecee1dc4569bba484bb1f085e383fe3183d6e82c`
  - h264 / 464×816 / 16 fps（16/1）/ **960 帧** / **60.000000 s** / **仅视频流，无音轨**

### 8.3 并发保护（同一视频两路并发提交）

```
A → HTTP 200  {"ok":true,"output":"wa2_test_00002_60s_loop.mp4","elapsed":5.09}
B → HTTP 409  {"detail":"该视频正在合成中: wa2_test_00002.mp4"}
```

实现为模块级 `_LOOP60_ACTIVE` 字典 + `threading.Lock`，进入时登记、`finally` 释放；
重复提交在真正启动 FFmpeg 之前即被拒绝，不会产生两个并发编码进程。

## 9. FFmpeg 解码完整性检查

```
ffmpeg -v error -i "D:\AI_Output\ComfyUI\H3_I2V_Audio_00002-audio_60s_loop.mp4" -f null -
→ 无任何错误输出，exit 0
ffmpeg -v error -i "D:\AI_Output\ComfyUI\wa2_test_00002_60s_loop.mp4" -f null -
→ 无任何错误输出，exit 0
```

两个产物均可完整解码到片尾，无损坏帧、无时间戳错乱报错。

## 10. 源文件未被修改的证明

| 文件 | 验收时 SHA256 | 与生成前记录 |
|---|---|---|
| H3_I2V_Audio_00002-audio.mp4 | `2d263e80…6f9fe985` | **一致**（生成前后同值，mtime 仍为 2026-12-01 20:10:09） |
| wa2_test_00002.mp4 | `4f69a41a…5d2eb7fe` | 未被写入（mtime 仍为 2026-12-01 20:15:27） |

实现上源文件只作为 ffmpeg 输入（`-i`），输出名由 `_60s_loop` 后缀区分，不存在覆盖路径。

## 11. B2 队列内核保护证据

- 保护区间：`app.py` 中「P1-2 / B1 数据层常量」至 `@app.get("/api/meta")`。
- 该区间 SHA256 在 B3-3 前后均为：`5d78d10c8901fa0f539437650c7d1fd1d8193e8eee8b67d4a21df7678b707166`
- `git show --numstat 512ecb2`：`app.py` 为 **+184/−0**，即纯新增，无一行删除或改写既有逻辑。
- 新增代码全部位于 `_DRV = {...}` 之后，为独立的 `LOOP60_*` 常量、`Loop60Req`、`probe_video_detail()`、`gallery_loop60()`。
- 未触碰：`enqueue_task`、`TaskStore`、`execution_owner`、worker/monitor/reconcile 线程、SQLite schema、`/api/tasks` 系列。

## 12. 证据分级

| 结论 | 证据类型 | 强度 |
|---|---|---|
| 输出时长/帧数/分辨率/音轨 | 真实 HTTP 响应 + 产物 ffprobe | 强 |
| 循环次数、每轮丢末帧 | 帧数恒等式 1440=20×72、960=30×32 + 源码滤镜 | 强（间接） |
| 音视频等长、无漂移 | 产物音视频流时长均 60.000000 s | 强 |
| 路径安全、409 冲突、并发互斥 | 真实 HTTP | 强 |
| 解码完整性 | 本地 FFmpeg 全解码 | 强 |
| 画廊按钮渲染与请求体 | 前端脚本 + DOM 桩执行 | 中（逻辑层） |
| 点击按钮的真实界面表现 | **未验证** | — |

## 13. 性能与未覆盖场景

实测编码耗时（CPU，libx264 crf18）：

| 源 | 输出规格 | 服务端耗时 | 端到端 |
|---|---|---|---|
| 576×1024 / 24fps / 73 帧 | 60.000 s / 1440 帧 | 9.23 s | 12.83 s |
| 464×816 / 16fps / 33 帧 | 60.000 s / 960 帧 | 5.09 s | — |

未覆盖 / 未验证：

1. **分数帧率源片**（如 30000/1001）：代码用 `Fraction` 解析，但本轮无此素材，**未经实测**。
2. **超长源片（>30 s）与 4K 源**：未测，编码耗时与内存占用未知。
3. **逐帧接缝像素比对**：未做；仅以帧数恒等式与音频等长证明每轮丢末帧且无漂移。
4. **真实界面点击**：未做，按钮仅脚本级执行验证。
5. **超时/磁盘写满等异常路径**：代码有 1800 s 超时与 `.part` 清理，但未做故障注入实测。
6. 测试过程中的一次误操作：把已生成的 `_60s_loop.mp4` 再次作为输入循环，产出
   `H3_I2V_Audio_00002-audio_60s_loop_60s_loop.mp4`（59.958 s，loops=1），确认功能正常后**已删除**，
   不属于交付产物。

## 14. 交付产物清单

| 用途 | 路径 | 大小 |
|---|---|---|
| 主验收产物（带音轨） | `D:\AI_Output\ComfyUI\H3_I2V_Audio_00002-audio_60s_loop.mp4` | 19,405,139 B |
| 次验收产物（无音轨分支） | `D:\AI_Output\ComfyUI\wa2_test_00002_60s_loop.mp4` | 16,215,269 B |
| 主用例源片（只读） | `D:\AI_Output\ComfyUI\H3_I2V_Audio_00002-audio.mp4` | 961,687 B |
| 次用例源片（只读） | `D:\AI_Output\ComfyUI\wa2_test_00002.mp4` | 1,471,362 B |

## 15. 复现步骤

```bash
# 1) 触发合成（真实 HTTP）
curl -s -X POST http://127.0.0.1:8090/api/gallery/loop60 \
  -H "Content-Type: application/json" -d '{"filename":"H3_I2V_Audio_00002-audio.mp4"}'

# 2) 产物参数（帧数用 -count_frames 实测）
ffprobe -v error -count_frames -show_entries \
  stream=codec_type,width,height,r_frame_rate,nb_read_frames,duration,sample_rate,channels \
  -of default=nw=1 "D:\AI_Output\ComfyUI\H3_I2V_Audio_00002-audio_60s_loop.mp4"

# 3) 解码完整性
ffmpeg -v error -i "D:\AI_Output\ComfyUI\H3_I2V_Audio_00002-audio_60s_loop.mp4" -f null -

# 4) 路径安全
curl -s -X POST http://127.0.0.1:8090/api/gallery/loop60 \
  -H "Content-Type: application/json" -d '{"filename":"../H3_I2V_Audio_00002-audio.mp4"}'
```

注意：`_60s_loop.mp4` 已存在时接口返回 409，复现前需先重命名或删除旧产物（本轮不自动清理）。
