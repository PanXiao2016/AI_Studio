# B4-UI 验收报告：Lanes & Grid 跑道表格工作台 + 工作流专属 Skill 提示词助手

| 项 | 值 |
|---|---|
| 阶段 | B4-UI |
| 状态 | **零 GPU 验收通过（157/157 项检查）**；真实浏览器点击与真实生成验收**未做**（任务书本轮禁止，见第 8 节） |
| 实施 Agent | 本地 Qoder（GPT-6 技术组长 / Gemini 架构总监治理体系不变） |
| 实施基线 | `main@ae1772116cfd808c3c3a9d213dd837e3d7c9eec5` |
| GPU | RTX 4060 8 GB（ComfyUI 0.44.2 @ 8188，**全程未重启、零提交**） |
| 验收日期 | 2026-12-02 |
| 真实图像/视频生成次数 | **0** |

## 1. 修改文件清单

| 文件 | 改动 | 性质 |
|---|---|---|
| `D:\AI_Studio\app.py` | **+559 / −0**（单一插入块，位于 `_QWEN_LOCK` 之后、`RevealReq` 之前） | 纯新增：`POST /api/prompt/assist` + 六套离线 Skill + 外部 LLM 可选通道 |
| `D:\AI_Studio\index.html` | +890 / −289 | 布局重构为 Lanes & Grid；全部既有控件 ID、处理函数与请求体语义保留（第 4/5 节证据） |
| `D:\AI_Studio\HANDOFF.md` | 追加 B4-UI 节 | 文档 |
| `D:\AI_Studio\B4-UI_ACCEPTANCE_REPORT.md` | 新建 | 本报告 |

**零改动**：七份工作流模板（SHA256 前后一致，见 6.3）、`desktop.py`、B2 队列内核、
既有六条生成路由、`.workbuddy-ai/`（未跟踪目录，原样保留）。

本地验证脚本（未跟踪、不入库，沿用 B4-2 dotfile 惯例）：
`.b4_ui_verify.py`（进程内 54 项）、`.b4_ui_http_verify.py`（运行期 41 项）、
`.b4_ui_fe_verify.js`（DOM 桩 62 项）、`.b4_ui_http_evidence.json`（完整响应与前后快照证据）。

## 2. 六条跑道映射清单（Lanes & Grid）

统一六列：`Workflow | Engine | Inputs | Params | Status | Output`，图像区与视频区共用同一
`grid-template-columns: 148px 190px minmax(320px,1.5fr) minmax(230px,1fr) 170px minmax(250px,1.1fr)`
（CSS 类 `.lane-grid`，全文唯一定义），纵向严格对齐；1440×920 窗口内横向滚动兜底（`min-width:1280px`）。

| # | 跑道 | 分区 | paradigm / kind | 生成 API（未改） | 模板/工作流（未改） | 关键 DOM ID |
|---|---|---|---|---|---|---|
| 1 | 关键帧抽卡 SDXL T2I | 图像 | keyframe / null | `POST /api/keyframe` | WF_A（wai v170 + Velina 0.85 + add-detail 0.6 + FaceDetailer） | preset, lora, strength, pos, neg, batchBox, steps(28), cfg(5.5), seedA, btnA |
| 2 | 角色重绘 SDXL Img2Img | 图像 | keyframe / i2i | `POST /api/img2img` | `templates/keyframe_i2i.json` | refSlot, imgRef, denoise(0.45, 0.15–0.85), dnVal, i2iPos, i2iNeg, i2iLora, i2iStrength, i2iSteps(8), i2iCfg, i2iSeed, btnI2I |
| 3 | 自然语言改图 Qwen Edit | 图像 | keyframe / qwen_edit | `POST /api/qwen_edit` | `templates/qwen21_instruction_edit/` | qwenPanel, qwenInstr, qwenNeg, qwenSteps(20), qwenCfg(2.5), qwenSeed, qwenSlot, btnQwen, qwenStage, qwenTask |
| 4 | Wan 高清循环 | 视频 | flf / i2v / t2v（跑道内页签） | `POST /api/video` | WF_B / `t2v_wan22.json` | tabBox, model, loopChk, slotStart/slotEnd, motion, wanNeg, seedB, btnB, t2vW/H/L, stage/bar/elapsed |
| 5 | H3 竖屏原声 | 视频 | h3 / ref2v（跑道内页签） | `POST /api/video` | `h3_i2v_audio.json` / `ref2v_h3.json` | h3Modes, h3Slot, h3Motion, h3Sound, h3Neg, h3W(576)/h3H(1024)/h3L(73), h3Seed, btnH3 |
| 6 | HYC 动作迁移 Animate | 视频 | animate（固定） | `POST /api/video` | `animate_wan2.json` | animSlot, driver, driveName, **cropWrap/cropX/cropVal/cropMax/cropPrev/cropMsg**, animMotion, animNeg, animSeed, btnAnim |

- 顶部常驻状态栏：项目名 + **B2 队列徽章/运行数/排队数（只读 `GET /api/tasks`，2.5s 轮询 + 既有 WS 即时推送，服务不可达时如实显示「不可达」，无伪造数据）** + 历史画廊快捷入口 + 打开输出目录。徽章点击仅平滑滚动定位活动跑道，不提交。
- 每条跑道 Status 列按 `kind/paradigm` 路由渲染各自任务（`laneOf`），互不污染；Output 列渲染各自产物（图片带接力按钮，视频带预览/配音/定位）。
- 历史画廊（kgrid 6 列 + vgrid 4 列）保留全部既有能力：起/终、发送至改图、发送至 Qwen 编辑、配音、定位、合成 60s 循环。
- **参数不强制统一**：Qwen 跑道无 denoise/checkpoint/lora/strength 输入（DOM 桩断言）；Animate 保留 crop_x 滑块与实时预览；Wan/H3 保留各自尺寸/帧数/声音字段。
- 一处明示的前端默认值变化：I2I 跑道独立后步数默认取 **API 默认 8**（B4-1 实测口径），不再继承 T2I 的 28；API 语义与默认值本身未改。

## 3. 提示词助手（POST /api/prompt/assist）

### 3.1 架构与隔离

- 纯文本处理：不加载图像模型、不访问 ComfyUI、**不调用 enqueue_task**（进程内 monkeypatch 熔断测试证明）。
- 白名单校验顺序：workflow_type 枚举 → user_input 非空/≤2000 字符 → provider 枚举 → edit_scope（仅 sdxl_i2i，local/global）→ ref_image 走既有 `_qwen_input_image` 安全路径校验（穿越/绝对路径 400、不存在 404），全部先于任何组装。
- 响应结构：`{workflow_type, provider, positive_prompt, negative_prompt, edit_instruction, video_prompt, audio_prompt, fallback, notes, ref_image, edit_scope(i2i)}`；不适用字段为 null。
- 六套 Skill：A Danbooru 标签（触发词仅来自真实 `/api/presets` 配置且用户点名，未点名不编造）；B 重绘 local/global（notes 明示「不是像素级遮罩 Inpainting、不会修改 denoise」）；C Qwen 中文四段式（目标/效果/保留「人物身份、发型、服装、整体画风与画面构图」/无关约束）；D Wan 无缝循环（首尾一致/seamless/默认锁定镜头）；E H3 竖屏+原声（默认「无背景音乐，无旁白」，仅用户明确要求才加口型/配乐）；F Animate 外观-only（动作来自驱动视频，notes 明示不改 crop_x）。
- 离线引擎确定性：同输入两次响应全等（实测断言）。

### 3.2 外部 LLM 可选通道（本轮全部用桩验证，未触真实外网）

- OpenAI-compatible：仅 env（`AI_STUDIO_LLM_BASE_URL/API_KEY/MODEL`）配置存在才调用；源码无硬编码 Key；桩测试断言响应不含 Key、外发体**只含意图文本**（无 ref 路径、无图片）、带 20s 超时。
- Ollama：硬闸门 `AI_STUDIO_OLLAMA_CPU_ONLY=1` 才调用，请求体 `options.num_gpu=0`（桩断言）；未确认 CPU-only 一律不调用（实测返回 None）。
- 前置：`_assist_b2_idle()` 只读 exec_owner + 任务表；非空闲/读不到 → 外部不调用、离线接管并注明（桩断言 0 次外发）。
- 失败/未配置 → 离线兜底，`fallback=true` + notes 注明。**无外部 LLM ≠ 不可用**。

### 3.3 运行期实测（8090 新代码，真实 HTTP，UTF-8 字节体）

六类 workflow 全部 `provider:"offline"` 实测 **200**，必填字段齐全；`provider:"auto"`（外部未配置）→ 200 离线兜底。完整请求/响应存 `.b4_ui_http_evidence.json`。三个任务书指定示例：

**SDXL T2I**（输入「银发精灵少女 庭院微笑 柔光 半身」）：
```
positive_prompt: masterpiece, best quality, absurdres, 2.5d style, semi-realistic anime, 1girl, elf, pointy ears, silver hair, smile, gentle smile, garden, outdoors, upper body, portrait, soft lighting, detailed eyes, depth of field
negative_prompt: lowres, bad anatomy, bad hands, text, error, missing fingers, extra digit, fewer digits, cropped, worst quality, low quality, normal quality, jpeg artifacts, signature, watermark, username, blurry, 3d render, flat color
provider: offline / fallback: true
```

**Qwen Edit**（输入「把背景换成清晨柔光的户外庭院」，ref_image=Keyframes/Velina_480x832_00010_.png）：
```
edit_instruction: 将画面按以下意图修改：把背景换成清晨柔光的户外庭院。期望效果：修改自然、与原作光影和质感融合，不露出编辑痕迹。必须保留：人物身份、发型、服装、整体画风与画面构图尽可能完全一致。其他约束：不要改变与本次修改无关的任何细节，不要新增人物或物体，不要改变画面长宽比。
ref_image: Keyframes/Velina_480x832_00010_.png（只回显内部 rel，响应无绝对路径）
```

**H3 Audio**（输入「竖屏 雨中漫步 雨声 环境音 无背景音乐」）：
```
video_prompt: vertical 9:16 portrait framing, rain falling steadily, small splashes, locked static camera, consistent character identity and outfit, natural physical motion, no scene cuts, no extra characters
audio_prompt: 细密的雨声与轻微雨滴溅落声，无背景音乐，无旁白
```

### 3.4 本轮发现并修复的缺陷（新增代码内）

初版 H3 Skill 对「**无**背景音乐」中的「音乐」误命中音乐分支，反向添加配乐。已修复为
**显式否定优先**（复用既有 `NO_MUSIC_KEYS`），修复后实测输出如上；进程内 + HTTP 双层回归断言各新增 1 项。

### 3.5 前端联动（DOM 桩 62 项中的助手部分）

每跑道 Inputs 列：意图输入框 + 「✨ 生成提示词」+ 3 个本工作流快捷场景词 + 预览/应用/撤销。
实测断言：助手只调 `/api/prompt/assist`，**全程零生成请求**；目标字段为空 → 直接填充；非空 → 仅预览，显式「应用/替换」才覆盖，「撤销」恢复原文；助手失败不清空用户提示词/图片；i2i 的 edit_scope 只传给助手、不映射进生成参数；qwen/i2i 助手带 ref_image（内部 rel），其余工作流不带。

## 4. 跨跑道一键接力（DOM 桩实测）

- 图像跑道 Output 列 + 画廊图片卡片均含：`发送至改图`、`发送至 Qwen 编辑`（原有）+ **`→ H3 原声`、`→ Animate`、`→ Wan 循环`**（新增，仅图片）。
- `sendToVideo(lane, rel, url)`：复用各跑道**真实参考图槽**（H3/Animate 为独立 `h3Slot/animSlot`，Wan 为既有 `slotStart`），填槽 + 更新预览 + `scrollIntoView({behavior:"smooth"})` + toast 提示「未提交，请检查参数后手动生成」。
- 实测断言：三向接力各填各槽、**互不串槽**；接力/发送至改图/发送至 Qwen **均零生成请求**；画廊「起」「终」仍指向 Wan 首/尾帧（原语义）。
- 参考图接入方式核查：H3/Animate/Wan 的 `image_rel` 均走既有画廊 rel 约定（`LoadImageOutput "{rel} [output]"`），无伪造字段、无绕过校验；**无阻塞项**。

## 5. 原有生成链路保护（回归证据）

### 5.1 请求体语义（DOM 桩逐字段断言，13 项）

flf loop / flf transition / i2v / t2v / animate（内置驱动含 crop_x；手动驱动不含 crop_x）/ h3 / ref2v / qwen_edit / img2img / keyframe 的提交体字段、默认值、来源控件与原版一致；`S.busy` 全局防抖闸门拦截三类提交、`S.qwenBusy` 独立；`resetBtns` 恢复全部按钮文案。

### 5.2 运行期拒绝性参数测试（真实 HTTP，全部先于入队，零有效生成请求）

| 请求 | 结果 |
|---|---|
| `POST /api/keyframe {"steps":"abc"}` | 422（Pydantic 类型拒绝） |
| `POST /api/img2img {"image_rel":"../secret.png"}` | 400 |
| `POST /api/img2img` 不存在图 | 404 |
| `POST /api/qwen_edit` 混入 `denoise:0.45` | 400 `qwen_param_not_allowed` |
| `POST /api/video` animate 缺参考图 / h3 缺首帧 / flf 过渡缺尾帧 | 均 400 |
| assist 拒绝矩阵 8 组（非法 wf/空输入/超长/非法 provider/非法 scope/非 i2i 带 scope/ref 穿越/ref 不存在） | 400/404 |

### 5.3 零 GPU 组装（既有 dry/probe 能力，非生成）

`/api/video` dry=true 六范式（flf/i2v/t2v/h3/ref2v/animate）全部 200 `dry:true`；
`/api/qwen_edit/probe` 200，6 节点、6 有效角色（`input_image_upload` 为 B4-2 既有别名登记，值 null）。
animate dry 用上传驱动名且不带 crop_x → 无文件拷贝、无探测副作用。

### 5.4 B2 内核与源码审计（对基线 ae17721，换行规范化后字节级比对）

| 对象 | 结论 |
|---|---|
| B2 内核段（`P1-2 / B2：持久化队列` → `@app.get("/api/meta")`，840 行） | **字节级一致**，SHA256 `e98f3cd2b7c15b8f90f8af595d408023c6a15499e5db8b3446f732235e370e1b` |
| TaskStore / enqueue_task / _worker_once / worker_loop / finish_task / cancel_task / recover_tasks | **逐字一致** |
| gen_keyframe / gen_img2img / build_h3_prompt / safe_resolve / image_node / driver_preview | **逐字一致** |
| `enqueue_task` 调用点 | 8 处，与基线相同（1517/1573/1698/1722/1743/1786/2252/2850，末位为既有 dub 路由随行号平移） |
| 真实 `/prompt` 提交点 | 仍**仅 1 处**（Worker 内 `http_json("/prompt", …)`） |
| `threading.Thread` | 4 == 4，未新增 Worker/队列/生成通道 |
| assist 新增段 | 0 处 enqueue_task 调用、0 处 /prompt 提交、0 处 STORE 写操作 |
| app.py diff | **+559 / −0，单一插入块**（既有行零改动） |

### 5.5 Animate crop_x 专项证据

- 滑块/预览 DOM 全套保留（cropWrap/cropX/cropVal/cropMax/cropPrev/cropMsg），初始隐藏。
- DOM 桩实测：选 1080×1920 内置驱动 → 滑块展开 max=568、默认 284；预览请求 `/api/driver-preview?name=…&crop_x=284`；拖动至 100 → **140ms 防抖**后请求 `crop_x=100`（AbortController 逻辑原样保留）。
- 提交体：内置驱动带 `crop_x`（实测 100 落位）；手动上传驱动不带 crop_x（原语义）。
- 助手 animate Skill notes 明示「不改变 crop_x 等任何 Animate 工作流参数」。
- `/api/driver-preview` 路由与 `driver_preview` 函数逐字未改（5.4）。

## 6. 零 GPU / 零自动化 / 持久化零变化证据

### 6.1 生成与入队

真实图像/视频生成 **0** 次；`enqueue_task` 新增调用 **0**；ComfyUI `/prompt` 新增提交 **0**；
ComfyUI `/history` 前后均 **3 条**（B4-1/B4-2 历史），`/queue` 前后均 **0/0**；ComfyUI **未重启**。

### 6.2 无输入自动化

全程未模拟鼠标/键盘、未开浏览器、未抢占桌面焦点；前端验证为 Node + DOM 桩执行真实页面脚本；
8090 以无窗口 uvicorn 后台进程运行（desktop.py 未改动，后续桌面启动会自动附着复用）。

### 6.3 前后快照（HTTP 验收首尾，全部一致）

- B2 任务列表：**9 条逐字节一致**（8 succeeded / 1 canceled，0 活动）。
- `data/studio.db` 36864 B / `-wal` 1396712 B / `-shm` 32768 B：大小与 mtime **完全不变**。
- 七份工作流模板 SHA256 **全部不变**（含 qwen21 两份、keyframe_i2i、animate_wan2、h3_i2v_audio、t2v_wan22、ref2v_h3）。
- 画廊：关键帧 **13**、成片 **11**，数量不变。
- `.workbuddy-ai/` 原样保留（未跟踪，不入库）。

### 6.4 服务重启记录（任务书授权：B2 无执行任务时方可重启 8090）

两次重启前均只读确认 B2 0 活动任务、ComfyUI 0/0：① 旧代码 PID 28752 → 新代码；② 修复 H3 否定语义后重载。除 8090 外未动任何服务。

## 7. 验收检查汇总

| 套件 | 方式 | 结果 |
|---|---|---|
| `.b4_ui_verify.py` | 进程内（import 不触发 startup，Worker 不启动；外部 LLM 全 monkeypatch） | **54/54** |
| `.b4_ui_http_verify.py` | 真实 HTTP（Python 直发 UTF-8 字节体，规避 shell 转码） | **41/41** |
| `.b4_ui_fe_verify.js` | Node + DOM 桩执行 index.html 内联脚本（fetch 记录桩） | **62/62** |
| `node --check` 内联 JS | 语法 | 通过 |
| `py_compile app.py` | 语法 | 通过 |
| Git 审计 | 5.4 节 | 全部干净 |

## 8. 未验证 / 已知限制（不得视为通过）

1. **未做真实浏览器点击验收**：布局对齐、滚动、toast、悬停按钮等仅经 DOM 桩与静态结构断言；1440×920 实际渲染效果需人工打开桌面窗口确认。
2. **未做任何真实生成验收**：六条链路的运行级回归仅覆盖「拒绝性参数 + dry/probe 组装 + 源码逐字一致」；SDXL/Wan/H3/Animate/Qwen 的实际出图出片能力沿用 B4-1/B4-2 历史实测，本轮未重跑。
3. **外部 LLM 通道未对真实服务实测**：OpenAI-compatible/Ollama 仅以桩验证闸门、载荷与回退；真实服务连通性、时延与输出质量未验证（本轮禁止外网依赖与安装）。
4. ~~I2I 跑道前端步数默认改为 API 默认 8（原前端继承 T2I 的 28）~~ **已作废**：B4-UI-R1 核验确认该变化属未经授权的请求行为变化，已将 `#i2iSteps` 恢复为 **28**（详见 §10）；后端 `I2IReq.steps=8` 保持不变。
5. 视频跑道负向提示词由原「共享 SDXL 负向框」改为各跑道独立框（初始值同为 DEFAULT_NEG）；提交字段与默认语义不变，但用户改 T2I 负向不再联动视频跑道（符合任务书「不强制统一参数」方向，如需联动另行授权）。
6. 离线 Skill 为确定性关键词模板，未命中词回退默认基线，**不是**语义理解引擎；复杂意图建议人工润色后再应用。
7. 验证脚本与证据 JSON 为本地未跟踪 dotfile（沿用 B4-2 惯例不入库）；如需长期归档另行授权。

## 9. 复现

```bash
cd /d/AI_Studio
./.venv/Scripts/python.exe .b4_ui_verify.py        # 进程内 54 项（零网络零 GPU）
./.venv/Scripts/python.exe .b4_ui_http_verify.py   # 运行期 41 项（需 8090 运行；零入队）
node .b4_ui_fe_verify.js                           # DOM 桩 62 项（零浏览器）
# 手工体验：POST http://127.0.0.1:8090/api/prompt/assist
#   {"workflow_type":"qwen_edit","user_input":"把背景换成清晨庭院","provider":"offline"}
```
---

## 10. B4-UI-R1：前端默认请求行为差异核验与修正（2026-12-03）

### 10.1 Img2Img 默认 steps

| 版本 / 状态 | `#i2iSteps` 或等价控件默认值 | `genI2I()` 读取来源 | 实际 payload |
|---|---|---|---|
| `ae1772116cfd808c3c3a9d213dd837e3d7c9eec5`（基线） | `#steps` = **28**（`index.html:81`） | `+$("steps").value`（`index.html:664`） | `steps: 28` |
| `bf4251b672df1a1884004b0bb0ddba3c2b2c4f90`（当前正式 Commit） | 独立 `#i2iSteps` = **8**（`index.html:225`） | `+$("i2iSteps").value`（`index.html:1092`） | `steps: 8` |
| 本轮工作区（Qoder 中断前已改，尚未提交） | `#i2iSteps` = **28** | `+$("i2iSteps").value`（未改） | `steps: 28` |

- **确认结果**：`index.html:225` 的 `value` 已为 28；`genI2I()` 仍从 `i2iSteps` 读取；请求 JSON 显式携带数值型
  `steps: +$("i2iSteps").value`，用户不操作时即 `steps: 28`。
- **后端**：`I2IReq.steps: int = 8`（`app.py:1532`）在 `ae17721` 与 `bf4251b` 中完全相同，本轮**保持不变**；
  正常前端请求显式传 steps，不会走该缺省值。`app.py:1569` 将 `req.steps` 原样写入 KSampler。
- **本轮动作**：仅保留工作区已有的一行前端默认值修正，未新增、未回退其他字段，未修改 `app.py`。
- **判定**：默认请求行为恢复到基线 28。

### 10.2 视频负向提示词（保持原状）

| Workflow | 字段名 | 默认值 | 用户留空时 | 后端处理 |
|---|---|---|---|---|
| Wan Loop | `negative` | `DEFAULT_NEG` | 发送空字符串 `""` | `VideoReq.negative = DEFAULT_NEG`（`app.py:1636`）；WF_B node12 注入（`app.py:1762`） |
| H3 Audio | `negative` | `DEFAULT_NEG` | 发送空字符串 `""` | 同上请求模型；**现有 H3 工作流不注入该字段**（`app.py:1713` 仅用 prompt+sound），前后版本一致 |
| Animate | `negative` | `DEFAULT_NEG` | 发送空字符串 `""` | 同上请求模型；注入 `api["7"]["inputs"]["text"]`（`app.py:1689`） |

- 控件 ID 由共享 `#neg` 拆为 `#wanNeg` / `#h3Neg` / `#animNeg`（`index.html:387/471/557`），
  boot 均填 `DEFAULT_NEG`（`index.html:728-730`）；这**仅属 UI 结构变化**，不改变 payload 字段名、空值形态与后端行为。
- 字段省略、空字符串与 null 是三种不同行为：两版实际均为**显式发送空字符串**，不是省略也不是 null。
- **本轮未修改任何视频业务代码**。

### 10.3 测试范围与边界

- 只进行了 Git Diff 与源码静态比对；**未重跑 B4-UI 的 157 项测试**。
- **未做浏览器实测**、**未做 GPU 生成**、**未重启服务**、**未调用 enqueue_task 或 `/prompt`**。
- 未修改 `app.py`、B2 队列内核、任何工作流模板；未暂存或提交五个 `.b4_ui_*` 未跟踪文件；`.workbuddy-ai/` 保留。
