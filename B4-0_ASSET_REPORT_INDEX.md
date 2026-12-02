# B4-0 资产报告索引（历史资料路径补齐）

> 用途：B4-0 只读盘点所依赖的七份历史资料，在此登记**完整绝对路径**，供后续会话直接定位，
> 不必重新递归扫描模型目录。
> 建立时间：2026-12-02 20:4x（B4-1 执行期补齐）。本轮只做路径核对，未重新盘点资产。

根目录：`C:\Users\Administrator\Downloads\AI创作工作区\`

## 一、索引表

| # | 文件 | 完整绝对路径 | 存在 | 大小 / 修改时间 | 内容用途 | 对应本机资产或技术结论 |
|---|---|---|---|---|---|---|
| 1 | REF-AI能力与实战资产报告.md | `C:\Users\Administrator\Downloads\AI创作工作区\REF-AI能力与实战资产报告.md` | 是 | 40,707 B / 2026-12-01 18:50 | 全管线导航件：底模、LoRA 矩阵、8GB 实测基线、缺口与待裁决 | 底模/LoRA/节点的**主索引**；Wan2.2 各档耗时（640²=233.7s、800²=312s、1024²=1874s）来源 |
| 2 | 调研-IP-Adapter盘点-2026-10-21.md | `C:\Users\Administrator\Downloads\AI创作工作区\调研-IP-Adapter盘点-2026-10-21.md` | 是 | 4,456 B / 2026-10-21 08:44 | IP-Adapter 节点包、权重清单、与各底模兼容性、insightface 阻塞 | **已过期**：记录的 SDXL 权重（666/808 MB）与 clip_vision fp8 现已不在盘上；仅 SD1.5 两件残存 |
| 3 | MODEL-DOWNLOAD-NOTES.md | `C:\Users\Administrator\Downloads\AI创作工作区\tools\MODEL-DOWNLOAD-NOTES.md` | 是 | 3,615 B / 2026-10-18 03:59 | 下载记录与字节级校验（Qwen2.1 全套、Krea2 GGUF、IP-Adapter） | Qwen2.1 四件套的**精确字节数**来源（7,256,783,064 / 9,350,798,360 / 675,509,688 / 83,943,552） |
| 4 | REF-本地出图能力索引.md | `C:\Users\Administrator\Downloads\AI创作工作区\REF-本地出图能力索引.md` | 是 | 7,285 B / 2026-11-06 20:25 | qwen21 三线（turbo/base/base+LoRA）、17 个 CLI 注册 id、入口与 cfg 纪律 | qwen21 turbo 9 步 / cfg 1.0、base 20 步 / cfg 2.5、base+LoRA 40 步 / cfg 1.0 的口径来源 |
| 5 | ComfyUI工作流索引.md | `C:\Users\Administrator\Downloads\AI创作工作区\workflows\ComfyUI工作流索引.md` | 是 | 4,262 B / 2026-10-18 09:26 | ComfyUI 侧 23 个工作流（A-自建原版 / B-DSH跑通版）与关键参数 | `velina_t2i`、`sdxl_t2i`、`anima_base`、`wan22_i2v`、`mmaudio_v2a` 的接线与踩坑 |
| 6 | 02_manifest证据矩阵.md | `C:\Users\Administrator\Downloads\AI创作工作区\project\docs\lora_audit_20261105\02_manifest证据矩阵.md` | 是 | 12,331 B / 2026-11-05 11:49 | 40 张 PNG 的同图 A/B 台账（psha + seed 对齐），覆盖 edit/pussyV2/penisV01/thesealpacas/omni/detailer/consistency | LoRA 有效性**唯一实测证据**；Anime2Real、AnyAngle 为零样本 |
| 7 | HANDOFF-anima-base-i2i.md | `C:\Users\Administrator\Downloads\AI创作工作区\HANDOFF-anima-base-i2i.md` | 是 | 1,939 B / 2026-11-01 01:13 | Anima Base I2I 完结记录 | `anima_base_i2i` 实跑成功（denoise 0.5 真 I2I、1.0 等价 T2I），**但仅 Anima 线，不构成 SDXL 验证** |

七份文件**全部存在**，无缺失项。

## 二、与本轮（B4-1）的关系

- 本轮只使用第 1、5 份确认 SDXL 底模与工作流结构；第 2 份用于记录 IP-Adapter 现状差异（不在 B4-1 范围）。
- 第 7 份的 Anima I2I 成功记录**不能替代** SDXL + Velina 的真机验证，B4-1 以本轮单张实测为准。

## 三、复用纪律

1. 需要模型清单/参数口径时先读本索引指向的文件，不重新递归扫描 `G:\Comfy-Desktop\ComfyUI-Shared\models`。
2. 本索引只保证「路径与用途」，**不保证内容仍然准确**——第 2 份已证明会漂移，引用前须核对盘上现状。
3. 新增/移动历史报告时同步更新本表，不要另建第二份索引。
