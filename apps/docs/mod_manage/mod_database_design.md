# 模组数据库设计

## 目标

模组数据库用于把本地游戏目录中的 zipmod 和模组物品整理为可查询的本地索引。

当前阶段按模组、物品和游戏原版资源三个索引域组织：

- `zipmods`：通过读取 zipmod 内的 `manifest.xml` 构建，记录模组级信息。
- `mod_items`：通过读取 zipmod 或解包目录中的 CSV 构建，记录物品级信息；也承载可识别的非物品资源登记，例如 kPlug 地图场景和 Studio 自定义物品。
- `builtin_items`：通过扫描当前游戏目录 `abdata/list/characustom/*.unity3d` 中的 `ChaListData` 和 `abdata/map/list/mapinfo/*.unity3d` 构建，记录原版服装、配饰以及具有有效 H 点位的地图及其缩略图/资源状态。

真实数据来源仍然是文件系统、zipmod、`manifest.xml` 和 CSV。数据库只保存扫描后的索引、解析状态和必要的定位信息，方便前端列表、搜索、筛选和详情展示。

## 存储建议

插件管理复用同一个 SQLite 文件，并使用 `bepinex_plugin_cache` 保存扫描缓存。每个游戏目录对应一条记录，包括启用/禁用形态 DLL、config/translation 文件指纹、完整插件 JSON 和扫描时间。路径、大小或修改时间变化时缓存自动失效；页面启停插件后先在当前列表更新状态，下一次扫描时通过新的指纹触发重扫。缓存只记录带有效 `BepInPlugin` GUID 的插件，不记录普通依赖程序集、core 或 patchers。

实现上建议使用 SQLite。

`zipmods`、`mod_items` 和 `builtin_items` 放在同一个 `star_manager.sqlite` 文件中，便于数据库状态、物品合并查询和迁移管理；服装卡文件有效性另使用 `clothes_card_index.sqlite`，不与模组物品表混用。

推荐运行时位置：

```text
用户数据目录/
`-- Star_Manager/
    `-- star_manager.sqlite
```

开发期可临时使用：

```text
apps/backend/runtime/star_manager.sqlite
```

数据库文件不应提交到仓库。

## zipmods 索引库

数据库内容版本写入 `database_metadata` 的 `database_version` 键，与代码中的 `DATABASE_BUILDER_VERSION`（当前 `3`，初始为 `1`）比较。版本缺失或不一致必须全量重建；schema 自动迁移与单模组索引不升级内容版本。前端提示、强制模式、失败重试及人物卡阶段提交边界见[数据库与构建器版本](mod_database_change_detection.md#数据库与构建器版本2026-11-07)。

### 数据来源

`zipmods` 只从 `manifest.xml` 和 zipmod 文件自身属性构建。

扫描范围：

```text
游戏目录/mods/**/*.zipmod
```

读取内容：

```xml
<manifest schema-ver="1">
	<guid>模组唯一ID</guid>
	<name>模组名称</name>
	<version>版本号</version>
	<author>作者</author>
	<description>描述</description>
</manifest>
```

### 建议字段

```text
id                  本地数据库 ID，自增
guid                manifest.xml 中的 guid
name                manifest.xml 中的 name
version             manifest.xml 中的 version
author              manifest.xml 中的 author
visibility          public / private / ''（未比对），按云端有效 GUID 索引判断
mod_types_json      构建器识别的类型数组 JSON：normal / uncensor / shader / studio；未识别为 []
file_path           zipmod 绝对路径
relative_path       相对 mods 目录的路径
file_name           zipmod 文件名
item_count          该 zipmod 下解析出的物品总数，可由 mod_items 汇总回填
file_size           zipmod 文件大小
modified_at         zipmod 文件最后修改时间
unity3d_status      missing / not_in_mod / in_mod / ''
unity3d_not_in_mod_count 物品引用资源不在当前 zipmod 内的数量
unity3d_in_mod_count    物品引用资源在当前 zipmod 内的数量
unity3d_in_game_count   需要从游戏目录补入的数量
unity3d_other_mod_count 由其它 zipmod 提供的数量
unity3d_missing_count   缺失 unity3d 引用的数量
unity3d_error       unity3d 诊断摘要
unity3d_compression    当所有依赖 Unity3D 类型一致时的兼容摘要；混合类型为空
unity3d_uncompressed_count  Unity3D 无压缩包数量
unity3d_lzma_count          Unity3D 使用 LZMA 包数量
unity3d_lz4_count          Unity3D 使用 LZ4/LZ4HC 包数量
unity3d_other_count        Unity3D 使用其它 Bundle 压缩方式包数量；当前包括 flags=4 的 LZHAM，以及 5–63 的保留/自定义值
unity3d_unknown_count      Unity3D 头部损坏、受保护或无法识别的包数量
scan_status         ok / missing_manifest / invalid_manifest / read_error / stale
scan_error          扫描失败原因
last_scanned_at     最近扫描时间
created_at          首次入库时间
updated_at          最近更新时间
```

### 工作室模组（2026-11-25，构建器版本 3）

`studio` 表示至少有一条有效登记，且归档中的物品和地图登记全部为 Studio ItemList 物品（`__studio_item__`）或工作室地图（`__map_scene__`）。类型复用现有注册表解析。角色物品、本体 MapInfo、解码或着色器声明、注册表解析错误均排除该分类。有效的工作室登记可以引用外部资源，资源是否存在仍由原有诊断判断。构建器版本 `3` 全量重建旧库时将分类写入现有类型字段，适用于主包和重复包。

### 模组类型入库（2026-11-07，构建器版本 2）

**背景与根因**：解码/着色器类型原先仅在打开详情时由前端请求 manifest 判断，没有进入数据库，普通模组也没有明确分类。用户要求构建器先按模组用途分类。

**识别规则**：`read_manifest()` 一次解析 XML，在 `ManifestData.mod_types` 中记录分类，只检查顶层节点的精确名称，不依赖节点文本、文件名、描述或 CSV 数量。

| 类型代码 | 显示名称 | 判定 |
| --- | --- | --- |
| `uncensor` | 解码模组 | 含 `KK_UncensorSelector` |
| `shader` | 着色器模组 | 含 `MaterialEditor`、`AI_MaterialEditor`、`HS2_MaterialEditor` 中任意一种 |
| `normal` | 普通模组 | manifest 可解析，且不含上述特殊节点 |

同时命中两类特殊节点时保存 `["uncensor", "shader"]`，不再加 `normal`；多个着色器节点只计一个类型。manifest 缺失、XML 无法解析或压缩包不可读时保存 `[]`，错误仍由原扫描状态表达，不能误归普通模组。

**持久化与复用**：`zipmods.mod_types_json` 和 `duplicate_zipmods.mod_types_json` 使用 JSON 数组，默认 `[]`；旧库自动增列但不猜测旧记录类型。全量、新增/修改文件、单模组入库均写入分类；未变文件从 SQLite 恢复 `ManifestData.mod_types`，重复文件保留自身类型，成为主记录时不会继承原主文件类型。列表及写回响应的 `zipmod` 对象以 `mod_types` 字符串数组返回。详情“模组类型”直接读取该数组，显示三类名称，空数组显示 `-`，不再为展示类型额外打开 zipmod。

**版本与边界**：版本 `2` 首次持久化模组类型。类型是模组级元数据，CSV 物品数沿用物品索引。列表筛选使用 `mod_type` 单值参数，按 JSON 数组成员在统计和分页前过滤，可组合作者、状态及使用情况。解码和着色器共存的模组可命中任一对应选项。未识别的 `[]` 仅显示在全部类型。UI 与验证见[模组类型筛选](../frontend-ui/main-layout.md#模组类型筛选2026-11-07)。

**验证结果**：新增后端类型测试 8 项，覆盖三类/别名/混合类型、精确顶层节点、坏 manifest、列表及 manifest 响应、增量复用与类型变更、重复缓存成为主记录、旧 schema 与版本 1 升级、单模组索引；与已有定向回归合计 68 项通过。前端实际计算属性和详情模板 3 项及既有回归合计 98 项通过，生产构建通过。用户提供的 BDSM_BODY_D1、Glitch Shader、FurShader 三个真实包使用隔离副本建库，分别得到 `uncensor`、`shader`、`shader`；原包和用户实际数据库未修改。未进行完整 Electron 窗口实机目视验证。

### 唯一性

推荐以 `guid` 作为 zipmod 的业务唯一定位。zipmod 可能因为整理、分类或用户手动移动而改变所在文件夹，但 `manifest.xml` 中的 `guid` 不应改变；扫描到相同 `guid` 时，应更新该记录的当前位置、文件名、大小、修改时间和扫描状态，而不是创建新的 zipmod 记录。

`file_path` 表示当前文件位置，只用于打开文件、重扫和诊断，不作为 zipmod 的业务唯一键。

### 建库后的公开 / 私有标记（2026-10-20）

- **问题背景与根因**：原建库流程只保存本地 manifest、物品和资源诊断，没有记录本地模组是否出现在云端模组库中。
- **解决方案**：`remote_mod_index.py` 共享云端索引路径、只读连接和 GUID 标准化规则。全量、增量（包括本地文件完全未变的快速路径）建库完成后，比对 `runtime/remote/remote_zipmod_index.sqlite` 的 `remote_zipmods`；只接受 `present = 1 AND manifest_status = 'ok'` 的记录，GUID 去首尾空白并忽略大小写。命中写 `zipmods.visibility = 'public'`，未命中写 `private`；无有效 manifest GUID 的内部 `__invalid__:` 记录按未命中处理，stale 记录不参与。
- **单模组边界**：`index_single_zipmod()` 只查询并更新目标模组的公开性，不扫描或更新其它本地模组。相同 GUID 的不同文件名、版本共用公开性，判定不比较文件哈希或版本。
- **迁移与异常**：旧 SQLite 自动增加 `visibility` 列，初始为空；云端索引缺失、损坏或表结构不兼容时保留所有原标记，新记录保持空值，UI 显示“未比对”，不会把索引故障当成全库私有。本地建库继续完成，任务统计 `remote_visibility` 返回 `unavailable` 和错误原因。正常返回 `public`、`private`、`updated` 数量，耗时写入 `timings.remote_visibility_ms`；`database_write_skipped` 仍只表示复用了本地模组/物品记录。
- **展示**：列表 API 返回独立字段 `visibility`，模组详情显示“公开 / 私有 / 未比对”；列表的独立“公开性”列已按用户要求移除，不改变后台标记及既有正常、警告、错误诊断状态。
- **验证结果**：新增 `test_mod_visibility.py` 的 8 项测试通过，覆盖 GUID 标准化、重复云端 GUID、非当前/无效条目、空索引、索引缺失/损坏/结构不兼容、旧库迁移、全量与无变动增量刷新、单模组更新和列表字段。远端补全 8 项、单模组索引 1 项测试通过；`npm run build`、`npm run check:python` 和 `git diff --check` 通过。使用开发期实际云端库只读抽取 GUID、在内存本地库验证公开命中成功，本次全远端 GUID 集合比对约 18ms（仅该次测量，不作为性能保证）。已有 `test_mod_database*.py` 共 88 项中 7 项 Unity3D 测试仍失败；禁用本次新增比对函数后重跑仍是同样 7 项，期望旧的资源状态或错误文案，与工作区原有的不可读 Unity3D 判定改动有关；本次不改该判定。
- **适用边界**：以应用已有的云端索引快照为准，不新增联网爬取、上传、下载或云端库刷新；“私有”表示当前有效云端索引未收录，不是对授权或发布范围的判断。

### Unity3D 压缩方式检测

**问题背景**：建库原先只检查 `.unity3d` 是否存在、是否能由 UnityPy 读取，无法回答模组资源使用无压缩、LZ4 还是其它 Unity Bundle 压缩方式。排查大包读取速度和受保护资源时，需要把这个信息和资源状态同时保留下来。

**根因**：UnityFS 头部 flags 的低六位只描述块目录信息的压缩方式；实际资源数据块在解压后的 block-info 中各自有 flags。原扫描路径只读取 CSV 引用和 ZIP 目录，没有解析这些字段。

**解决方案**：每次实际准备一个 zipmod 进行建库时，先解析 CSV 中真正被物品引用的 `.unity3d`，读取头部和压缩后的 block-info，不加载 UnityPy 资产对象。以实际数据块 flags 的低六位为准：`0` 记为 `none`，`1` 记为 `lzma`，`2`/`3`（LZ4/LZ4HC）记为 `lz4`，`4–63` 记为 `other`，缺失标准头或读取失败记为 `unknown`。因此目录信息使用 LZ4 而资源数据未压缩的包会记录为 `none`，LZMA 也不会归入其它压缩。明细写入 `zipmod_unity3d_dependencies`，每个依赖单独保存压缩类型和读取状态：成功识别并读取的包为 `readable`，文件存在但损坏、受保护或无法识别的包为 `unreadable`，找不到文件的包为 `missing`；三种状态分别展示为“可读”“不可读”“缺失”。只要任一 CSV 实际引用的 Unity3D 依赖为 `unreadable`，对应物品的 `unity3d_status` 就是 `error`，所属 zipmod 的 `unity3d_status` 也就是 `error`，错误信息统一以“Unity3D 读取异常，请修复”开头；缺失缩略图缓存本身仍是 `thumbnail` 异常。旧的 `zipmods` 汇总字段只作为兼容数据，多种类型时不再写入统一压缩值。

**验证结果**：后端测试覆盖 UnityFS flags 的无压缩、LZ4 和其它压缩分类；Python 源码编译检查通过。模组详情“物品”页签通过 `/mods/zipmods/:id/unity3d-dependencies` 显示每个依赖的文件名、压缩类型和可读状态，接口不返回用于展示的路径。

**适用边界**：压缩类型描述的是 Unity Bundle 外层 block compression，不是 zipmod 外层 ZIP 的 Store/Deflate 方法，也不解码纹理内部格式。`other` 代表已读到可识别的 Unity Bundle 格式但未落入 0/1/2/3 的类型，当前 flags=4 是 Unity 的 LZHAM（项目内 UnityPy 标记为未实现），5–63 视为保留或自定义值；旧版 UnityRaw/UnityWeb 头部无法按 UnityFS flags 解析时也归入 `other`。自定义保护层、截断头或未识别的 bundle 记为 `unknown` 并标记不可读；不存在的资源单独标记缺失。检测只对本次建库实际处理的主索引 zipmod执行，不会替重复 GUID 的非主文件建立独立主记录。

### 未压缩 Unity3D 模组警告

当 `unity3d_uncompressed_count > 0` 且 `item_count > 0`、`file_size / item_count > 10 * 1024 * 1024` 时，模组列表状态显示为 `警告`，并纳入警告、全部异常和数据库警告计数；正常筛选会排除这类模组，状态筛选提供 `unity3d_uncompressed` 入口。物品数为 0 时不参与平均大小计算。诊断页从 `zipmod_unity3d_dependencies` 列出对应的可读 Unity3D 文件名。该警告只说明资源未使用 Bundle block compression 且模组平均物品体积较大，不代表资源缺失或不可读，也不会自动改写 zipmod。

可建立索引：

```text
unique(guid) 

index(file_path)
index(guid)

可用下拉列表选择：
index(author)

待选考虑：
index(scan_status)
```

如果扫描时发现多个文件拥有相同 `guid`，应记录为重复模组状态或诊断项，由前端提示用户处理。后续如果需要识别“同一模组的多个版本”，可基于 `guid + version + file_size/content_hash` 增加版本视图或重复项明细表。

### 重复模组处理

建库时如果发现多个 zipmod 拥有相同 `guid`，应只让其中一个进入 `zipmods` 主索引并参与 `mod_items` 解析，其余文件记录为重复模组诊断项。

推荐处理规则：

```text
1. 按 guid 分组收集扫描到的 zipmod。
2. 每个 guid 选择一个主记录写入 zipmods。
3. 同 guid 的其它文件不写入 zipmods 主记录，不解析 mod_items。
4. 将重复文件路径、文件名、版本、大小、修改时间记录到重复诊断中。
5. 前端在模组管理或运行日志中提示用户处理重复模组。
```

主记录选择优先级：

```text
1. 优先选择 file_path 与数据库中已有记录一致的文件，避免每次扫描来回切换主记录。
2. 如果没有已有记录，优先选择 modified_at 最新的文件。
3. 如果 modified_at 相同，优先选择 file_size 更大的文件。
4. 如果仍无法区分，按 file_path 字典序选择第一个，保证结果稳定。
```

重复模组不应直接覆盖主记录，也不应合并它们的 `mod_items`。否则同一 `guid + item_id` 会出现来源冲突，物品数量和缩略图缓存也会变得不稳定。

如果后续需要保留重复项详情，可增加轻量诊断表：

```text
duplicate_zipmods
```

建议字段：

```text
id                  本地数据库 ID，自增
guid                重复的 manifest guid
primary_zipmod_id   当前进入 zipmods 主索引的记录 ID
file_path           重复 zipmod 绝对路径
relative_path       相对 mods 目录的路径
file_name           zipmod 文件名
version             manifest.xml 中的 version
author              manifest.xml 中的 author
file_size           文件大小
modified_at         文件最后修改时间
reason              duplicate_guid
created_at          首次发现时间
updated_at          最近更新时间
```

初版也可以先不建 `duplicate_zipmods` 表，而是把重复项写入扫描结果和运行日志；但不要把重复文件静默忽略，必须能让用户看到哪些文件重复。

## mod_items 索引库

### 数据来源

`mod_items` 只从 CSV 的实际数据行构建。

扫描范围：

```text
zipmod 内的 abdata/list/**/*.csv
解包模组目录下的 abdata/list/**/*.csv
```

Studio 自定义物品额外扫描 `abdata/studio/info/**/ItemGroup_*.csv`、`ItemCategory_*.csv` 和 `ItemList_*.csv`，包括 `info` 下的作者子目录和更深层子目录。适配器先建立 Group/Category 映射，再解析 ItemList；英文工具表头和游戏原生日语表头均支持，日语的 `管理番号`、`大きい項目`、`中間項目`、`名称`、`マニフェスト`、`バンドルパス`、`ファイルパス` 分别映射为 `ID`、`BigCategory`、`MidCategory`、`Name`、`Manifest`、`Bundle`、`Object`；作者工具的 `id`、`categoryId`、`subcategoryId`、`name`、`assetBundlePath`、`prefabPath` 分别映射为 `ID`、`BigCategory`、`MidCategory`、`Name`、`Bundle`、`Object`。`グループ番号` / `カテゴリー番号` / `名称` 映射为 Group/Category 的 `ID` / `Name`。Studio 行统一写入 `kind = __studio_item__`、`item_domain = studio`，作为物品库单一一级“Studio”类别。`BigCategory` / `MidCategory` 仅用于详情显示，不参与筛选、排序或角色服装依赖匹配。

此外，扫描器识别 `abdata/studio/info/kPlug/Map_kPlug.csv` 中以 `MAPMOD` 标记的地图登记行，以及 `abdata/map/list/mapinfo/*.unity3d` 本体地图信息包：

- 仅有 kPlug 注册时写入 `kind = __map_scene__`，即“地图 / 工作室”。
- 仅有 `mapinfo` 信息包时写入 `kind = __game_map_scene__`，即“地图 / 游戏本体”。
- 两类特征同时存在时只写入一条 `kind = __game_studio_map_scene__`，即“地图 / 本体 + 工作室”。

地图条目的 `MainAB` 保存场景或地图信息 `.unity3d` 路径。没有声明 `ThumbAB` 时，缩略图状态为 `ready`，前端使用地图默认图；声明了 `ThumbAB` 时会尝试提取真实缩略图，资源缺失或读取失败则保留 `missing`/`error` 状态，前端仍显示地图默认图并保留异常提示。

CSV 通常结构：

```csv
元信息1,,,,,
元信息2,,,,,
元信息3,,,,,
ID,Kind,Possess,Name,MainManifest,MainAB,MainData,ThumbAB,ThumbTex
100001,0,1,物品名称,abdata,作者/主资源.unity3d,资源名,作者/缩略图资源.unity3d,thumb
```

扫描器同时兼容部分作者工具生成的 UTF-16 LE（带 BOM）CSV。此类文件可能在表头前使用“类别编号 + 作者”等无列名元信息行，例如 `247`、`assetboye`，随后才是 `ID,Kind,Possess,Name,...` 表头。建库时会自动识别 UTF-16；前置元信息不计入物品数，第一行类别编号作为 `mod_items.kind`，数据行的 `Kind` 列不替代该类别编号。

每一条实际数据行表示一个物品。一个模组内可能有多个 CSV，一个 CSV 可能有多条实际数据行。一个模组的物品总数等于该模组下所有 CSV 实际数据行数量之和。

元信息行和字段表头行不计入物品总数。

### builtin_items 原版资源索引

原版索引按选定游戏目录建立独立 `game_dir_key`，从 `abdata/list/characustom/*.unity3d` 读取 `ChaListData` 的类别、local item ID、名称、主资源和缩略图引用；同时读取 MapInfo 的地图编号和场景引用，并精确检查场景包中的 `HPointList`/`HPoint` MonoScript。带有效 H 点位的地图使用 `category_no = __game_map_scene__`、`item_domain = map`，地图编号存入 `map_no`/`item_id`。缩略图写入同一运行时缩略图目录；原版行在物品查询中以 `source_type = builtin`、作者/来源 `游戏本体` 返回，不拥有 zipmod GUID 或 `zipmod_id`。

人物卡和服装卡的 Coordinate 依赖会按 `CategoryNo + ID` 查询该表；`id = 0` 空槽位及当前游戏目录没有索引记录的 ID 不显示为原版依赖。原版条目不会参与 zipmod 使用状态筛选或远程模组补全。

地图条目额外保存 `map_state`、`is_outdoors`、`h_point_count`、`h_point_list_status` 和 `mapinfo_source`。MapInfo 重复地图编号按索引包加载顺序覆盖；没有有效 `HPointList` 与 `HPoint` 的场景不会入库。地图可在物品浏览的地图筛选中和模组地图混合显示，详情只读但支持场景模型预览。

### 建议字段

```text
id                  本地数据库 ID，自增
zipmod_id           关联的 zipmods.id
zipmod_guid         冗余保存 zipmods guid，便于诊断和跨库查询
zipmod_author       模组作者，辅助索引
csv_path            记录当前物品信息保存在模组文件夹的哪个csv中
item_id             CSV 的 ID 字段 
kind                CSV 元信息第一行的列表类别值，只记录白名单类别
item_domain         mod / studio / map；Studio 物品使用 studio，原版地图使用 map
map_no              原版 MapInfo 的地图编号，普通物品为空
map_state           原版 MapInfo 的 State 值
is_outdoors         原版 MapInfo 的户外标记
h_point_count       场景中精确识别到的 HPoint 组件数量
h_point_list_status HPointList 识别状态及列表数量
mapinfo_source      原版地图对应的 MapInfo 索引包
studio_group_id     Studio ItemList.BigCategory，普通物品为空
studio_group_name   Studio ItemGroup 映射得到的名称，普通物品为空
studio_category_id  Studio ItemList.MidCategory，普通物品为空
studio_category_name Studio ItemCategory 映射得到的名称，普通物品为空
name                CSV 的 Name 字段 （物品在游戏中的名字）
main_manifest       CSV 的 MainManifest 字段 （unity3d文件根路径）
main_ab             CSV 的 MainAB 字段 （unity3d文件路径）
main_data           CSV 的 MainData 字段 （unity3d中该物品模型的名字，用以索引）
tex_ab              CSV 的 TexAB 字段 （附加贴图 Unity3D 文件路径）
thumb_ab            CSV 的 ThumbAB 字段 （缩略根路径）
thumb_tex           CSV 的 ThumbTex 字段 （缩略图路径或资源索引）
thumbnail_cache_path 提取后的缩略图缓存路径
thumbnail_status    ready / missing / error，表示缩略图缓存状态
thumbnail_error     缩略图提取失败或缺失原因
unity3d_status      in_mod / not_in_mod / missing
unity3d_source      game_abdata / other_zipmod / ''
unity3d_error       unity3d 文件定位失败或回退说明
parse_status        ok / missing_header / short_row / parse_error
parse_error         解析失败原因
created_at          首次入库时间
updated_at          最近更新时间
```

### Kind 类别映射

`kind` 字段来自 CSV 表头前的元信息第一行，表示该 CSV 列表的物品类别。注意：CSV 表头中的 `Kind` 字段可能只是行内标记，不作为本项目的物品类别。构建 `mod_items` 时不做类别白名单过滤，凡是 CSV 的实际物品行都写入 `mod_items`；以下列表只用于已知类别的展示映射。

| 分组 | 类别 | Kind |
| --- | --- | --- |
| 男 mod | 上衣 | `140` |
| 男 mod | 下衣 | `141` |
| 男 mod | 手套 | `144` |
| 男 mod | 鞋子 | `147` |
| 角色 | 脸模 | `210` |
| 角色 | 脸部肌肤 | `211` |
| 角色 | 脸部皱纹 | `212` |
| 角色 | 肌肤 | `231` |
| 角色 | 肉感 | `232` |
| 女 mod | 上衣 | `240` |
| 女 mod | 下衣 | `241` |
| 女 mod | 内衣 | `242` |
| 女 mod | 内裤 | `243` |
| 女 mod | 手套 | `244` |
| 女 mod | 裤袜 | `245` |
| 女 mod | 袜子 | `246` |
| 女 mod | 鞋子 | `247` |
| 头发 | 后发 | `300` |
| 头发 | 前发 | `301` |
| 头发 | 鬓发 | `302` |
| 头发 | O | `303` |
| 角色 | 人体彩绘 | `313` |
| 角色 | 眉毛 | `314` |
| 角色 | 睫毛 | `315` |
| 角色 | 眼影 | `316` |
| 角色 | 美瞳种类 | `317` |
| 角色 | 眼睛高光 | `319` |
| 角色 | 口红 | `322` |
| 角色 | 乳头 | `334` |
| 角色 | 阴毛 | `335` |
| 角色 | 图案 | `348` |
| 饰品 mod | 头部 | `351` |
| 饰品 mod | 耳朵 | `352` |
| 饰品 mod | 眼镜 | `353` |
| 饰品 mod | 脸部 | `354` |
| 饰品 mod | 脖子 | `355` |
| 饰品 mod | 肩部 | `356` |
| 饰品 mod | 胸部 | `357` |
| 饰品 mod | 腰部 | `358` |
| 饰品 mod | 后背 | `359` |
| 饰品 mod | 胳膊 | `360` |
| 饰品 mod | 手部 | `361` |
| 饰品 mod | 脚 | `362` |
| 饰品 mod | 腹部下 | `363` |
| 姿势 | 男姿势 | `500` |
| 姿势 | 女姿势 | `501` |

实现时保留原始 `kind` 数字，并在查询或前端展示时映射为类别名称。未知 `kind` 不丢弃，应以原始数字显示；即使数据行里的 `Kind` 字段是已知数字，也不能覆盖元信息第一行的列表类别。

### 唯一性

推荐用 `zipmods.guid + kind + csv_path + item_id` 定义唯一物品。`zipmods.guid` 标识物品所属模组，`item_id` 对应 CSV 的 `ID` 字段，`csv_path` 保留列表来源。Studio 的多个 ItemList 可以复用局部 ID，且所有 Studio 项共用 `kind = __studio_item__`，因此不能省略 `csv_path`。

```text
unique(zipmod_guid, kind, csv_path, item_id)
```

`csv_path` 用于记录该物品来自哪个 CSV，作为来源定位和唯一性的一部分。若扫描时发现同一 `zipmod_guid + kind + csv_path + item_id` 出现在多行中，应记录为重复物品状态或诊断项，由后续规则决定保留哪一条。

缩略图缓存是 `mod_items` 的派生字段，不单独建立缩略图数据库。构建数据库时根据 `thumb_ab` 和 `thumb_tex` 提取缩略图，缓存到运行时缩略图目录，并把缓存地址写入 `thumbnail_cache_path`。如果提取失败，不应阻断 `mod_items` 入库，而是写入 `thumbnail_status` 和 `thumbnail_error`。

Studio 物品建库时读取自身包中 QAB 命名的 PNG，成功后写入 `thumbnail_status = ready` 和 `thumbnails/studio/` 缓存路径，列表返回普通缩略图 URL。单物品详情“工具 → 补全工作室缩略图”使用当前 3D 预览截图，写回工作室 PNG 而不修改 CSV，并更新目标行；总览全库补全按钮已移除。没有可用图片仍为 `not_applicable` 和占位图，不计入缩略图异常或告警；不从 Unity3D 材质猜测预览图，详见[工作室缩略图](standard_mod_structure_record.md#单物品使用-3d-预览截图2026-11-17)。

可建立索引：

```text
unique(zipmod_guid, item_id) 唯一索引
-----------------------------------
选中zipmod时，列出，或者查看关联物品：
index(zipmod_id) 同一mod下的所有物品
-----------------------------------
可以用下拉列表选择
index(zipmod_author) 同一个作者的所有物品
index(kind) 同类物品索引
-----------------------------------
可以用搜索栏搜索
index(name) 物品在游戏内的名字
-----------------------------------
index(parse_status) 待考察是否纳入索引
```

## 两个索引库的关系

`zipmods` 是模组级主索引，`mod_items` 是物品级明细索引。

关系：

```text
zipmods.id 1 ---- N mod_items.zipmod_id
```

前端展示模组列表时，主要查询 `zipmods`。

前端展示某个模组包含的物品时，查询：

```sql
select *
from mod_items
where zipmod_id = ?
order by csv_path, csv_row_number;
```

刷新模组物品总数时，使用：

```sql
select count(*)
from mod_items
where zipmod_id = ? and parse_status = 'ok';
```

然后回填到：

```text
zipmods.item_count
```

## 扫描流程

### 全量扫描

```text
选择游戏目录
-> 扫描 mods/**/*.zipmod
-> 对每个 zipmod 读取 manifest.xml
-> 按 guid 分组，识别重复模组
-> 为每个 guid 选择一个主记录
-> 将重复模组写入诊断项或运行日志
-> 写入或更新 zipmods
-> 只扫描主记录 zipmod 内的 abdata/list/**/*.csv
-> 找到 CSV 表头
-> 逐行写入 mod_items
-> 汇总 mod_items 数量回填 zipmods.item_count
-> 标记不存在于本次扫描结果中的旧记录为 stale
```

单个 zipmod 的 ZIP 解压失败不得中断整次建库。`ZipFile()` 能打开但成员解压失败时，应跳过损坏成员、保留可读 CSV/Studio 物品，并在无法继续解析该 zipmod 时把它记为 `read_error`，然后继续处理其余模组。

### 单个 zipmod 重扫

```text
定位 zipmods.id
-> 重新读取 manifest.xml
-> 更新 zipmods
-> 删除该 zipmod_id 下旧的 mod_items
-> 重新解析 CSV 并写入 mod_items
-> 回填 item_count
```

单个 zipmod 重扫建议放在一个事务中。若重扫失败，保留旧数据并把 `scan_status` 或 `parse_status` 更新为错误状态。

### 增量判断

初版可通过以下字段判断是否需要重扫：

```text
guid
file_path
file_size
modified_at
```

如果 `guid` 已存在但 `file_path` 改变，视为同一 zipmod 被移动，更新路径并根据 `file_size` 和 `modified_at` 判断是否需要重新解析 CSV。如果 `file_path`、`file_size` 和 `modified_at` 都未变化，可以跳过 manifest 和 CSV 解析。

后续如果需要更稳，可以增加 `content_hash`，但哈希大文件会增加扫描时间。

## CSV 表头识别

CSV 前几行可能是元信息，不能假设第一行就是表头。

推荐识别方式：

```text
从上到下读取 CSV
找到同时包含 ID 和 Name 的行
将该行视为字段表头
表头之后的非空行视为实际数据行
```

如果表头中存在 `ThumbAB`、`ThumbTex`、`MainAB`、`MainData`，则按字段名读取；如果字段缺失，对应值为空，并记录 `parse_status` 或诊断信息。

## 当前 API

数据库状态：

```text
GET /mods/database?game_dir=
```

返回数据库是否存在、数据库路径、`zipmods` 总数、`mod_items` 总数和当前所选游戏目录的 `builtin_items` 总数。前端进入模组管理或刷新列表时必须先调用该接口；传入 `game_dir` 才会把该游戏目录的原版物品计入统计：

- 数据库不存在时，不加载列表，提示用户创建数据库。
- 数据库存在但对应模组/物品表计数为 0 时，提示数据库为空，要求选择有效 HS2 目录后重建；原版索引为空并不阻止模组物品列表显示。

Zipmod 列表：

```text
GET /mods/zipmods?offset=0&limit=200&author=&status=
```

当前前端首批加载 200 条 zipmod；滚动接近底部时按相同 limit 继续加载。返回结构包含 `rows`、`offset`、`limit`、`total`、`has_more` 和当前筛选条件。`status=normal` 表示扫描正常、无重复 GUID、没有缺失或外置 `.unity3d`；`status=abnormal` 表示存在任一异常。

筛选项：

```text
GET /mods/zipmods/authors
```

物品列表：

```text
GET /mods/items?offset=0&limit=500&search=&kind=&author=&status=&source=&game_dir=
GET /mods/items?zipmod_id=<zipmod_id>&offset=0&limit=1000
```

接口默认 `limit=500`，但当前前端每次请求 256 条，并使用表格/紧凑网格虚拟渲染可见窗口。首次请求带 `include_total=1`，后续分页带 `include_total=0`，依靠 `has_more` 判断是否继续加载；后续响应可以不计算 `total`，以避免每次滚动重复执行总数查询。`source=mod` 只返回 `mod_items`，`source=builtin` 返回当前 `game_dir` 的原版条目，`source=all` 合并两类来源。模组详情的“物品” tab 使用 `zipmod_id` 查询当前模组的关联物品，并展示缩略图、物品名、Kind 映射和状态。`search` 同时匹配名称、物品 ID、GUID、类别和来源路径；`status` 当前支持 `ready`、`error` 和 `thumb`。

筛选项：

```text
GET /mods/items/filters?game_dir=
```

缩略图：

```text
GET /mods/thumbnails?path=<encoded_thumbnail_cache_path>
```

该接口只允许读取运行时缩略图缓存目录下的文件。`thumbnail_status = ready` 时前端显示缓存图；缺失或错误时显示稳定占位。

扫描任务：

```text
POST /tasks  { task_type: "build_mod_database", payload: { game_dir } }
GET  /tasks/:task_id
```

创建数据库前后端都会校验游戏目录。后端会拒绝无效 HS2 目录，避免生成空数据库。前端顶部进度条下方显示建库提示：

- `请选择有效目录后点击重建`
- `正在创建数据库，请稍等`
- `数据库已创建`

诊断与修复：

```text
GET  /mods/zipmods/<id>/diagnostics
POST /mods/zipmods/<id>/repair-unity3d
POST /mods/zipmods/<id>/update-author
POST /mods/zipmods/<id>/cleanup-duplicates
POST /mods/zipmods/<id>/delete
POST /mods/items/<id>/import-thumbnail
POST /mods/items/<id>/delete
```

这些接口会直接改写 zipmod 或删除文件，调用侧必须走高风险确认或清晰的单项确认流程。

未压缩 Unity3D 诊断项使用特殊路径 `__unity3d_uncompressed__` 调用同一个修复接口。后端会校验该模组满足未压缩警告阈值，只处理 `zipmod_unity3d_dependencies` 中可读且实际存在于当前归档的 `compression = 'none'` 成员；每个 UnityFS format 6 成员会用 LZMA 重新构建后原子替换，随后重扫模组并更新 SQLite 依赖压缩统计。无法处理的成员进入 `skipped`，全部无法处理时不会改写归档。

2026-10-20 起，单项/批量重压缩共用的编码器默认使用固定 **128 KiB 字典**，覆盖 128 KiB payload 块和独立 block info 流；继续使用 NORMAL/BT4/123。字典大小按 Unity LZMA properties 写入每个流，既有大字典文件仍按自身头部解码；不改索引字段、迁移或接口，也不会主动重压缩已压缩资源。背景和隔离对照见[批量重压缩实测](bulk_unity3d_repack_benchmark.md)。

### 重压缩持久恢复记录（2026-10-20）

`init_db` 幂等创建 `unity3d_repack_recovery`，以 `zipmod_id` 为主键并外键关联 `zipmods(id) ON DELETE CASCADE`。字段为 `file_path`、`source_sha256`、`output_sha256`、`details_json`、`created_at`；JSON 保存已压成员、成员错误和压缩前后大小。它是文件写回与 SQLite 之间的恢复意图，不是可丢弃索引缓存。

临时 ZIP 的成员数量/名称、CRC、目标 UnityFS payload 和目录通过验证且源文件指纹不变后，先提交恢复记录，再原子替换归档。索引重扫需保持物品数和可接受的扫描状态；索引写入与删除恢复记录在同一 SQLite 事务中提交，失败回滚索引并保留意图。

单项修复和批量修复使用同一进程内锁及同一恢复逻辑。再次提交同一模组时，先于警告阈值判断检查恢复记录：输出 SHA-256 命中只重扫索引，原始 SHA-256 命中清除未执行替换的意图并重试，路径或指纹不符则拒绝修改并保留记录。旧版本没有恢复记录但索引仍标未压缩时，也会检测归档实际压缩方式，避免重复压缩已处理成员。当前无启动自动恢复或其它模组写回流程的全局互斥；记录不会保留完整旧包，也不承诺断电时的文件系统持久化。

任务按包隔离预期错误，单包部分成员未处理返回 `partial` 和 `member_skipped`，不伪装完整成功。详细结果契约见[前后端接口](../backend-interface.md)，故障回归与真实副本验证见[批量重压缩实测](bulk_unity3d_repack_benchmark.md)。

当前实现还提供：

```text
GET  /plugins?game_dir=&search=&category=&offset=&limit=&refresh=
POST /mods/items/<id>/model-preview
POST /mods/items/<id>/open-unity3d
POST /mods/items/<id>/export-unity3d
POST /mods/items/<id>/export-thumbnail
GET  /mods/models/<file.glb>
GET  /mods/mannequin/body.fbx
```

这些资源预览和导出接口不改变数据库源记录；Unity3D 导出使用复制模式，模型缓存、缩略图缓存和插件扫描缓存都属于可重建运行时数据。完整 HTTP/task payload 以 `apps/docs/backend-interface.md` 为准。

## 当前后端模块

```text
apps/backend/star_manager/
|-- core/
|   |-- card_metadata.py
|   |-- card_parser.py
|   |-- character_profile.py
|   |-- coordinate_card.py
|   `-- zipmod_utils.py
|-- services/
|   |-- achievements.py
|   |-- builtin_database.py
|   |-- card_database.py
|   |-- card_library.py
|   |-- game_item_probe.py
|   |-- model_preview.py
|   |-- mod_database.py
|   |-- mod_database_assets.py
|   |-- mod_database_core.py
|   |-- mod_database_queries.py
|   |-- plugin_library.py
|   |-- remote_mod_index.py
|   |-- remote_mod_completion.py
|   |-- sims4_workbench.py
|   |-- trash.py
|   `-- mod_workflow.py
|-- tools/
|   `-- mod_sorter.py
`-- utils/
    `-- binary_reader.py
```

职责划分：

- `mod_database.py`：模组数据库兼容门面，继续导出既有 public API，并保留 `build_database` / `replace_mod_items` 主流程，避免破坏 `server.py`、`bridge.py` 和开发脚本的旧导入路径。
- `mod_database_core.py`：共享常量、数据模型、SQLite schema、迁移辅助、时间戳和 metadata 工具。
- `mod_database_queries.py`：数据库状态、zipmod/物品列表、筛选项、GUID 查找和 zipmod 导出等读写边界较轻的查询/导出接口。
- `mod_database_assets.py`：zipmod 扫描、manifest/CSV 解析、Unity3D 引用诊断、缩略图提取、CSV/zip 写回、模组修复和删除类操作。
- `builtin_database.py`：扫描和刷新当前游戏目录的 `builtin_items` 原版资源索引，提取原版缩略图并执行资源可用性检查。
- `card_library.py`：读取 `UserData/chara` 目录树、过滤 AIS PNG、生成标准化人物卡预览。
- `game_item_probe.py`：向游戏侧探针发送状态查询和物品装配请求，并校验 mod/native 的类别与槽位映射。
- `plugin_library.py`：扫描 BepInEx DLL 元数据，并将带有效 GUID 的结果缓存到同一个 SQLite 文件。
- `model_preview.py`：读取 item 的 MainAB 生成运行时 GLB，或准备可供外部工具打开的 Unity3D 文件。
- `achievements.py`：维护本地成就表，不参与资源索引。
- `sims4_workbench.py`：调度 Sims 4 Package 的 LOD0 FBX/PNG 导出和可选 Blender T-Pose 固化。
- `mod_workflow.py`：执行人物卡依赖搜索、模组提取和整理任务。
- `remote_mod_completion.py`：查询远程索引、并发下载候选 zipmod、校验后原子安装并触发单文件索引。
- `remote_mod_index.py`：共享只读云端索引连接和 GUID 标准化，建库后刷新本地模组公开性，云端索引故障时保留旧值。
- `trash.py`：管理人物卡和模组的 runtime/trash 清单、恢复和永久删除。
- `bridge.py`：管理异步任务状态，把 HTTP `POST /tasks` 映射到业务服务。

## 当前实现边界

当前已经实现：

- 从 `manifest.xml` 建立 zipmod 主索引，并把重复 GUID 放入 `duplicate_zipmods`。
- 从 CSV 实际数据行建立 `mod_items`，记录解析、缩略图和 MainAB Unity3D 状态。
- 从游戏原版 `ChaListData` 建立按游戏目录隔离的 `builtin_items`，并将原版资源合并到物品浏览和 Coordinate 依赖匹配。
- 从游戏原版 MapInfo 和场景包建立带有效 `HPointList`/`HPoint` 的 `__game_map_scene__` 地图记录，提取可用缩略图并支持只读场景模型预览。
- 统计 zipmod 物品数、Unity3D 汇总、缩略图问题和角色卡依赖使用关系。
- 支持 GUID、名称、作者、物品名称、Kind、状态和使用关系查询。
- 物品浏览支持 `mod`、`builtin` 和 `all` 来源；当前前端以 256 条分页请求配合 `include_total`/`has_more` 增量加载。
- 单个坏 zipmod、坏 CSV 或不可读资源只记录错误，不中断整个扫描。
- 角色卡数据库、BepInEx 插件缓存和本地成就复用同一 SQLite 文件。

当前仍未实现或不作为数据库保证的能力：

- 通用内容哈希去重；变动检测仍以路径、文件大小和修改时间为主。
- AssetStudio helper 尚未成为主扫描路径；Unity3D 读取主要使用 UnityPy/内置诊断流程。
- 数据库不是源文件备份，也不保存完整 zipmod/PNG 二进制内容。

## Unity3D resource status

`mod_items` stores the resolved state of item main and texture `.unity3d` resources:

```text
unity3d_status      in_mod / not_in_mod / missing / error
unity3d_source      game_abdata / other_zipmod / ''
unity3d_error       diagnostic details, such as the missing main resource path or provider information
```

Status meanings:

- `in_mod`: the required `MainAB` resource can be found inside the current zipmod under `abdata/`; an absent `TexAB` is tolerated, and a `MainAB` or `TexAB` found in the game's shared `abdata/chara/00` through `abdata/chara/60` directories does not change this status. Direct resource-image fallbacks inside the zipmod remain supported.
- `not_in_mod`: the resource is absent from the current zipmod. `unity3d_source = game_abdata` means it is found in the selected game's `abdata/` outside the shared `chara/00`–`60` range and remains eligible for “补入 Unity3D”; `unity3d_source = other_zipmod` means another zipmod provides it and the provider is shown in diagnostics. The diagnostic repair action counts provider CSV references: `copy_from_other_zipmod` preserves a provider file still used by provider items, while `move_from_other_zipmod` removes an unreferenced provider file after transferring it.
- `missing`: a required `MainAB` resource cannot be found in either the zipmod or the selected game directory's `abdata/`. A missing `TexAB` alone does not produce this status.
- `error`: any CSV-referenced `MainAB`, `TexAB`, or `ThumbAB` exists but is not readable as a Unity3D bundle (`zipmod_unity3d_dependencies.read_status = unreadable`). The error message starts with `Unity3D 读取异常，请修复` and applies even when the unreadable path is thumbnail-only.

The resource check runs in three stages: current zipmod, selected game directory, then the indexed contents of other zipmods. `MainAB` is required. A missing `TexAB` is treated as an optional compatibility reference and does not set `unity3d_status = missing/error`. If an external `MainAB` or `TexAB` is under `abdata/chara/00` through `abdata/chara/60`, it is treated as a shared game resource and does not create a diagnostic. Otherwise, a game-directory hit and an other-zipmod hit both use `unity3d_status = not_in_mod`, with `unity3d_source` distinguishing the source. Every present CSV-referenced Unity3D is checked for readability; an unreadable `MainAB`, `TexAB`, or `ThumbAB` sets `unity3d_status = error`. Missing thumbnail-only resources remain thumbnail issues.

### Item display status

The renderer maps each item row to one of these display states:

- `error`: `unity3d_status` is `missing` or `error`, or the CSV row parse status is not `ok`.
- `thumb`: the item is parsed and its main Unity3D resource is not missing/error, but `thumbnail_status` is empty or not `ready` / `ok`.
- `ready`: the item is parsed, its main Unity3D resource is usable, and `thumbnail_status` is `ready` / `ok`.

This means a missing `ThumbAB` bundle or missing `ThumbTex` asset can mark the item as `thumb`; an existing but unreadable Unity3D dependency always marks the item as `error`, including a thumbnail-only `ThumbAB`.

### Zipmod-level Unity3D summary

The same status is also summarized onto `zipmods` so the mod library can filter or apply actions without querying every item row:

```text
zipmods.unity3d_status          error / missing / not_in_mod / in_mod / ''
zipmods.unity3d_not_in_mod_count number of item rows whose resource is outside the current zipmod
zipmods.unity3d_in_mod_count    number of item rows whose unity3d_status is in_mod
zipmods.unity3d_in_game_count   number of external game-directory resources that require attention
zipmods.unity3d_other_mod_count number of item rows provided by other zipmods
zipmods.unity3d_missing_count   number of item rows whose unity3d_status is missing
zipmods.unity3d_error           first Unity3D missing/error diagnostics, joined for display
```

Summary priority is `error` > `missing` > `not_in_mod` > `in_mod` > empty. An external game-directory resource increments `unity3d_in_game_count`, and a resource supplied by another zipmod increments `unity3d_other_mod_count`; both sources are counted as zipmod warnings.

`unity3d_missing_count` counts item rows with a missing required `MainAB` resource. It does not count missing `TexAB` references or missing thumbnail-only `ThumbAB` resources; thumbnail problems are represented by thumbnail issue counts. Present but unreadable dependencies are counted through the `error` summary status.

### TexAB dependency compatibility

**问题背景**：部分发型模组（例如 Sakuraba 风格的 CSV）除了 `MainAB` 主 Mesh 包，还通过 `TexAB` 引用外部贴图 Unity3D 包。实际资源中，`TexAB` 可能只是公共头发资源、兼容占位包或由 `MainAB` 自带纹理替代；把所有缺失 `TexAB` 都判为错误会把仍能正常显示的发型模组误报为异常。

**解决方案**：CSV 解析器继续保存 `TexAB` 引用，但状态判定将缺失 `TexAB` 视为可选依赖；资源检查按“当前 zipmod → 游戏目录 → 其它 zipmod”三步执行。位于游戏公共 `abdata/chara/00`–`60` 目录的外部 `MainAB` 与 `TexAB` 不产生异常；即使公共路径的实际文件由其它 zipmod 提供，也按共享资源处理，不把模组标成警告。其它游戏目录位置的外部资源和其它 zipmod 提供的非公共路径资源统一标记为 `not_in_mod`，再用 `unity3d_source` 区分来源；provider 资源进一步按 provider CSV 是否仍引用该文件选择复制或剪切补入。`MainAB` 仍按必需主资源处理，但公共目录中的本体资源视为正常。

批量补入任务会按诊断结果处理仅存在于游戏 `abdata` 且不在公共 `chara/00`–`60` 范围内的 `MainAB` 或 `TexAB`；同一个外部资源源文件被多个选中 zipmod 共用时，会分别复制到各 zipmod，并保留游戏目录中的源文件。

**验证结果**：回归测试覆盖 `TexAB` 字段解析、缺失 `TexAB` 不产生错误、公共 `chara/60` 路径豁免、公共目录由其它 zipmod 提供时仍按正常处理、公共目录外游戏资源的 `not_in_mod/game_abdata` 状态，以及其它 zipmod 提供资源的 `not_in_mod/other_zipmod` 状态和提供者展示。

**适用边界**：当前只把字段值以 `.unity3d` 结尾的 `TexAB` 作为外部贴图引用；缺失 `TexAB` 不作为错误，公共目录范围仅按 `chara/00`–`chara/60` 的目录名识别，且该范围对 `MainAB` 和 `TexAB` 均适用。`ThumbAB` 仍按缩略图字段解析，但只要其 Unity3D 文件存在且不可读，也会升级为 Unity3D 错误。扫描仍按 CSV 引用定位，不会把 mod 内未被引用的孤立 `.unity3d` 自动计入。

### Studio 物品不计入模组缩略图缺失（2026-09-17）

- 背景：包含工作室物品的 zipmod 会被标成警告，并出现在“缩略图缺失”筛选中；用户截图中 `milk217b021` 关联物品只有 Studio 条目，仍被记为缩略图问题。
- 根因：物品浏览和诊断已经把 `item_domain = studio` 排除在缩略图问题外，但模组列表的 `thumbnail_issue_count`、`status=thumbnail/warning/abnormal` 仍把 Studio 的 `not_applicable` 当成缺失。
- 解决方案：模组级缩略图计数和筛选统一忽略 Studio 物品；纯 Studio 模组不再因此进入警告或缩略图缺失筛选。
- 验证结果：`StudioItemQueryTests` 覆盖 zipmod 计数和 `thumbnail/warning/normal` 筛选；相关查询测试通过。
- 适用边界：只影响模组级缩略图问题统计与筛选。真实缺少缩略图的服装/头发等物品仍会标记警告。

### Zipmod display and filter status

作者是否缺失以去除首尾空白后的数据库原始值为准。`/mods/zipmods` 返回 `author_missing`，前端不得根据显示兜底文字判断缺失；实际填写的 `未知作者`、`位置作者` 等非空值不触发作者警告。

The renderer maps each zipmod row to a display state:

- `错误`: `scan_status` is `missing_manifest`, `invalid`, or `invalid_manifest`; or `unity3d_status` is `missing` / `error`; or `unity3d_missing_count > 0`.
- `警告`: author is empty; or `unity3d_not_in_mod_count > 0` (including `game_abdata` and `other_zipmod`); or `unity3d_uncompressed_count > 0` with `item_count > 0` and `file_size / item_count > 10 MiB`; or there are duplicate zipmods for the same GUID; or `thumbnail_issue_count > 0`. Studio items (`item_domain = studio`) are not counted as thumbnail issues.
- `正常`: `scan_status = ok` and no earlier error/warning condition matched.
- `读取失败`: `scan_status = error`.
- `已失效`: `scan_status = stale`.

Backend zipmod list filters use similar but not identical query groups:

- `status=normal`: `scan_status = ok`, author is present, no duplicate GUID, no thumbnail issue items, no missing/error Unity3D, and no `in_game`/`not_in_mod` Unity3D references.
- `status=abnormal`: any non-`ok` scan status, empty author, missing/error Unity3D, any Unity3D resource outside the current zipmod, duplicate GUID, or thumbnail issue item.
- `status=warning`: empty author, any Unity3D resource outside the current zipmod, an uncompressed Unity3D dependency in a mod whose average item size is greater than 10 MiB, duplicate GUID, or thumbnail issue item. A zero-item mod does not participate in this average-size check.
- Thumbnail issue filters and `thumbnail_issue_count` ignore Studio items: their optional PNG previews do not define resource completeness.
- `status=error`: `scan_status = missing_manifest`, `unity3d_status = missing/error`, or `unity3d_missing_count > 0`.
- `status=read_error`: the zipmod scan cannot read a manifest GUID, including missing `manifest.xml`, invalid manifest XML, missing/empty `<guid>`, or unreadable/bad zip files. This replaces the older separate `missing_manifest` and `read_error` filter entries in the UI.
