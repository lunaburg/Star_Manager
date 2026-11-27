---
name: mod-unity3d-decryption
description: Diagnose and recover protected HS2/Sakuraba Unity3D resources using verified structural profiles, and repackage them into matching zipmods. Use for unreadable bundles, damaged metadata or streamed textures, and single-file or batch restoration; not a generic decryption or key-extraction workflow.
metadata:
  short-description: Recover and validate protected Unity3D mod assets
---

# 模组 Unity3D 解密与修复

先阅读项目记录 [unity3d-decryption-notes.md](../../docs/unity3d-decryption-notes.md)。它是事实来源，包含已验证 profile、案例边界和验证结果。

## 工作原则

- 原文件永不覆盖；输出放在输入目录外，使用 `.decrypted.unity3d`、`.reconstructed.unity3d` 或 `.no-source-recovered.unity3d` 后缀。
- 先分类再处理：标准 UnityFS、XT 四字节标记、NB 固定前缀、SerializedFile 偏移/元数据损坏、流式纹理/`.resS` 问题、已知无原件 profile、Bit/BepInEx 二次保护、UFES2022 等未知包裹。解析器返回零对象不能作为恢复成功。
- 不按文件名、作者名或单个十六字节标记套用 profile。至少核对 Unity revision、节点数量/类型、元数据大小、数据偏移、对象边界和资源流布局。
- 每个结果保留 SHA-256、状态、修复层级、模板/profile 来源、对象数量和失败原因；不确定的字节必须显式记录，不能用猜测伪装成恢复。

## 推荐流程

1. 复制输入到隔离工作目录，计算输入哈希并检查文件头、UnityFS 声明大小和节点目录。
2. 如果判断为项目中尚未记录的加密方式，先寻找可作对照的未加密模组。优先通过本地 SQLite 模组数据库查找，而不是先递归扫描整个模组目录：
   - 先按目标 `guid` 精确匹配 `zipmods`（大小写不敏感），只考虑 `scan_status != 'stale'`、文件仍存在且能从 `file_path` 打开或解压的记录；必要时结合 `mod_items` 的 Unity3D 路径定位对应资源。
   - 对同一 GUID 的候选逐个检查实际字节和 UnityFS/SerializedFile 可读性，确认它确实是未加密或已知正常结构；数据库中的 `scan_status`、`unity3d_status` 只能用于缩小候选范围，不能单独证明未加密。
   - 同一 GUID 没有可用参考时，再按 manifest 的 `author` 在 `zipmods` 中查找未 stale 且文件存在的模组，并同样通过字节、Unity revision、TypeTree、节点布局和对象结构确认可比性。作者匹配应大小写不敏感并去除首尾空白；空作者、`Unknown author` 和内置资源不能作为作者参考。
   - 参考候选必须记录来源 zipmod 的 GUID、作者、路径、SHA-256、Unity revision、TypeTree/节点特征和选择理由。不能因为“同作者”就直接复制元数据；先用候选探索保护层、位移关系、密钥/明文关系或资源流布局，再为目标文件单独验证。
3. 若找到完全对应的正常原件，优先做逐资源对齐；否则使用参考模组探索出、且已被目标文件结构证据支持的修复方式；最后才评估已验证的无原件 profile。若 GUID 和作者两级都找不到可用参考，停止猜测并报告缺少对照样本。
4. 对 `apps/scripts/decrypt_unity3d.py` 已支持的 UnityFS/SerializedFile 修复，可单文件或目录批处理。它会递归扫描、匹配 Unity revision/TypeTree 模板、重建 UnityFS，并报告 `ok`、`skipped` 或 `error`。其通用 payload 解压器不支持 LZMA1，不能直接承担下述 Bit/LZMA 前缀重建。

```powershell
python apps/scripts/decrypt_unity3d.py `
  "E:\protected-assets" --output-dir "E:\recovered-assets" `
  --template-root "E:\game\abdata" --json
```

5. XT 文件（首四字节 `01 03 03 01`）使用 `apps/scripts/decrypt_xt_unity3d.py`。脚本从 UnityFS 已知明文恢复文件级 20 字节循环 XOR 密钥，不执行配套插件；输出后必须检查 UnityFS 头、版本、声明大小，并用 UnityPy 或 AssetStudio 读取对象表。

6. 只有同时符合 `sakuraba-26-3-s01-no-source` profile 时，才使用 `apps/scripts/recover_sakuraba_no_source.py`。该 profile 仅适用于 Unity `2018.4.11f1`、单 SerializedFile/单 `.resS`、确定的 16 字节位移关系；未知尾部默认零填充并写入报告，只有反向 Transform 引用唯一时才允许补回父 PathID。

7. 对 Unity `2018.2.21f1`、单 LZMA 块、偏移 144 的 Bit 标记和声明长度差 56 的组合，阅读 [Bit/LZMA 压缩前缀重建](references/sakuraba-bit-lzma-batch.md)。按参考中的全部条件验证后，才可重建规范化偏移 `160..287`；仅有标记相同不足以选用该路径。

8. 文件头为 `UFES2022` 时，阅读同一参考的“UFES2022 的未解决边界”。按实际 manifest 作者查找参考，保留未知状态；当前没有已验证的解码器，不能套用 Bit profile 或生成假恢复包。

9. 文件头为 `NB` 时，先找同资源的正常对照。未保护区能与正常包的原始 SerializedFile TypeTree 对齐时，检查能否从目标自身推导前缀。若数据块为 LZMA 且无法直接对齐 TypeTree，参考 LS 两个配饰的头部候选法。每个目标均须验证实际改写边界和恢复后的 UnityFS 结构。[NB 前缀恢复](references/nb-prefix-recovery.md)

10. 文件头为 `MB` 时，单独验证包裹长度、未改写的 TypeTree 和对象范围。穆笙清案例通过两份正常 TypeTree 重建首记录，再按原对象表和贴图流重新封装。仅在全部结构证据吻合时采用。[MB 包裹恢复](references/mb-wrapper-recovery.md)

11. 文件头为 `PT0000480846` 时，先验证能否从目标头部推导 19 字节循环掩码。仅当恢复的块表、物理边界、完整解压和物品引用都通过验证时采用 519 字节前缀方案。[LS PT 前缀恢复](references/ls-pt-prefix-recovery.md)

## 批量恢复与 zipmod 打包

递归清点每个 Unity3D，并按配套 zipmod 的 manifest/CSV 建立资源映射；具体规则见 [批量打包与交付](references/sakuraba-bit-lzma-batch.md#批量打包与交付)。包内使用原资源路径和文件名，保留 manifest/GUID/CSV 及无关成员字节，回读校验 ZIP CRC 和资源哈希。单独列出失败文件、缺失主资源/贴图和缺失缩略图；部分成功不能报告为全部恢复。

## 验证门槛

静态验证至少包括：UnityPy/AssetStudio 能打开；SerializedFile 对象数大于零；Build Target、Unity revision、block/node 大小自洽；Texture2D 名称、尺寸、格式和数据可读；AssetBundle 容器和 CSV `MainAB`/`MainData` 引用一致；Transform 的 `m_Children`/`m_Father` 双向一致；Renderer、Mesh、骨骼、材质和 MonoBehaviour PPtr 无悬空引用。最终还要在游戏日志中确认 AssetBundle 加载并逐个实例化相关 prefab，离线解析通过不等于游戏可用。

## 新恢复方法入库

修复成功后，如果本次采用了技能尚未覆盖的结构、恢复方法或变体，交付前更新本技能。将判断入口放在本页，具体步骤写入对应的 `references/` 文档，记录样本和参考来源、适用条件、修改范围、验证结果及何时停止套用。注明推导或补齐的字节、原有缺陷，以及是否完成游戏内验证。只验证过一个样本时，按单个案例记录，后续样本需逐个验证。

## 不可处理或需升级

Bit/BepInEx 二次保护不能仅通过删除标记或修正文件长度解决。只有满足上述压缩前缀重建参考的完整条件时，才能使用该例外路径；公共 TypeTree 不能替代目标对象或贴图。没有对应正常原件且不满足条件时，停止该离线重建路径；如需运行配套插件验证，应使用关闭网络的隔离 Unity/BepInEx 环境。案例中的 `Bit.xml` 实为原生 DLL，不得直接放入主机游戏目录。UFES2022 与该 Bit profile 分开处理，未找到公开解码器或插件字符串不代表已证明无法恢复。

若只发现 Build Target 端序、尾部 Transform 断链、外部 `.resS` 依赖或 Mesh 零切线等单点缺陷，只修改被格式或日志证据唯一确定的字段，并使用对应项目脚本/专题记录；不要扩大为整包重建。

## 相关项目工具

- `apps/scripts/decrypt_unity3d.py`：模板辅助的 UnityFS/SerializedFile 修复。
- `apps/scripts/decrypt_xt_unity3d.py`：XT 循环 XOR 自恢复。
- `apps/scripts/recover_sakuraba_no_source.py`：仅限已验证 Sakuraba profile 的无原件恢复。
- `apps/tools/assetstudio-helper`：对象、原始数据和文本的 JSON 诊断边界。
- 详细案例、B002 内嵌流、wen 57 字节包裹、鞋类 CmpClothes、切线修复和安全要求见项目解密记录。
