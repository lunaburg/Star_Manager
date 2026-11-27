# 模组异常分类说明

## 目标

本文档说明当前模组管理页中已实现的异常类型、触发条件、界面标题和对应解决方案，供维护和后续扩展时参考。

## 异常总览

当前异常详情主要来自 `GET /mods/zipmods/<id>/diagnostics` 返回的 `issues` 列表。每个异常项都包含：

- `type`：异常分类。
- `status`：异常状态。
- `path`：关联路径或诊断锚点。
- `affected_count`：影响数量。
- `affected_items`：受影响物品或文件。
- `solution`：界面展示的解决方案说明。
- `repair_action`：可执行修复动作标识。

## 异常分类

### `manifest_author`

触发条件：

- `manifest.xml` 中 `author` 为空或仅包含空白字符。

界面标题：

- `缺少模组作者`

解决方案：

- 输入作者名并写回 `manifest.xml`。

操作入口：

- 异常详情中的 `补作者`。

后端动作：

- `POST /mods/zipmods/<id>/update-author`

说明：

- 该异常在模组列表中也会影响作者显示，空值会显示为 `未知作者`。
- 已实际填写的 `未知作者`、`位置作者` 等非空值不触发警告；列表通过 `author_missing` 区分真实空值和显示兜底文字，诊断接口使用同一去除首尾空白后的判定。

### `unity3d`

触发条件：

- `MainAB` 关联的 `.unity3d` 文件在当前 zipmod、游戏目录和其它 zipmod 中都找不到。
- `MainAB` 或 `TexAB` 不在当前 zipmod 内，但只存在于游戏目录 `abdata` 中，且不在公共 `abdata/chara/00`–`abdata/chara/60` 目录下。
- `MainAB` 或 `TexAB` 不在当前 zipmod 内，但由其它 zipmod 提供。
- 任意 CSV 实际引用的 Unity3D（`MainAB`、`TexAB` 或 `ThumbAB`）存在但无法读取，依赖明细中的 `read_status` 为 `unreadable`。这会把物品和所属 zipmod 直接标记为 `error`，不再只依赖缩略图解析来推断主资源损坏。

界面标题：

- `missing`：`Unity3D 文件无法找到`
- `not_in_mod` 显示为「外部 Unity3D 依赖」。诊断摘要点出文件名，详情显示完整引用路径、资源用途（主资源包或贴图包）、提供模组或游戏目录，以及受影响的物品名。

解决方案：

- `not_in_mod` + `source = game_abdata`：将对应 `.unity3d` 文件补入 zipmod；外置非公共目录的 `MainAB` 或 `TexAB` 允许此操作。
- `not_in_mod` + `source = other_zipmod`：显示提供该资源的其它 zipmod；若提供方还有其它物品引用该文件则复制补入，若没有则从提供方剪切移动。
- `missing`：重新安装来源模组，或手动找回缺失的 `MainAB` 后重建数据库。
- `error`：修复或替换对应的不可读 Unity3D 文件后重建数据库；当前系统不会覆盖原始 zipmod。

操作入口：

- `复制补入 zipmod` 或 `剪切补入 zipmod`

后端动作：

- `POST /mods/zipmods/<id>/repair-unity3d`

说明：

- 缩略图文件或缩略图缓存缺失仍归入 `thumbnail` 异常；但只要 `ThumbAB` 本身是 CSV 实际引用的 Unity3D 且依赖明细为 `unreadable`，就按 Unity3D 错误处理。缺失的 `TexAB` 不单独产生 `unity3d` 异常；公共 `chara/00`–`60` 目录中的外部 `MainAB` 或 `TexAB` 也不产生异常。其它 zipmod 提供的 `not_in_mod/other_zipmod` 会保留来源信息，并与 `game_abdata` 一样计入模组警告。

诊断读取时会将同一路径的其它 zipmod 提供者合并到同一个异常项；提供者记录统一使用字典字段 `path`、`relative_path`、`guid`、`reference_count` 和 `source_kind`。`reference_count > 0` 时修复动作是复制并保留提供方文件，否则是剪切并从提供方归档移除。修复后会重扫当前 zipmod及被剪切的提供方记录。

### `thumbnail`

触发条件：

- 该 zipmod 下存在 `parse_status = ok` 但 `thumbnail_status` 不是 `ready` / `ok` 的物品。
- 包括 `ThumbAB` 为空、`ThumbTex` 为空、缩略图源文件找不到、缩略图 Unity3D 存在但找不到贴图资源、缩略图 Unity3D 无法解析等情况。
- 如果 `ThumbAB` 不在当前 zipmod 或游戏目录，但由其它 zipmod 提供，建库会从提供方 Unity3D 中按 `ThumbTex` 提取缩略图；只有提供方不可读或目标贴图不存在时才保留缩略图异常。

界面标题：

- `缩略图缺失`

解决方案：

- 为单个物品选择一张图片，自动导入 zipmod，并回写该物品 CSV 的 `ThumbAB` / `ThumbTex`。

操作入口：

- `选择图片`

后端动作：

- `POST /mods/items/<id>/import-thumbnail`
- `POST /mods/items/<id>/delete`

说明：

- 导入后的图片会写入 zipmod 内的 `abdata/thumbnail/star_manager/`。
- 其它 zipmod 提供的缩略图只写入当前物品的运行时缓存，不会复制或改写提供方归档。
- 如果 `MainAB`、`TexAB` 或 `ThumbAB` 对应的依赖记录为 `unreadable`，物品和 zipmod 会被归入 `unity3d` `error`，诊断会列出所有相关 Unity3D 引用。
- 删除物品会从 zipmod 中移除对应 CSV 行，并尝试移除相关 `.unity3d` 引用文件；该操作会修改 zipmod，必须走明确确认。

### `unity3d_compression`

触发条件：

- 模组 CSV 实际依赖的 Unity3D 中，至少有一个可读资源使用 `none`（未压缩）Bundle block compression，且 `item_count > 0`、`file_size / item_count > 10 MiB`。

界面标题：

- `未压缩unity3d`

解决方案：

- 使用诊断页的 `重压缩`，将当前 zipmod 中实际引用的未压缩 Unity3D 重建为 LZMA Bundle block，并原子替换原模组后重新扫描数据库；多选模式还提供批量重压缩入口。

界面表现：

- 模组列表显示为 `警告`，状态筛选提供 `未压缩unity3d` 专项入口。
- 诊断页列出受影响的 Unity3D 文件名，并提供 `重压缩` 操作；完成后显示压缩前后的模组大小和变化比例；多选模式可对已选模组批量处理，不符合阈值的模组会跳过；该状态不影响物品主资源可用性。

说明：

- 判断使用建库时保存的 `zipmod_unity3d_dependencies` 依赖明细，只统计 CSV 实际引用且成功识别为可读的 Unity3D；缺失、不可读和其它压缩方式不触发此警告。物品数为 0 或平均物品大小不超过 10 MiB 时不触发。
- 修复只支持 UnityFS format 6；会保留 Bundle 的目录节点和逻辑 payload，将数据块和 block-info 使用 Unity 兼容的 LZMA raw 格式重写，再重新打包 zipmod 并刷新依赖压缩状态。无法读取、加密或非 UnityFS 资源会保留在跳过列表，不会覆盖原文件。

### `duplicate_zipmod`

触发条件：

- 多个 zipmod 具有相同 `guid`。

界面表现：

- 进入重复模组诊断或标题栏 `dupes` 统计。

解决方案：

- 以主记录为准，保留主 zipmod，重复文件单独记录并提示用户处理。
- 点击 `清理重复模组` 可删除重复文件并清空该 GUID 的重复记录。

说明：

- 当前 UI 主要展示重复 GUID 数量，不提供高风险自动合并。
- 该异常会把主 zipmod 本身也标记为 `异常`。
- 清理动作会删除 `duplicate_zipmods` 中记录的重复文件，并尝试从磁盘移除对应 `.zipmod`。

### `delete_zipmod`

触发条件：

- 诊断结果返回 `can_delete = true`。
- 当前实现中仅当该 zipmod 有缺失 `.unity3d`，且没有 `in_mod` 或需要游戏目录补入的 `not_in_mod/game_abdata` 物品引用时允许删除。

界面入口：

- 诊断 tab 底部的 `删除模组`。

后端动作：

- `POST /mods/zipmods/<id>/delete`

说明：

- 删除动作会从磁盘删除对应 `.zipmod` 文件，并删除数据库主记录。
- 这是高风险操作，调用侧必须让用户知道将删除的具体模组。

### `read_error`

触发条件：

- zipmod 不是可读 ZIP，或中央目录损坏。
- 或 `manifest.xml` / CSV / Studio 列表等成员解压失败（`zlib.error`、CRC 失败、截断压缩流、加密 ZIP）。
- 建库时单个 zipmod 因此无法完成物品解析。

界面表现：

- 模组列表状态显示为 `读取失败` / `error` 筛选中的 `read_error`。

解决方案：

- 重新安装或修复该 zipmod 后再重建数据库。其余模组的建库结果应已保留。

说明：

- 若只有个别 CSV 或缩略图成员损坏，完好物品仍会入库；只有该 zipmod 整体无法继续解析时才把 `scan_status` 记为 `read_error`。

### `invalid_manifest`

触发条件：

- `manifest.xml` 解析失败。
- 或 `guid` 缺失。
- 或 `author` 缺失。

界面表现：

- 模组列表状态显示为 `异常`。

解决方案：

- 根据具体错误修复 manifest 内容，再重建数据库。

## 与列表状态的关系

- `正常`：`scan_status = ok`，作者不为空，没有重复 GUID，没有主资源 `unity3d` 问题，也没有缩略图问题。
- `错误`：包括 `invalid_manifest`、`missing_manifest`、`read_error`、主资源 `MainAB` 缺失、主资源 Unity3D 损坏等会影响物品本体可用性的情况。
- `读取失败`：`scan_status = read_error`，包括坏 ZIP 和成员解压失败。
- `警告`：包括作者为空、Unity3D 不在当前 zipmod 内（来源为游戏目录或其它 zipmod）、未压缩 Unity3D、重复 GUID、缩略图缺失或缩略图解析失败等需要人工整理但不一定影响物品本体可用性的情况。
- `已失效`：`scan_status = stale`。

## 备注

- 这份分类以当前已实现的诊断和修复入口为准。
- 新增异常时，应同步更新后端 `zipmod_unity3d_diagnostics` / 相关修复接口、前端标题映射和本文档。
