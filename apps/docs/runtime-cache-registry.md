# Star_Manager 缓存与运行时文件登记

Unity 6 应用内预览在 `<runtime>/model_previews/unity/<随机会话>/` 保存分块提取的只读资源副本和 request/report。支持并行启动的 Player 将 `Player.log` 写到同级的独立随机目录。关闭预览、切换物品或停用页面时释放已加载的资源并删除会话目录，取消的资源准备在结束后也会清理。可复用的 Player 空闲 30 秒后退出并删除日志目录。普通退出仍清理整个 `model_previews`，包括异常结束遗留的副本。详见 [Unity 6 首帧加载优化](unity6-native-preview.md#首帧加载优化2026-11-18)。

本文登记当前 Electron/Vue/Python 应用产生或依赖的缓存、索引、临时文件和派生运行时文件。审计基线为 2026-08-03；描述以当前代码为准。修改缓存路径、缓存键、失效条件或清理行为时，必须同步维护本文。

## 1. 统一路径和分类

应用运行时根目录由 `STAR_MANAGER_RUNTIME_DIR` 决定：

| 运行方式 | 默认位置 |
| --- | --- |
| 开发运行 | `apps/backend/runtime/` |
| Windows NSIS 安装版 | `Star_Manager.exe` 同级的 `runtime/`，更新/卸载保留；不自动迁移旧 AppData 数据 |
| Windows 解压目录包 | `Star_Manager.exe` 同级的 `runtime/` |
| 外部显式配置 | `STAR_MANAGER_RUNTIME_DIR` 指定的目录 |

本文使用以下分类：

2026-11-06 起，随包只读远端索引放在 `resources/runtime-seed/remote/`，启动时更新用户 runtime 的索引副本；本地库、成就、回收站与待处理队列不覆盖。旧数据导入使用 `.import-<时间戳>` staging 和 `runtime.backup-<时间戳>` 备份，二者都不能作为通用缓存自动删除；导入来源和重定位状态记录在 `legacy-runtime.json`。详见 [自动更新与数据导入](auto-updates.md)。

安装目录旁既有 `runtime/` 同样必须保留：NSIS 安装、升级清理和普通卸载跳过该目录，不能对安装根目录递归删除。新安装器升级此前版本时也使用本次构建的保留逻辑；构建阶段清理发行输出不能复用到用户安装目录。实现及隔离 NSIS 验证见 [runtime 保留记录](auto-updates.md#安装目录旁-runtime-保留2026-11-06)。

- **可重建缓存**：删除后可以从游戏目录、zipmod、人物卡或插件文件重新生成。
- **索引兼缓存**：主要是派生索引，但同一存储文件还包含用户状态；不能直接当作纯缓存删除。
- **进程内缓存**：只存在于当前 Python/Electron/Vue 进程，重启后自然消失。
- **临时/派生文件**：由外部工具或后续工作流继续使用，不能仅因为它位于 runtime 目录就直接删除。
- **开发工具缓存**：只服务于测试、依赖安装或构建，不随用户运行时产生。

源文件仍是数据源：HS2 游戏目录、`UserData/chara` 人物卡、`mods/**/*.zipmod`、zipmod 内的 `manifest.xml`/CSV/Unity3D，以及 BepInEx 文件。runtime 下的资源索引和生成文件都不是源文件。

### 2.0 `trash/`：可恢复删除文件

位置：`<runtime>/trash/cards/` 和 `<runtime>/trash/mods/`。

这是由用户删除动作产生的可恢复文件区，不属于可直接清理的普通缓存。人物卡和整包 zipmod 删除时先移动到这里，并在每个条目目录写入 `record.json`；回收站页面可以恢复、永久删除或清空。恢复模组后会重新索引单个 zipmod，恢复人物卡后由前端刷新卡片目录。只有用户明确执行永久删除/清空，或手动删除回收站目录时，文件才会真正消失。

### 2.0.1 `pending-deletes/`：被 Windows 文件占用而等待续行的删除请求

位置：`<runtime>/pending-deletes/<operation-id>.json`。

- 单个模组移动到回收站或单个物品写回 zipmod 时，如果 Windows 报告共享占用，应用会把删除意图和目标数据库/文件信息原子写入这里。
- 这是持久化的操作队列，不是回收站文件，也不是可重建缓存；队列存在时，原 zipmod 和 SQLite 记录仍保留，避免数据库提前丢失导致后续扫描重新出现模组。
- 后端启动一个 5 秒间隔的后台重试 worker；应用重启后会继续读取队列。回收站页面显示等待数量，也提供一次手动重试接口。
- 成功完成后，整包模组才进入 `trash/mods`，或物品删除才完成 zipmod 写回并刷新索引，随后移除对应 JSON。普通路径错误、坏压缩包和非占用权限错误不会无限排队。
- 排查时可查看 `last_error`、`attempts` 和 `payload`；确认游戏及外部 zip 工具已关闭后可使用页面“立即重试”。不要手动删除正在等待的源 zipmod；如需取消操作，应先移走/备份对应 JSON 并确认不会与当前重试并发。

`settings.json`、HS2 的 `UserData/setup.xml`、工作台工程目录和用户指定的导出目录属于持久化配置或明确的用户输出，不属于缓存；本文只在相关位置说明它们与缓存的边界。

`%APPDATA%/star-manager/update-preferences.json` 保存 `ignoredVersions`，用于启动自动更新检查时跳过用户明确选择“不再提示此版本”的版本。它是持久化用户偏好，不属于缓存；独立于通用 `settings.json`，避免旧 renderer 设置快照覆盖忽略记录。保存时先写同目录 `<文件名>.<PID>.tmp` 再替换，正常完成清除临时文件；重启仍恢复忽略选择，后续新版本不受影响。不要随缓存批量清理。

界面导入字体位于 `%APPDATA%/star-manager/fonts/<SHA-256>.<ttf|otf|woff|woff2>`，与规范 `settings.json` 同目录级别。它是用户明确导入的持久化字体副本，不属于可重建缓存；原字体文件移动/删除后仍依赖此副本。按内容去重，恢复默认或切换字体不自动清理旧副本。不要作为缓存批量删除；副本缺失/损坏时启动会回退默认字体并在设置页显示恢复提示。设置页仅提供默认系统字体 `Microsoft YaHei UI`，不再读取或缓存系统字体列表；选择默认字体或导入字体只更新待应用项，只有点击“应用字体”才加载并替换当前 `FontFaceSet` 字体以及保存选择，未执行 Windows 系统字体安装。

## 2. 应用运行时磁盘缓存和索引

### 2.1 `star_manager.sqlite`：主索引兼缓存数据库

位置：`<runtime>/star_manager.sqlite`

这是一个 SQLite 文件，不应把整个文件简单视为“可随时删除的缓存”。其中既有可从源文件重建的索引，也有应用本地状态：

| 逻辑缓存/数据 | SQLite 内容 | 失效或刷新条件 |
| --- | --- | --- |
| zipmod/物品索引 | `zipmods`、`mod_items`、`duplicate_zipmods` | 增量建库比较 zipmod 路径、文件大小和修改时间；全量建库或受影响 GUID 处理时重新解析 |
| Unity3D 提供者索引 | `unity3d_provider_archives`、`unity3d_providers` | 全库建库按文件签名更新；外部导入仅更新导入 GUID 范围及退役包，保留其他提供者；`idx_unity3d_provider_archives_guid` 加速范围查询，不新增磁盘缓存文件 |
| 人物卡浏览索引 | `character_cards`、`character_card_dependencies` | 人物卡新增、移动、删除或大小/修改时间变化；全量建库；受影响模组 GUID 变化时重连依赖 |
| 人物卡浏览字段缓存 | `character_cards.chara_name`、`tags_json`、`favorite`、`rating`、`metadata_file_size`、`metadata_modified_ns`、`preview_cache_path` | 文件签名变化时读取 PNG；收藏、评分、标签等单卡操作会同步索引 |
| 人物卡标签目录缓存 | `database_metadata.character_card_tags_cache_root` + `character_cards.tags_json` | 游戏目录根路径变化、全量建库或标签写入后回填；`/library/cards/tags` 会复用有效缓存 |
| 插件扫描缓存 | `bepinex_plugin_cache` + Python 进程内最近结果 | 以游戏目录为键，以 BepInEx DLL、`.dl_`（兼容读取历史 `.dll.disabled` 和临时 `.dll.dl_`）、配置和翻译文件的大小/修改时间，以及后端已加载的插件说明目录内容指纹失效；变化扫描只重新解析新增/变更 DLL，配置或翻译变化只刷新说明；`/plugins/status` 先检查插件目录修改时间，目录项未变时复用状态快照；`refresh=1` 强制重扫；进程内状态快照在后端退出时释放 |
| 建库元数据 | `database_metadata` 中的构建时间、解析器版本和缓存根路径 | 每次对应建库或迁移更新 |
| 本地成就状态 | `achievement_progress`、`achievement_events`、`achievement_preferences` | 由成就事件和设置操作更新；这是持久化用户状态，不是可无损删除的缓存 |
| Unity3D 重压缩恢复意图 | `unity3d_repack_recovery` | 原子替换前持久化原/新归档 SHA-256、路径和逐成员结果；同一模组重试时核对指纹并恢复索引，索引提交成功时同事务移除；不是可重建缓存 |

清理规则：

- 需要重建索引时优先使用应用内“重建数据库”或对应任务。
- 如必须删除 SQLite，先退出应用并备份文件；重建会恢复资源索引，但会影响本地成就历史/进度，并会清除尚未重新建立的索引状态。
- 收藏、评分和标签的主要内容会写回人物卡的 `KKEx`/Card metadata 数据块，SQLite 中的对应字段仍然是浏览缓存和查询索引；删除数据库后需要重新建库才能显示。
- 不要在后端运行时直接删除或覆盖 SQLite，避免连接、迁移或任务写入失败。
- 存在 `unity3d_repack_recovery` 时保留数据库和对应 zipmod；不要作为缓存清理该表。重压缩任务失败后可重新选中同一模组提交：磁盘等于新指纹则只重扫索引，等于旧指纹则重新执行压缩，不匹配时停止并保留记录供检查。当前不在启动时自动恢复；删除对应 `zipmods` 行会按外键级联移除恢复记录，整库删除也会失去恢复意图。

相关实现：[`mod_database_core.py`](../backend/star_manager/services/mod_database_core.py)、[`mod_database.py`](../backend/star_manager/services/mod_database.py)、[`card_database.py`](../backend/star_manager/services/card_database.py)、[`plugin_library.py`](../backend/star_manager/services/plugin_library.py)、[`achievements.py`](../backend/star_manager/services/achievements.py)。

### 2.2 `ais_card_cache.json`：AIS 人物卡类型判定缓存

位置：`<runtime>/ais_card_cache.json`

- 键为人物卡绝对路径。
- 值保存缓存版本、文件大小、`mtime_ns` 和 `is_ais` 判定结果。
- Python 进程会先把 JSON 加载到 `_AIS_CARD_CACHE`；发生新判定后标记 dirty，并在进程退出时写回。
- 缓存版本变化、路径签名变化或 JSON 损坏时自动重新判定。
- 可安全删除。删除后只会增加下一次人物卡识别的解析成本，不会修改人物卡。

实现：[`card_parser.py`](../backend/star_manager/core/card_parser.py)。

### 2.3 `thumbnails/`：zipmod 物品缩略图缓存

工作室物品重建使用当前 3D 预览截图。PNG 写回物品 zipmod 的 `abdata/studio_thumbnails/<group>-<category>-<slot>-<GUID哈希>.png`，同步源文件大小/修改时间并用下述来源键生成新缓存 URL。新图和索引写入后移除该物品被替换且无其他索引引用的缓存。缓存丢失时，建库或按物品加载可以从包内重新提取。

工作室 PNG 使用独立路径 `<runtime>/thumbnails/studio/<sha256>.png`。键包含物品 GUID、CSV、group/category/slot，以及图片来源归档绝对路径、大小、纳秒修改时间、成员路径、偏移和 CRC。建库读取本包 PNG，后台 `complete_studio_thumbnails` 可从独立图片包补缺；只在完整解码验证后原子写入。缺图状态仍为 `not_applicable`。删除缓存后，自身包图片可通过物品 GET 恢复，外包图片需重新运行补全工具。已有图片不会因独立图片包更新自动替换。详见[工作室缩略图](mod_manage/standard_mod_structure_record.md#工作室缩略图提取与补全2026-11-17)。

位置：`<runtime>/thumbnails/<sha1 前两位>/<sha1 接下来两位>/<sha1>.png`

- 缓存内容从 zipmod 或游戏 `abdata` 提取；Unity 纹理转换输出 PNG，直接图片分支可保留 JPEG 源字节，因此 `.png` 扩展名不能保证实际编码，读取方须检查文件头。
- 键由 `zipmod_guid`、`item_id`、`thumb_ab`、`thumb_tex` 组成；数据库在 `mod_items.thumbnail_cache_path` 保存路径和状态。
- 普通物品重建以目标 CSV、物品 ID 及 PNG 内容生成新图路径，写入新图和 CSV 时同步移除已被替换的独立图片及无引用的旧版截图。提交索引后清理对应的无引用缓存。
- 单次建库内还有 `UnityThumbnailBundleCache` 和 `ThumbnailSourceCache`，分别复用已加载的 Unity3D 缩略图包/目标对象解码结果和同一来源的输出文件；Unity3D 包加载时不会预先解码所有图片，只有命中的 `ThumbTex` 或 fallback 对象才会执行 `obj.read()`。
- 物品资源解析成功后会复用已有输出文件；缺失、异常或相关 zipmod 重建时按数据库状态重试。
- 删除 PNG 是可重建操作，但 SQLite 可能暂时仍指向旧路径；删除后应执行相关模组/物品重建或重新提取缩略图。
- 当前没有面向用户的全局“清空缩略图缓存”按钮，也没有通用的孤儿文件回收任务。
- 云端模组封面在列表滚动时按需读取同一份物品缩略图缓存。封面请求按本地模组 ID 选用第一张可用图片，HTTP 响应按文件 ETag 重新验证。
- 可选 HS2 插件 `StarManager.ThumbnailCache` 0.3.2 后台只读现有 SQLite 和这里的 PNG/JPEG，不生成第二份磁盘索引或图片。原版图片使用 `thumbnails/builtin/`。WIC 后台检查编码、解码并默认缩至最长边256px，传回底部起行 RGBA32；主线程每帧最多上传一张，已准备结果按当前可见绑定优先。源图最多32 MiB/32768单边/64M像素，输出64..512px可配置。游戏内默认128 MiB软纹理预算，仅在超预算或4096条目时按LRU淘汰，活动图片固定驻留；256条待处理需求合并在途请求，并发队列与主线程缓冲合计最多4张已解码RGBA（默认1 MiB、512px时4 MiB），另有原生结果和工作中源图的瞬时CPU内存。原生回退新增单条bundle字节复用（默认32 MiB，可0..128 MiB），路径/成员/大小/时间失效，返回独立副本供CAB改写，CPU内存独立于纹理预算；失败key最多2048条、默认冷却30秒，过期可见条目自动重试。每60秒重查数据库及图片大小/时间戳；F8手动刷新并清除失败冷却与bundle复用，只释放插件拥有的Unity对象。整段Update、绑定、实际缓存重复解码与回退阶段统计及2ms非硬上限边界见[插件README](../tools/star-manager-thumbnail-cache/README.md)和[实机验证记录](game-item-probe.md)。

实现：[`mod_database_assets.py`](../backend/star_manager/services/mod_database_assets.py)、[`mod_database_queries.py`](../backend/star_manager/services/mod_database_queries.py)。

### 2.4 本地卡片封面与旧版 `card_previews/`

- 人物卡、服装卡和场景卡的列表和详情都从现有卡片读取原尺寸 PNG 封面，响应只到 `IEND`。HTTP 继续使用源文件签名、ETag 和条件请求。
- 场景卡树预先检查 StudioNEOV2 标记并记录 PNG 封面的结束位置。目录列表和图片接口共享最多 8192 条进程内检查记录，按路径、文件大小和纳秒时间戳校验，命中时跳过文件内容检查。普通 PNG 的检查结果也会复用。
- 后端不再生成落盘缩略图。建库、改收藏、评分、标签、资料和封面也不再写入预览副本。
- 后端启动时在后台清理本运行时 `card_previews/` 内符合旧版两级 SHA-1 分片格式的 PNG。清理只处理普通文件和空分片目录。
- 游戏内目录插件从 0.1.6 起直接读取源卡封面。旧版 `character_cards.preview_cache_path` 保留在 SQLite schema 中供原有数据库和删除路径兼容。

实现见 [图片接口](../backend/app/server.py)和[旧缓存清理](../backend/star_manager/services/card_library.py)。

### 2.4.0 `StarManager.CharacterCardDirectoryCache`：游戏内人物卡目录只读快照

位置：游戏 `BepInEx/config/star.manager.charactercarddirectorycache.cfg` 指向的 `<runtime>/star_manager.sqlite`；插件本身不生成持久化索引。

- 插件后台只读查询 `character_cards`，在内存中保存 `file_path`、姓名、UID、性别、文件大小和 `mtime_ns`。
- `AddList` 进入目录时仍枚举当前目录 PNG，但只有当每个文件的路径、性别、大小和 `mtime_ns` 都与 SQLite 匹配时才跳过原生完整卡片读取；数据库错误、过期、缺失或下载/预设调用都回退原生流程。
- 列表封面直接读取源卡的 PNG 字节，截止到 `IEND`。点击卡片后由游戏原生 `LoadCharaFile` 加载完整卡片。
- 内存快照随插件刷新间隔更新；删除 DLL 或将 `General/Enabled` 设为 false 后，游戏恢复原生目录加载。删除 SQLite 前仍需遵循主索引的备份和成就状态边界。

实现和验证边界见[人物卡目录缓存插件](character-card-directory-cache.md)。

#### 卡片预览加载统一规则

卡片列表接口返回轻量元数据和带源文件签名的预览 URL。虚拟网格复用 `LazyThumbnail` 和 `IntersectionObserver`，只请求视口附近的原始封面。完整卡片解析留在详情入口。

### 2.4.1 `remote_character_pages/`：网站人物卡与场景卡页面缓存

位置：`<runtime>/remote_character_pages/<md5(canonical-page-url)>/manifest.json`。旧版本可能另有 `cover_<card-id>.<ext>`。

- 由网站卡片页面的“人物卡 / 场景卡”切换控件按需创建；只接受 `https://db.bepis.moe/aishoujo` 与 `https://db.bepis.moe/aiscenes` 列表页及正整数页码。页面 URL 参与缓存键，两类卡片及其分页互不混用。
- v4 manifest 保存规范化页面 URL、抓取时间、页数和卡片元数据（含悬浮信息的日期及上传者字段，场景卡另含男女人数和物件数）。封面使用固定的 BepisDB 同源缩略图 URL，由 Chromium 对可见图片并发请求和按 HTTP 缓存规则复用；列表请求不再逐张下载封面，也不再生成本地封面文件。单卡“下载”通过 Electron 原生另存为保存到用户选定路径，不进入此缓存。
- 旧版 `cover_*` 文件及本地图片路由暂时保留兼容；旧 manifest 不会被新版读取命中。元数据缓存有效期为 15 分钟；不写入 `UserData/chara`、人物卡 SQLite 索引或回收站。离线时元数据命中不保证远端封面可显示。

### 2.5 `clothes_card_index.sqlite`：服装卡有效性索引

位置：`<runtime>/clothes_card_index.sqlite`

- 这是独立于 `star_manager.sqlite` 的可重建 SQLite 索引，只记录 `UserData/coordinate` 下 PNG 的文件签名、轻量 `AIS_Clothes` 有效性、卡片名称、解析器版本和封面结束位置。
- 索引键包含游戏目录根路径和服装卡相对路径；文件大小、`mtime_ns` 或解析器版本变化时重新校验。普通 PNG 和损坏文件会缓存为无效，列表接口不会返回它们。
- 进入大目录时只校验当前页面附近的未知文件，最多 96 个候选；有效性结果会保留到下次运行，完整 KKEx/UAR 详情不写入此索引。
- 打开服装卡目录树时，后端会在后台遍历 coordinate 子目录并复用该索引完成全量轻量校验；目录树首次显示 PNG 候选数，索引完成后改用 `is_valid=1` 的目录分组计数。前端在 `indexing=true` 期间轮询树接口，完成后自动替换数字。
- 删除该文件不会修改游戏目录；下次打开服装卡浏览器会按需重建。它不属于模组数据库重建流程，也不保存用户收藏等状态。

实现：[`card_library.py`](../backend/star_manager/services/card_library.py)。

### 2.6 物品模型预览缓存

位置：`<runtime>/model_previews/<sha1 前两位>/<sha1>.glb`，有时同目录还有 `<sha1>-half.glb`。

- 由模组数据库物品或工作台工程物品的 MainAB/MainData 转换得到，供 Three.js 预览。
- 模组库预览键包含物品 ID、zipmod 修改时间、MainAB、MainData 和预览转换版本（当前为 `main-data-v17-png-no-optimize`）；工作台预览键包含工程 Unity3D 绝对路径、文件大小、修改时间、MainData、Kind 和转换版本（当前为 `workbench-main-data-v3-png-no-optimize`）。相同输入命中已有 GLB 时不重复转换；贴图编码器从 PNG `optimize=True` 改为 `optimize=False` 后会生成新键。工作台替换贴图或修改资源后也会生成新的缓存键。
- Electron 在正常 `before-quit` 阶段删除整个 `model_previews` 目录，因此它主要是跨请求、单次运行期间的缓存。
- 崩溃或强制终止可能留下旧文件；应用启动前或后端停止后可以删除。删除后重新打开模型预览即可生成。

Unity 服装和四类头发的贴图预检缓存位于 `<runtime>/unity_texture_preflight/`。缓存键使用源 bundle 的 SHA-256 和预检算法版本，同一包的不同物品共用结果。`<key>.cache` 记录修复数量和资源长度。需要修复或展开的资源存于同名 `.unity3d`，先发布资源再原子替换元数据。带内嵌资源的旧 `.cache` 在首次成功读取后迁移。缓存跨应用启动保留，按最近使用时间淘汰至最多 2048 项、512 MiB，统计包括元数据和资源。可在关闭应用后删除缓存，重新预览时按需生成。 [缓存实现](../backend/star_manager/services/unity_preview.py)

BC7 兼容修复使用新的预检算法版本。服装重新打开时生成当前版本的条目，旧条目随正常淘汰回收。 [BC7 转换与容错](unity6-native-preview.md#sakuraba-ycyz-非对齐-bc7-预览修复2026-11-21)

Unity Player 还在内存中保留一份已初始化的 Furuta Yuka 默认发型模板。服装和女姿势在 shader 包路径、大小、修改时间一致时实例化该模板。切换物品销毁当前发型实例，Player 退出释放模板及材质。模板使用过的 bundle 文件句柄在初始化后立即关闭，发件预览可独立打开同一资源。详见 [Furuta Yuka 服装模特](unity6-native-preview.md#furuta-yuka-服装模特)。

预检可以为受支持的单块或多块 LZMA UnityFS 生成最大 128 MiB 的未压缩副本，包括在此范围内重新序列化的贴图修复副本。支持硬链接时，缓存和 `model_previews/unity/` 下的会话文件共用数据。关闭会话和淘汰缓存各自移除对应路径。硬链接不可用时沿用分块复制。磁盘空间不足以生成展开副本时，普通包使用源包提取出的压缩副本，需修复的包使用 LZ4 修复副本。 [预检与缓存复用](unity6-native-preview.md#命中预检缓存时复用文件2026-11-21)

同一 Unity Player 在关闭预览后最多保留一个服装主包 10 秒，供同包服装切换或重开复用。适用资源来自硬链接预检缓存，单包最多 128 MiB，服装没有外部贴图包。源内容摘要和缓存文件身份共同决定是否复用。跨包或跨类别切换、加载失败和 Player 退出时释放资源，会话目录清理与 Player 的闲置退出沿用原时限。 [服装首帧验证](unity6-native-preview.md#短期保留服装资源包2026-11-21)

实现：[`model_preview.py`](../backend/star_manager/services/model_preview.py)、[`main.cjs`](../electron/main.cjs)。

### 2.7 `unity3d_open/`：外部工具打开用的 Unity3D 派生副本

位置：`<runtime>/unity3d_open/<sha1 前两位>/<键>-<安全文件名>.unity3d`

- 当资源位于 zipmod 内时，应用会把 Unity3D 成员解压为临时副本，并把路径交给 AssetStudio/SB3Utility 等外部工具。
- 键包含 zipmod 绝对路径、zipmod 修改时间、大小和成员路径。
- 该目录没有应用退出时的自动清理；它不是普通预览缓存，外部工具仍可能正在读取。
- 确认外部工具关闭且不再需要导出文件后才可清理。删除不会修改原始 zipmod。

实现：[`model_preview.py`](../backend/star_manager/services/model_preview.py) 的 `prepare_item_unity3d_file()`。

### 2.8 `unity3d_preprocessed/`：Unity3D 预处理派生文件

位置：Electron 临时目录 `star-manager-sb3utility/preprocess-<uuid>.unity3d`；写入工程前会复制到项目资源目录。

- 保存 MainData 选择以及“复制并重命名”对象的预处理结果，供工作台继续检查或写回工程。
- 签名包含源文件信息、操作类型和选择参数；同一操作会生成稳定的派生路径。
- 每次实际生成派生内容时，Electron 都调用 `SB3UtilityScript.exe` 保存对象修改；模板写入工程时再调用 `RenameCabinet` 生成新的 CAB，防止多个源自同一模板的输出在 Sideloader 中冲突。Python 后端只负责重新读取候选对象。
- 当前没有自动清理。它属于可重新生成的派生文件，但在用户完成复制/写回前不得删除。

实现：[`main.cjs`](../electron/main.cjs) 的 `runWorkbenchSb3Mutation()` 和 `workbench:preprocessTemplate` IPC。

### 2.9 `remote/remote_zipmod_index.sqlite`：远端模组只读索引

位置：开发运行时的 `apps/backend/runtime/remote/remote_zipmod_index.sqlite`；Windows 发布版的 `Star_Manager.exe` 同级 `runtime/remote/remote_zipmod_index.sqlite`。

- 该 SQLite 文件由 `build_remote_zipmod_index.py` 生成，记录可供人物卡和场景卡缺失依赖查询、下载的远端 zipmod manifest 信息。
- 后端通过 `STAR_MANAGER_RUNTIME_DIR` 定位它，并以只读方式打开；它不是本地 `star_manager.sqlite`，也不参与本地模组建库。
- Windows 打包时由 `apps/package.json` 的 `extraFiles` 从 `apps/backend/runtime/remote` 复制到发布目录；`package:win` 会在 electron-builder 前检查该文件存在，缺失时直接终止打包。
- 发布版携带的是打包时的索引快照。更新远端索引后需要重新执行 Windows 打包；运行中的应用不会自动把它更新为最新版本。
- 这是发布资源而非普通用户缓存。若需要替换，应先退出应用，用新的完整 SQLite 文件替换，再重新启动；不要在后端查询期间覆盖文件。

实现：[`remote_mod_completion.py`](../backend/star_manager/services/remote_mod_completion.py)、[`build_remote_zipmod_index.py`](../scripts/build_remote_zipmod_index.py) 和 [`package.json`](../package.json)。

## 3. 前端和 HTTP 层缓存

### 3.1 工作台资料的 localStorage 回退缓存

存储键：`star-manager.workbench-profile`

- 位置是 Electron renderer 的 `localStorage`，由 Chromium 按应用用户数据目录保存，代码没有自定义文件路径。
- 内容只有 `authorId` 和 `workspacePath`，用于设置文件不可写或迁移期间的工作台资料回退。
- Electron 的 `settings.json` 是规范持久化来源，localStorage 不是工作台项目清单的主存储。
- 清除 renderer 的站点数据只会丢失这个回退值；重新选择作者/工作区即可恢复。不要把 `settings.json` 当缓存清理。

实现：[`App.vue`](../src/App.vue)、[`main.cjs`](../electron/main.cjs)。

### 3.2 卡片列表的前端状态

`App.vue` 只在当前 renderer 会话中保留当前目录已经返回的有效人物卡/服装卡/场景卡文件项、分页位置和目录树。切换目录或刷新会替换对应状态；服装卡有效性和轻量卡片名称由后端的 `clothes_card_index.sqlite` 持久化，前端本身不保存完整解析结果。三类卡片网格分别通过 `VirtualCharacterCardGrid` / `VirtualClothesCardGrid` 只创建视口附近的卡片 DOM，并通过 `LazyThumbnail` 的 IntersectionObserver 只请求视口附近图片；服装卡首批分页最多保留 96 条。

人物卡库模式在进入范围或刷新时将无标签全库轻量行存入现有 `cards` 状态；标签、收藏和缺失状态筛选只用前端 computed，不重发列表请求，也不丢弃未匹配行。切换到当前目录、游戏目录变化或刷新仍替换列表，外部文件改动需要刷新；这不是跨目录持久化缓存，重启 renderer 后消失。首次全库请求和新可见图片的预览加载成本仍存在。

### 3.3 卡片浏览滚动位置

- 位置是 `App.vue` 的 renderer 进程内状态，按 `character`、`clothes` 和 `scene` 分别保存人物卡、服装卡、场景卡浏览器的垂直 `scrollTop`；没有存储键，也不写入 `localStorage`。对应列表数组、分页偏移和加载标记同样只保留在当前 renderer 会话中。
- 三个卡片浏览器的实际滚动容器由 `CharactersView.vue` 注册到应用壳层；切换到开始游戏或其它页面前同步捕获当前位置，返回卡片管理页或切换卡片类型后，在异步列表和虚拟网格完成更新时多次恢复。虚拟网格不会在重新挂载时无条件置顶，目录切换则由目录选择操作显式清零对应类型的位置。
- 这段状态只属于当前应用 renderer 进程，刷新页面、renderer 重载或重启应用后自然清空；人物卡/服装卡/场景卡的数据库索引、源文件和解析缓存不受影响。

实现：[`CharactersView.vue`](../src/components/views/CharactersView.vue)、[`VirtualCharacterCardGrid.vue`](../src/components/VirtualCharacterCardGrid.vue)、[`VirtualClothesCardGrid.vue`](../src/components/VirtualClothesCardGrid.vue)、[`App.vue`](../src/App.vue)。

### 3.4 模组管理列表滚动位置

- `modSelectionAnchorId` 仅在 renderer 内存中保存模组 Shift 连选起点 ID；滚动追加记录时保留，退出多选、筛选/排序、重载、表头全选或起点移出列表后清空。按当前已加载记录的显示顺序选区间，不缓存或读取尚未加载的筛选结果；见[主布局](frontend-ui/main-layout.md#模组列表-shift-区间选择2026-10-29)。
- 物品顶部 Kind 类别导航（类别/子类别页面、分区、类别和 Kind）使用 localStorage 键 `star-manager.item-kind-navigation` 跨 renderer 重载及应用重启保存；只持久化这一组顶部导航状态，不包含搜索、作者、来源、状态或依赖筛选。读取时按当前类别表校验，旧值或损坏值回退默认。它是本地 UI 偏好，不属于数据库、游戏目录或可重建缓存；见[主布局](frontend-ui/main-layout.md#物品顶部-kind-导航状态持久化2026-11-01)。
- 模组详情页签 `modTab` 保留在 renderer 会话内，切换浏览模式或返回页面时复用，重载后默认为「详情」。物品详情和工具在同一页显示。见[主布局](frontend-ui/main-layout.md#物品详情与工具合并2026-11-20)。
- 位置是 `App.vue` 的 renderer 进程内状态，按 `mods` 和 `items` 分别保存模组浏览、物品浏览列表的垂直 `scrollTop`，没有存储键，也不写入 `localStorage`。两种浏览模式已加载的行数据、分页 `offset` / `hasMore` 和加载标记也属于同一份进程内状态。
- 页面切换期间由应用壳层的 `KeepAlive` 优先保留模组管理实例和实际滚动容器；`App.vue` 在切页前同步捕获已注册容器的 `scrollTop`。刷新页面或重启应用后，这段内存状态会自然清空。
- 列表异步加载、浏览模式切换和应用视图返回时由应用壳层再次尝试恢复；模组浏览仍复用在途加载，物品浏览离开时取消在途列表读取并保留已加载批次，返回后只重新加载缺失的可视页；首屏未完成时释放 loading/reset 锁并允许重新请求。筛选重载或数据库内容变化时，浏览器会按新的内容高度自然限制滚动位置。
- 物品 `itemPageRequests`、已加载页集合、稀疏记录数组和空闲预取计时器仅驻留 renderer 内存。滚动时取消可视范围前后各一页之外的在途读取；空闲 500ms 后后台单路补齐，离页、筛选重置或游戏目录变化停止并取消。取消不清除已经返回的记录，也不删除任何缩略图缓存；取消页不进入已加载集合。Electron 的 requestId/AbortController 表按 renderer 隔离并在请求结束/窗口销毁时释放，HTTP 断开使后端中断对应查询。详见[主布局的取消协议](frontend-ui/main-layout.md#物品可视区请求取消与空闲预取2026-10-27)。
- `itemDatabase.total` 属于当前物品查询的分页状态，仅由 `/mods/items` 查询及显式重置维护；`/mods/database` 的全库计数只更新统计字段，不能覆盖它，否则迟到汇总会令预取重建错误长度的稀疏数组并清掉已加载页。缺库/全库为空仍统一清理；见[删除后空白竞态修复](frontend-ui/main-layout.md#删除后返回物品列表偶发空白2026-11-14)。
- 应用重启不会影响模组数据库、筛选条件来源或游戏目录，只会让列表滚动位置回到初始位置。

实现：[`ModsView.vue`](../src/components/views/ModsView.vue)、[`App.vue`](../src/App.vue)。

### 3.5 人物卡标签目录的 Vue 进程内缓存

前端 `App.vue` 的 `cardTagCatalog` 保存当前游戏目录的标签列表，打开标签弹窗或筛选器时复用，切换游戏目录后失效。它不落盘，刷新页面或重启 renderer 后消失。

### 3.6 mannequin FBX 模板 Promise 缓存

[`modelPreviewAssets.js`](../src/modelPreviewAssets.js) 的 `mannequinTemplatePromises` 按 URL 缓存 FBX 加载 Promise，使同一 renderer 内多个模型预览共享一次模板加载。加载失败会删除对应键；刷新页面或关闭应用后消失。

### 3.7 HTTP/Chromium 资源缓存

后端 `send_bytes()` 和 `send_file()` 对图片、GLB、FBX 等资源返回：

```text
Cache-Control: public, max-age=604800, immutable
ETag: 基于文件修改时间和大小
Last-Modified: 文件修改时间
```

适用资源包括：

- `/mods/thumbnails`
- `/library/cards/image` 的原图和标准预览
- `/mods/models/<file>.glb`
- `/mods/mannequin/body.fbx`

实际缓存由 Electron/Chromium renderer 管理，不在 `<runtime>` 下。人物卡封面修改后，前端会把 `image_version` 加到 URL 作为 cache-buster；其它资源主要依靠稳定生成键和 ETag。应用没有自定义的 HTTP 缓存清理接口。

Electron 还可能在默认 user data 目录维护 `Cache`、`Code Cache`、`GPUCache` 等平台目录；当前 `main.cjs` 没有自定义位置或主动清理逻辑。这些是 Electron 平台缓存，不应与后端 runtime 缓存混在一起登记。

当前 renderer 代码没有使用 `sessionStorage`、IndexedDB 或 Cache Storage 作为应用数据缓存。

## 4. Python 进程内缓存

以下缓存不写入磁盘，生命周期通常不超过一次任务或一次 HTTP 请求：

| 缓存 | 位置/用途 | 生命周期 |
| --- | --- | --- |
| `_AIS_CARD_CACHE` | `card_parser.py` 读取 `ais_card_cache.json` 后的进程内字典 | Python 后端进程生命周期；退出时 flush dirty 状态 |
| `UnityThumbnailBundleCache.bundles` | 同一建库任务内复用已解析的 Unity3D 缩略图包 | 一次建库调用 |
| `ThumbnailSourceCache.results` | 同一建库任务内复用同一来源生成的缩略图结果 | 一次建库调用 |
| `model_preview.py` 的 transform matrix cache | 复用同一 Unity3D 预览转换中的世界矩阵 | 一次模型预览转换 |
| `model_preview.py` 的 texture cache | 复用同一模型预览转换中已导出的纹理 PNG | 一次模型预览转换 |
| `unity_preview.py` 的 ChaListData 材质行缓存 | 按原版列表路径、修改时间、大小和类别复用服装及 Kind 348 花纹行 | 后端进程内最多 64 项 |
| `github_mod_catalog.py` 的云端模组目录 | 复用通过校验的资源仓库 `catalog.json`；安装状态每次从当前游戏目录与本地索引计算 | 五分钟，页面手动刷新可立即更新；重启后重新获取 |

这些对象不能通过删除文件清理；重启相关进程即可释放。

## 5. 临时文件和诊断输出：不是缓存，但容易被误认

### 5.0 游戏物品探针快照

位置：`<HoneySelect2>/BepInEx/config/StarManager.GameItemProbe.items.json`，也可由探针的 `Output/SnapshotPath` 配置修改。

- 这是 `StarManager.GameItemProbe` 生成的只读诊断快照，不属于 Star Manager 的 Python/Electron runtime 缓存。
- 内容来自游戏运行时的 `ChaListControl`、`UniversalAutoResolver` 和当前角色坐标；刷新请求在 Unity 主线程执行。
- 文件会在探针周期刷新时覆盖，删除不会修改游戏资源、zipmod 或角色卡；停止游戏后可安全删除。
- `/api/items` 等回环 HTTP 接口直接读取进程内快照，快照文件主要用于离线检查和故障反馈。

| 路径/模式 | 用途 | 当前行为和清理边界 |
| --- | --- | --- |
| `<runtime>/thumbnail_uploads/preview-*.png` | HTTP 图片上传的短暂落盘文件 | 请求结束后在 `finally` 中删除；进程异常退出可能遗留，确认没有上传任务后可清理 |
| `<runtime>/star-manager.log` | 当前应用会话的主进程、renderer、任务及 Python 后端输出 | UTF-8，主实例每次启动覆盖旧文件，同次持续追加；第二次启动唤起已有窗口不覆盖，不参与缓存命中，详见[会话日志](frontend-ui/runtime-log-layout.md#日志页面移除与文件记录2026-11-14) |
| `<runtime>/thumbnail_profile.log` | 未进入数据库建库 profiling 会话时的缩略图性能记录 | 诊断日志，不参与缓存命中；没有通用轮转策略 |
| `<runtime>/thumbnail_profile.jsonl` | 最近一次数据库建库的详细缩略图 profiling | 每次建库开始时覆盖；诊断日志，不是缩略图数据，记录含 run ID |
| `<runtime>` 下的手工分析/解密/测试目录 | 脚本或人工操作产生的分析结果 | 当前维护应用没有统一目录管理，不能仅凭目录名推断为应用缓存 |

详细缩略图 profiling 使用固定的 `thumbnail_profile.jsonl`，避免每次增量或全量建库都留下一个新的带时间戳文件。建库开始时会截断并重写该文件，随后逐条追加本轮缩略图查找/提取结果；`build_start`、各条记录和 `build_end` 通过 run ID 关联。它只保留最近一次运行，旧版带时间戳的 JSONL 不会被自动迁移或删除。

代码内部还会创建系统临时目录、`.tmp` 文件和同目录替换文件，用于 Unity3D 解码、CSV/zipmod 原子写入和设置保存。这些是单次操作的安全写入中间物，不是长期缓存；不要把用户的 `.bak` 备份当作缓存自动删除。

## 6. 开发、测试和构建缓存边界

这些目录不属于用户运行时缓存，但在仓库开发环境中会出现：

| 路径 | 类型 | 说明 |
| --- | --- | --- |
| `__pycache__/`、`*.pyc` | Python 字节码缓存 | 可删除，运行测试或后端时会重新生成 |
| `.pytest_cache/`、`.mypy_cache/`、`.ruff_cache/`、`.coverage`、`htmlcov/` | 测试/静态检查缓存或报告 | 可删除，不影响应用运行数据 |
| `.npm-cache/`、`apps/.npm-cache/` | npm 下载缓存 | 可删除，但下次安装依赖会重新下载 |
| `apps/.dotnet-home/` | .NET CLI/NuGet 工具缓存 | 服务于 Card metadata 插件测试/构建，不属于用户运行时 |
| `apps/dist/` | Vite 构建产物 | 生成物，不是运行时缓存；`npm run build` 会重建 |
| `apps/build/`、`apps/release/`、`apps/release-packaged/`、`apps/extracted/` | PyInstaller/electron-builder 或提取产物 | 生成物，不是用户 runtime 缓存 |
| `apps/build/unity6-preview-builtin/`、`apps/build/unity6-preview/`、`apps/build/unity6-preview-sessions/`、`apps/build/unity6-preview-source-check/`、`apps/build/unity6-preview-reference/`、`apps/build/unity6-preview-smoke-*`、`apps/build/unity6-preview-samples-*` | 当前及历史 Unity 6 Built-in 构建、只读提取副本/请求/报告/截图、请求路径检查、XRM 静态摘要与 Player 验证输出 | 关闭预览器后可删除，开发或打包需重新生成当前 Player。模型切换时释放临时实例材质、服装合成 RT 和只读打开的花纹包。源码和验证边界见 [Unity 6 原生预览器](unity6-native-preview.md) |

`node_modules/`、`backend/.vendor/`、依赖包和工作台导出目录也不是应用缓存：它们分别是依赖/运行资源或用户明确生成的输出，不能套用缓存清理规则。

## 7. 清理决策速查

| 目标 | 风险等级 | 建议 |
| --- | --- | --- |
| `card_previews/` | 低 | 旧版卡片缩略图副本，新版后端启动时清理 |
| `ais_card_cache.json`、`clothes_card_index.sqlite`、`model_previews/`、`unity_texture_preflight/` | 低 | 停止相关进程后可删除，再按需自动生成；普通预览会话正常退出即清理，Unity 预检缓存跨启动保留 |
| `thumbnails/` | 中 | 可重建，但删除后需重建/重新提取以恢复 SQLite 路径指向的文件 |
| `thumbnail_uploads/`、旧 profiling 日志 | 低 | 确认没有运行中的任务后清理 |
| `unity3d_open/`、`unity3d_preprocessed/` | 中 | 先确认外部工具和工作台写回流程结束；它们可能是用户下一步操作的输入 |
| `star_manager.sqlite` | 高 | 先备份，优先使用应用内重建；不要把成就等本地状态当作缓存丢弃 |
| Electron `Cache`/`Code Cache`/`GPUCache` 或 renderer storage | 中 | 只在排查页面缓存问题时清理；会清除 localStorage 回退值，应用没有自己的清理按钮 |

新增缓存时至少登记：名称、默认路径、是否持久化、缓存键、源数据、失效条件、是否自动清理、删除后的恢复方式，以及对应实现文件。
