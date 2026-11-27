# 游戏物品运行时探针

## 2026-10-25：完整物品目录扫描阶段耗时日志

背景：完整目录扫描在 Unity 主线程执行，包含 UniversalAutoResolver 记录读取、原生物品列表读取、当前状态/场景读取、JSON 序列化和快照写盘。此前日志只有物品数和 UAR 记录数，无法判断启动卡顿具体来自哪一个阶段。

解决方案：在每次首次扫描或手动 `/api/refresh` 后记录一次阶段耗时。日志新增 `timingMs` 字段，分别记录 `uarRead`、`uarIndex`、`itemList`、`current`、`context`、`json`、`snapshotWrite`、`buildTotal` 和包含快照写盘的 `captureTotal`，单位为毫秒。计时只观察现有流程，不改变 Unity API 的线程边界或扫描调度。

验证结果：使用当前 HS2 安装引用执行 `dotnet build tools/star-manager-game-item-probe/StarManager.GameItemProbe.csproj --configuration Release -p:GameDir="E:\\game\\HoneySelect 2 DX - TSYMQ"`，0 个警告、0 个错误；`npm run stage:plugins` 已将 0.9.6.0 Release DLL 同步到内置插件目录；`git diff --check` 通过。日志仍只在完整扫描发生时输出，不增加常规每帧日志量。此次未启动游戏，因此尚未取得真实硬件上的阶段耗时样本。

适用边界：`buildTotal` 表示目录构建和 JSON 序列化耗时；`captureTotal` 还包含发布快照和同步写盘耗时。计时不能区分 Unity 内部资源加载的更深层耗时，也不能替代不同硬件上的启动性能对照。

## 2026-10-21：Star Manager 自动安装缩略图插件并同步数据库路径

背景与根因：`StarManager.ThumbnailCache` 0.3.2 需要读取本次 Star Manager 实例使用的 `runtime/star_manager.sqlite`，原安装说明要求人工填写 `BepInEx/config/star.manager.thumbnailcache.cfg` 的 `DatabasePath`。Star Manager 原有自动安装只覆盖三个 companion DLL，也没有把应用运行目录传给插件安装器；换目录或使用另一个发行实例时，配置容易指向旧数据库或保持空值。

解决方案：将 `StarManager.ThumbnailCache.dll` 纳入四个内置插件的版本/哈希安装清单与 Release 暂存。Electron 主进程用与后端启动相同的 `runtimeDir()` 计算数据库路径，并在选择或恢复游戏目录时创建/更新 `BepInEx/config/star.manager.thumbnailcache.cfg` 的 `[Cache] DatabasePath`。只更新该键、保留其余设置；路径未变化时不写文件。配置目标是符号链接时拒绝写入。

验证结果：`npm run test:electron` 全部 22 项通过，覆盖新 DLL 安装、旧 DLL 替换、禁用后缀保留、首次创建配置、DLL 无变化时更新中文数据库路径、其他字段和 UTF-8 BOM/CRLF 保留、相同路径不重写、缺区段/键补齐和配置目标不是文件时返回失败。`npm run build`、`node --check electron/main.cjs`、`git diff --check` 与发布输入检查通过；构建仍有既有 lottie eval 和大 chunk 提示。`stage:plugins` 已将 DLL 暂存到 Electron Builder 输入目录，缩略图 DLL 与用户指定 Release 产物 SHA256 相同：`9ECCF30747087944E0E07C7A005A2D4041119AF2EEE432BF7C95C1AA0C5770A6`。本次未重新打包应用、启动游戏或写入实际游戏目录。

适用边界：路径指向当前应用实例的默认 `runtime/star_manager.sqlite`，与打包版 EXE 同级或开发版 `apps/backend/runtime/` 一致；数据库尚未建好时仍会写入目标路径，插件自身继续在数据库不可用时保留游戏原生行为。手动复制 DLL 的用户仍需自行填写配置，应用自动同步只在 Star Manager 插件安装检查期间执行。

## 2026-10-21：缩略图缓存运行时统计与调度优化 0.3.2

背景：0.3.1 已经消除了已知 GDI+ 崩溃路径，但运行日志只能分别看到后台解码和主线程上传，无法判断整个插件更新是否产生慢帧、同一图片是否反复解码，也没有区分可见结果与预取结果的上传顺序。短时间离开列表时，旧的按帧闲置淘汰还可能造成不必要的重复解码；原生 provider 失败的条目在重新淘汰后也可能再次读取。

解决方案：0.3.2 增加整段 `Update()` 的次数/累计/平均/最大耗时及至少 16ms 慢帧计数，并单独统计 SetData 绑定/预取耗时；缓存线程记录实际成功解码数、总耗时及包含版本和路径的相同 key 的重复解码（含解码后过期结果，不含原生 PNG/JPEG provider）。主线程缓冲和并发队列合计仍最多 4 张结果，按当前可见绑定优先上传；复用可见 key 集合和销毁对象列表，移除每帧绑定快照与多次线性需求查询。纹理淘汰仅在超过预算或 4096 条目时执行，活动绑定固定驻留；原生回退失败按 key 保留最多 2048 条、默认 30 秒冷却，过期的可见失败条目自动重试，取消不计失败。新增失败阶段计数与单条 bundle 字节复用（默认 32 MiB CPU 内存，独立于 GPU 预算）：校验路径/成员/大小/时间，每次给 CAB 改写返回独立副本，避免污染复用数据。F8 清除冷却和字节复用，文件变化也使字节复用失效；失败条目最多仍需等待剩余冷却时间。正常卸载补充 final 统计，原生崩溃不能保证输出。

验证结果：0.3.2 Release 构建通过，0 警告/0 错误；现有 SQLite/WAL、队列、WIC PNG/JPEG、200 次双线程解码、取消、安全上限和实际游戏 IL 验证通过；新增可见优先随滚动变化、容量内保留/LRU顺序/可见与在途固定驻留、冷却到期/容量/刷新、字节复用不可变性、同大小源文件替换、读限制与取消验证通过。`npm run build` 通过，仍有既有 lottie eval 和大 chunk 提示。新策略尚需完整游戏会话观察，关注 `maxUpdateMs`、`slowUpdateFrames`、`redecoded`、`nativeReadReuse` 与画面空白率；本轮没有游戏内前后对照帧时间，不能据隔离测试宣称帧率提升。

安装记录：确认 HoneySelect2 未运行，已将 0.3.2.0 安装到 `E:/game/HoneySelect 2 DX - TSYMQ/BepInEx/Plugins/StarManager/StarManager.ThumbnailCache.dll`；安装文件与 Release 产物 SHA256 均为 `9ECCF30747087944E0E07C7A005A2D4041119AF2EEE432BF7C95C1AA0C5770A6`。0.3.1 旧文件按原 SHA256 备份至工作区 `apps/tmp/thumbnail-cache-before-0.3.2/`，未放入游戏插件扫描目录。新增配置项首次启动由 BepInEx 生成，既有参数保持不变。

## 2026-10-21：缩略图后台 GDI+ 崩溃修复 0.3.1

背景与根因：修复 ZIP 依赖后，19:19:58 的 Unity 崩溃报告 `Crash_2026-10-21_111950874/error.log` 记录 `0xC0000005`；崩溃线程的栈为 `gdiplus!GdipLoadImageFromStream → System.Drawing.Image.FromStream → ThumbnailImageDecoder.Decode → ThumbnailCachePlugin.WorkerLoop`。崩溃前统计为 `queued=286 decoded=0 png=0 jpeg=0 nativeBusy=1`。证据将故障定位到插件在目标 Mono 中使用 GDI+ 的原生图片加载路径，不能归因于同时记录的 DLSS 信息。报告未记录当前图片路径，因此尚不能指认某张坏图，也未证明 GDI+ 内部具体缺陷；普通 .NET Framework 下的图片测试通过不能代替目标 Mono 验证。

解决方案：0.3.1 完全移除插件的 `System.Drawing` 引用，共用解码器改用 Windows WIC 内置 PNG/JPEG codec；采用复制输入的原生内存流和显式 COM ABI 调用，不使用托管流回调或 Mono COM 包装器。每次调用在线程内初始化/平衡 COM，并按依赖逆序释放接口与流。源文件头和安全上限继续预检；需要缩小时先预乘 alpha 过滤，再转回直通 alpha、底部起行 RGBA32。数据库缓存和 Sideloader 图片都覆盖；主线程继续只上传缩小后的 RGBA，2ms 预算仍不能抢占单次上传。SharpZipLib 读取及原有身份匹配修复保留。

验证结果：

- Release 构建通过，0 警告/0 错误；图片夹具通过 PNG/JPEG、伪扩展名、透明度、通道/方向、索引色、5000px 缩小、损坏图片、安全上限、取消及 200 次双线程解码。程序集依赖检查确认无 `System.Drawing` / `System.IO.Compression`；SQLite/WAL、队列及实际游戏 IL 检查继续通过。
- 实际数据库的 33,445 个路径审计：PNG=33,384、JPEG=61、旧限制超尺寸 PNG=98，缺失/无效=0。解码全部 JPEG、超尺寸 PNG 加确定性普通 PNG 抽样共 289 张，失败=0、缩小=207，后台累计 5,033.3ms、单张最长 126.3ms；这是隔离解码耗时，不是游戏帧时间。
- 新增 `validation/mono-smoke/` 和 `validation/run_mono_decoder_smoke.py`，在独立进程实际加载本机游戏 `MonoBleedingEdge/EmbedRuntime/mono-2.0-bdwgc.dll` 及 Managed 标准库。两个工作线程通过 175 张真实缓存图：PNG=114、JPEG=61、缩小=162，覆盖全部 JPEG、98 个超尺寸 PNG 和 16 个普通 PNG，无崩溃。未启动游戏。
- `npm run build` 通过，保留已有 lottie eval 与大 chunk 提示。修复 DLL SHA256：`C2097AA8B7230E31D59D418D26FC8B81ADB2E2EE021FCB1AE9E33E19CEF59978`。
- 已确认游戏未运行后，将 0.3.1.0 DLL 安装到 `E:/game/HoneySelect 2 DX - TSYMQ/BepInEx/Plugins/StarManager/StarManager.ThumbnailCache.dll`，安装文件与构建产物 SHA256 一致。旧 DLL 按原哈希备份到工作区 `apps/tmp/thumbnail-cache-before-0.3.1/`，未留在游戏插件扫描目录。

适用边界：目标 Mono 的隔离测试验证了解码互操作兼容性，尚未验证完整 Unity 会话中的纹理上传、画面、快速滚动、切换分类和第三方补丁共存。WIC 仍是进程内原生 codec；移除已知崩溃路径不等于证明任意损坏文件不会触发系统 codec 缺陷。安装 0.3.1 后需重启游戏，再观察 `worker WIC PNG/JPEG` 初始化日志和 `decoded/png/jpeg` 增长。

实机复核（2026-10-21 20:02）：`LogOutput.log` 记录 `Loading [Star Manager Thumbnail Cache 0.3.1]` 和 `images=worker WIC PNG/JPEG decode`。本次会话统计曾达到 `hits=1168 queued=973 decoded=2825 native=39 errors=13 ... png=2821 jpeg=4 resized=869 workerDecodeMs=7106.7 uploadMs=396.4 maxUploadMs=1.4 slowUploads=0`；没有 `Image preparation`、`Image upload`、WIC 解码错误，也没有新的 Unity 崩溃报告或 `GdipLoadImageFromStream`。`nativeFailed=13` 对应少量原生 bundle 被 Unity 拒绝、纹理缺失或没有可用 provider，属于回退资源问题，不是 WIC 缓存解码失败。日志还记录了 `AdditionalAccessoryControls` 的 `NullReferenceException`、XUnity 字体发现警告和 Modding API 退出事件异常，调用栈不经过本插件；退出时出现 `The game is quitting!`，进程已结束。

## 2026-10-21：修复缩略图缓存缺少 ZIP 程序集依赖导致全空白

背景与根因：用户重启游戏后打开角色制作器，新增 Warning 磁盘日志显示约 1,520 条插件警告；图像缓存准备和原生回退都报 `Could not load file or assembly 'System.IO.Compression, Version=4.2.0.0'`。累计统计仍为 `decoded=0 png=0 jpeg=0`，原生回退也无法开始成功。这不是 PNG/JPEG 内容错误，而是插件在后台读取普通图片文件时调用的 `NativeThumbnailSource` 类型还引用 `System.IO.Compression.ZipArchive`，使 Unity Mono 在实例化该类型时就因缺少程序集而失败。

解决方案：移除插件对 `System.IO.Compression` 的引用，并将 ZIP 成员查找、解压流读取改为游戏 Sideloader 已加载的 `ICSharpCode.SharpZipLib.Zip.ZipFile`。继续逐项精确匹配归档成员、拒绝重名成员，并在枚举和读取循环中响应取消；完整归档路径仍使用独立只读文件句柄。缓存 PNG/JPEG 与 ZIP 内原生缩略图都共用这一类型，因此同一依赖故障被一次修复覆盖。

验证结果：0.3.0 Release 构建成功，0 警告、0 错误；插件验证程序通过现有 PNG/JPEG、SQLite/WAL、队列和游戏 IL 检查。检查构建程序集引用只剩游戏可用的 `ICSharpCode.SharpZipLib 1.3.3.11` 与 `System.Drawing 4.0.0.0`，不再引用 `System.IO.Compression`。修复 DLL 已安装至游戏插件目录，和构建产物 SHA256 同为 `1540E82F277D043CB9B9EF62D0CA7FE649DEC6ABA8B9AB34AFF087C7A84D5E50`。失败日志中的 Warning 设置仍保留；游戏未运行，尚待新会话验证解码统计。

适用边界：修复只消除 Unity Mono 缺少 `System.IO.Compression` 对程序集加载和 ZIP 回退的阻断；不能据此断言全部物品已有有效缓存。后续新会话需观察 `decoded/png/jpeg` 是否增加及是否出现新的逐图错误；损坏归档、资源覆盖和缓存身份不匹配仍可能令个别项目回退失败。

## 2026-10-21：缩略图缓存运行时身份匹配修复 0.3.0

实机日志显示数据库和 UAR 均已加载，但 `hits=0 decoded=0 png=0 jpeg=0 errors=3716`，同时 `nativeStarted=1024 nativeFailed=1009`。逐条核对 UAR 与数据库后，`GUID + category + 原始 slot`、`category + localSlot`、`ThumbAB` 和 `ThumbTex` 均一致；失败原因是旧 `RuntimeCatalog.Match()` 还要求 Sideloader 当前 provider/archive 路径与数据库 `zip_path` 精确相同。建库路径和运行时路径的表示、归档重载时机并不稳定，这个 provenance gate 因此把有效缓存全部拒绝。

修复后，运行时索引只枚举 `UniversalAutoResolver.LoadedResolutionInfo`，将唯一的 `category + localSlot` 映射到数据库 `GUID + category + 原始 slot`，再核对规范化后的 `ThumbAB` 和 `ThumbTex`。重复 local mapping 标记为歧义并拒绝；没有 UAR 记录的原版项按空 GUID、类别和本地 ID 查询。Sideloader provider/archive 元数据不再是匹配硬条件，但 `CacheDatabase.Read()` 仍执行 zipmod 位于当前游戏 `mods/`、大小/修改时间新鲜、数据库状态有效、缓存文件存在和重复身份检查，因此没有绕过源文件安全边界。

验证结果：`StarManager.ThumbnailCache.csproj` Release 构建 0 警告/0 错误；验证程序通过 UAR 映射无 provider/archive 元数据仍可命中、`abdata/` 前缀规范化、错误 `ThumbAB`/`ThumbTex` 拒绝、原版匹配和重复 local mapping 拒绝，并继续通过既有 PNG/JPEG、队列、只读 SQLite、WAL 和游戏 IL 检查。构建产物 SHA256 为 `A7D51F8591BC184A5E4DC874079A587A7FD899F3793E037520034F3D376255E5`。

适用边界：本次修复已将同一 Release DLL 替换到当前游戏安装目录，但尚未重启游戏复核新统计。重启并打开角色制作器后，应看到 `decoded`、`png/jpeg` 和 `workerDecodeMs` 增长，缓存命中不应再被 provider/archive 路径条件整体压成零；损坏 ZIP、错误 manifest、CAB 冲突等对应物品仍可独立回退原生路径。

## 2026-10-20：缩略图缓存格式与后台解码修复 0.3.0

背景与根因：此前实机日志含 116 次至少 16ms 的 PNG 操作，最长 353.8ms；文件头检查发现 61 个 `.png` 实为 JPEG，另有 98 个 PNG 超过 4M 像素旧限制。旧代码虽后台读文件，仍在 Unity 主线程执行 `LoadImage` 并上传原尺寸图；2ms 预算只在操作之间检查，无法拆开一次解码。文件扩展名也不能代表实际格式。

解决方案（源码见 [插件 README](../tools/star-manager-thumbnail-cache/README.md)）：

- `ThumbnailImageDecoder` 在工作线程按完整 PNG 签名/IHDR 或 JPEG 标记/SOF 检查格式、段长度和尺寸；忽略扩展名。将源保护上限与输出尺寸分离：源图最多 32 MiB、32768 单边和 64M 像素，超限仍拒绝；默认按比例缩至最长边 256px，不放大小图，`ThumbnailMaxSide` 可设 64..512，重启生效。原图和 SQLite 保持只读。
- 使用游戏现有 `System.Drawing` / Windows GDI+ 后台解码、缩放、转换直通 alpha，生成底部起行 RGBA32。主线程只执行 `LoadRawTextureData`、`Apply(false,true)` 和 Sprite 创建；Sideloader 图片提供者也复用同一后台解码器，不存在隐藏的 `LoadImage` 分支。原生 bundle 路径保留已有异步 ZIP/Unity 加载行为。
- 每帧最多上传一张已解码图片；最多 4 张缓存 RGBA 暂存（默认最多 1 MiB，512px 配置最多 4 MiB），另有一个原生待完成结果和工作中的源图。256 个待处理需求之外，正在读/解码/等待上传的 key 也参与去重，可见需求持续更新时间，过期结果在解码前后丢弃。
- 后台快照中身份/版本/路径均未变化的缓存图片保留绑定，减少每 60 秒清空再赋图。原生失败项仍可在后续刷新后重匹配；F8 显式刷新也会重建运行时映射。源 zipmod 的大小/修改时间新鲜度、冲突身份和提供者检查没有绕过。
- 新日志分开记录 `png/jpeg/resized`、已上传图片的 `workerDecodeMs`、主线程 `uploadMs/maxUploadMs/slowUploads`，图片准备失败带路径。`nativeWallMs` 仍是异步墙钟延迟，不能解释为主线程 CPU 时间。

验证结果：

- 0.3.0 Release 构建成功，0 警告/0 错误。隔离验证通过 UTF-8、只读拒写、WAL、源文件变更、重复身份、原版迁移、队列优先级/在途合并/取消；PNG/JPEG 夹具通过透明度、通道顺序、上下方向、负 stride、索引色、5000×1000 缩至 256×51、不放大小图、损坏段/未知格式/文件及尺寸上限。IL 检查确认主线程路径不再调用压缩图片解码，后台解码器不引用 Unity；游戏 `SetData` 仍为 180→147 条指令，保留其他 UI 调用。
- 对已安装配置指向的 `apps/release/Star_Manager/runtime/star_manager.sqlite` 执行 `--audit-images` 只读审计：33,445 个实际文件中 PNG=33,384、JPEG=61、旧限制超尺寸 PNG=98，缺失和无效文件均为 0。全量解码全部 61 个 JPEG、98 个超尺寸 PNG，加确定性普通 PNG 抽样，共 289 张，失败=0，缩放=207；最长源宽/高分别为4096。测试的后台解码累计 11,348.0ms、最长 250.2ms，说明单次解码仍可能昂贵，但已不在 Unity 主线程。该耗时不包含真实游戏纹理上传，也不是帧率改善数据。
- `npm run build` 通过；保留已有 lottie `eval` 与大 chunk 提示。未安装到游戏或启动游戏实测。

适用边界：仅更新本仓库 `bin/Release/net472/StarManager.ThumbnailCache.dll`，版本 0.3.0；原安装包 0.1.0 与游戏目录 DLL 未同步。游戏画面、色彩空间/方向、快速滚动和帧时间仍需重启游戏加载新 DLL 后验证。2ms 仍不能抢占 GPU 上传、Sprite 创建、驱动或 Unity 异步请求完成阶段；源图解码本身不能中途抢占，只在前后检查取消，瞬时 CPU 解码内存独立于纹理软预算。源 zipmod 与数据库不一致的问题仍需正常增量重建，F8 不会替代建库。

## 2026-10-20：缩略图插件首次实机日志复核

背景：用户修正数据库路径后多次试用角色制作器，要求检查运行效果。本次只读检查游戏日志、已安装配置、现有数据库及源文件；未修改插件、游戏配置或数据库。当前 `BepInEx/LogOutput.log` 与 `%USERPROFILE%/AppData/LocalLow/illusion__HoneySelect2/HoneySelect2/output_log.txt` 均为同一次会话，最后写入时间为 2026-10-20 19:51:20；未找到这两个目录中的历史轮转日志，不能据此比较多次启动的收益。

已确认初始化成功：Unity 日志第 580 行记录 `Thumbnail cache ready`，数据库快照为 36,530 个候选身份、43 个歧义身份。最后一个 30 秒统计点（第 5209 行，不是退出总计）为 `hits=1782 queued=1327 decoded=2767 native=460 errors=16 stale=1057 entries=624 ownedMiB=135`。命中包含原生回退生成的 Sprite 复用及刷新后的重新绑定；解码包含预取和淘汰后重载，`queued` 只在部分入口创建条目时增长，因此这些数字不能直接组成缓存命中率。活动图片可超过 128 MiB 软预算；各采样点记录的最大值为 137 MiB。

耗时日志只记录单次操作至少 16ms 的样本。整份 Unity 日志包含 88 次慢原生操作，累计 58,758.1ms，其中 21 次超过 1 秒，最长 3,762.2ms；116 次慢 PNG 操作累计 3,490.5ms，最长 353.8ms。这是不同资源的截断样本，既不是完整平均耗时，也不能用二者相除宣称加速倍数。尚无禁用插件的同场景对照或完整帧时间记录。原生慢调用前常见 Sideloader 的 `Cannot stream ... loading to RAM instead`。

查明首要可行动根因：当前打包版数据库中 976 个已有可用缩略图记录的归档，其实际文件大小/秒级修改时间与数据库不一致，涉及 2,397 条候选模组物品记录；其余 9,698 个归档的 36,602 条候选记录吻合。这是源文件新鲜度检查，未继续扣除身份冲突、图片缺失或运行时提供者限制，不能作为运行时命中比例。逐一核对最慢的五个 sjjpl 模组（top100、top168、top185、top_236、top_yj_307_1），缓存 PNG 均存在且抽查尺寸为 256×256，但归档均已变小并于当天改写，数据库仍记旧大小/旧时间；`CacheDatabase.CurrentZip` 因此拒绝旧缓存。应先对当前配置指向的打包版数据库执行正常增量重建，重新验证变更模组；F8 仅重读数据库，不能更新这些记录，不应直接改时间/大小来绕过校验。

另外发现两类 PNG 校验警告：`Not a PNG cache file` 与 `PNG exceeds thumbnail decode limit`。对数据库 ready/ok 路径去重后的 33,445 个实际缓存文件只读检查文件头，发现 33,384 个 PNG 和 61 个 JPEG；JPEG 文件同样使用 `.png` 扩展名。98 个 PNG 超过插件单边 4096 或总像素 4,194,304 的限制。后端直接图像分支保留源字节，插件则只接收 PNG，存在真实格式不兼容，不能把所有警告都解释为缓存损坏。这些文件不一定均通过当前插件的源文件/身份检查，日志也没有打印失败文件路径，不能与本次 16 个错误计数一一对应。

`stale=1057` 表示结果已被淘汰或超龄，不是错图计数，但与较多解码一起表明预取/淘汰值得继续优化；当前代码每次数据库快照发布均重置绑定，缓存即使未变也会重新赋图，应评估按变化重绑。PNG 解码还会上传原尺寸图片，512/1024 乃至更大图片仍有主线程成本，应研究缩略图尺寸规范化或后台解码方案，不能仅提高每帧预算。

结论与边界：插件已经实机进入缓存读取和内存复用路径，但未达到稳定消除卡顿的目标。优先同步数据库、降低重复读取/解码并兼容真实缓存格式，再做同列表、同滚动路线的启用/禁用对照。此次仅完成运行效果诊断，不包含上述修复及画面正确性验收。

## 2026-10-20：独立缩略图缓存插件 0.1.0

用户选择直接使用现有数据库，已新增独立 `StarManager.ThumbnailCache` 插件工程：[源码、配置与验证说明](../tools/star-manager-thumbnail-cache/README.md)。此前讨论的导出清单只是候选设计，本版本没有新增磁盘索引，也没有添加后端 HTTP 接口。

问题根因是原生列表行绑定同步请求 bundle/纹理并反复创建 Sprite，已有 PNG 缓存无法自动被游戏利用。实现对当前 `SetData` 进行特征校验，只替换图片分支；后台使用 Windows 自带 SQLite 只读查询与 PNG 文件读取，主线程使用 Sprite 内存缓存、分帧解码和原生回退。类别/UAR 原始身份、缩略图引用及资源提供者无法唯一确认时保守回退。默认预算 128 MiB、每帧操作间预算 2ms、相邻预取 24 项、后台刷新 60 秒，F8 手动刷新。

数据库连接读取 WAL，一次事务批量读取后关闭，再验证缓存与源文件。仅接收当前游戏目录、源 zipmod 大小/时间戳吻合、状态有效且缓存存在的记录；数据库/图片同路径更新通过后台重查和大小/时间戳失效。原版缓存支持 `thumbnails/builtin/`；不复制历史外部缓存，不改写数据库。隐藏列表保留绑定以便重新显示时恢复，异步赋图核对当前 key；资源淘汰仅释放插件拥有的对象。

验证：当前游戏程序集 Release 构建 0 警告/0 错误；隔离数据库验证 UTF-8、只读拒写、WAL、重复身份、zipmod 变更、PNG 同路径更新和原版路径迁移；队列验证优先级、去重、取消、容量上限；实际 `SetData` IL 从 180 条变为 147 条，原始图片加载和 Sprite 创建移除，其他 UI 调用及分支有效。已有数据库只读抽查读出 38,899 个合格身份、42 个冲突身份，单次后台查询/文件核验约 1.7 秒；这个数字不是实机缓存命中数或游戏提速结果。

适用边界：Windows 10/11、BepInEx 5、当前 HS2 Sideloader、`HoneySelect2.exe` 的角色制作器列表。没有安装到游戏或进行画面/帧率实测。首次 PNG 解码和单次原生回退不可被时间预算打断；当前屏幕驻留图片可能超过估算预算。跨包引用/同名覆盖等保守回退项仍有原始加载成本；Studio、VR、人物卡预览及点击换装的模型/材质链不在优化范围内。安装包在 `apps/artifacts/star-manager-thumbnail-cache-0.1.0.zip`，其中配置预填本工作区的实际开发数据库路径，使用其他 Star Manager 运行目录时需要更改配置并重启游戏。

## 2026-10-20：原生物品缩略图加载与缓存拦截调查

### 背景与验证范围

目标是判断角色制作器的物品列表能否通过 BepInEx 插件复用 Star Manager 已导出的 PNG，减少滚动列表时的资源包加载。本节分析游戏原生调用链，与 GameBridge 的缩略图导出功能分开。

使用 REA MCP 静态读取托管元数据、调用关系及 IL 锚点，并直接读取 DLL 方法体字节补充指令解码；没有通过 CLR 加载目标程序集，没有启动游戏或安装补丁。26 个选定方法的原始 IL SHA256 已与 REA 记录逐一核对通过。反编译式描述是 IL 重建，不能视为原始 C# 源码。

| 目标 | 本次实际文件 | SHA256 / MVID |
| --- | --- | --- |
| 游戏程序集 | `E:/game/HoneySelect 2 DX - TSYMQ/HoneySelect2_Data/Managed/Assembly-CSharp.dll` | SHA256 `d7e7e0d51403a0a3a71935a14487f063c6bf6f93f004b98b8f4b8b89047af770`；MVID `f4b3ed4e-0357-48ed-a610-b0642947f317` |
| Sideloader | `E:/game/HoneySelect 2 DX - TSYMQ/BepInEx/Plugins/HS2_BepisPlugins/HS2_Sideloader.dll` | SHA256 `c8ce772403a4250820402fbbf593bb4af65eebdf514fe56b6c5eef59073cb102`；MVID `28114e37-ddd6-46f9-8aed-721807f31e94` |

方法 token 只对上述构建有效。Sideloader 的程序集版本为 `1.0.0.0`，不能把它当成 BepInEx 插件发布版本。

证据文件：[选定方法、哈希与解码 IL](../artifacts/game-thumbnail-trace-20261020/selected-evidence.json)、[完整 REA Evidence](../artifacts/game-thumbnail-trace-20261020/rea-evidence.json)。完整导出包含本会话较早的 GameBridge 分析，定位本节目标时须按 DLL SHA256 区分。

### 已确认的原生显示链

```text
CvsC_Clothes.UpdateClothesList
  → CvsBase.CreateSelectList
      → ChaListControl.GetCategoryInfo(category)
      → CustomSelectInfo { category, id, assetBundle=ThumbAB, assetName=ThumbTex }
  → CustomSelectScrollController.CreateList
      → LoopListView2 回调 OnUpdate
      → CustomSelectScrollViewInfo.SetData
          → CommonLib.LoadAsset<Texture2D>(assetBundle, assetName, false, "")
          → Sprite.Create(texture, fullRect, pivot=(0.5,0.5))
          → Image.sprite
```

`CvsBase.CreateSelectList`（`0x06002ca5`）通过 `ListInfoBase.GetInfo(85)` 和 `GetInfo(86)` 分别填入 `CustomSelectInfo.assetBundle`、`assetName`。可用 `category + id` 找到运行时身份，不必按名称猜测图标。

`CustomSelectScrollController.CreateList`（`0x0600280c`）将 `OnUpdate` 注册给循环列表；`OnUpdate`（`0x06002818`）按 `rowIndex * countPerRow + column` 取数据，并在 IL 偏移 126 调用 `SetData`。这里是列表取行/绑定回调，不能因方法名含 Update 就断言每帧重读所有缩略图。列表初始化、刷新及滚动行绑定会进入该链，实际频率仍需运行时计数。

关键方法 `CharaCustom.CustomSelectScrollViewInfo.SetData`（`0x0600281a`，方法头文件偏移 `1099256`，IL 长度 `540`）的指令位置：

| IL 字节偏移（十进制） | 行为 |
| --- | --- |
| 340 / 351 | 读取 `CustomSelectInfo.assetBundle` / `assetName` |
| 356 / 357 | 压入 `instantiate=false` / 空 manifest |
| 362 | 调用 `CommonLib.LoadAsset` 的泛型实例 `0x2b0001bf` |
| 434 | `UnityEngine.Sprite.Create` |
| 439 | `UnityEngine.UI.Image.set_sprite` |

这个方法同时设置 Toggle、点击监听、悬停事件及新物品标记。不能简单在 Prefix 中返回 false 跳过整个方法。该方法内没有缩略图字典；每次走到相应分支都会执行加载调用和 Sprite 创建。是否复用已有纹理还取决于下层 Unity 资源状态。

### 游戏资源加载与缓存

`CommonLib.LoadAsset<T>`（`0x06000906`）先经过 `AssetBundleCheck.IsFile(bundle, asset)`，再调用四参数 `AssetBundleManager.LoadAsset`（`0x060007c4`），从 operation 中取得资源。缩略图传入 `instantiate=false`，不会走额外的 `Object.Instantiate`；该函数自身没有卸载调用。

`AssetBundleManager.LoadAsset` 在加载/取得 bundle 后调用 Unity `AssetBundle.LoadAsset(assetName, type)`，再用 `AssetBundleLoadAssetOperationSimulation` 包装结果。这个类名不能解释为“没有真实加载”。

| 缓存层 | 观察到的实现 | 适用边界 |
| --- | --- | --- |
| 游戏 BundlePack | 按 manifest 的 `_loadedAssetBundles` 字典保存 bundle；`IsLoadAssetBundleInternalLoaded`（`0x060007b6`）命中后增加 `ReferencedCount` | 已加载的包可以复用，不能说每个缩略图请求都从磁盘重新打开包 |
| 游戏卸载 | `UnloadBundle`（`0x060007c0`）减少引用计数，归零时调用 `AssetBundle.Unload(bool)` 并移出字典 | bool 由调用者传入；不能笼统断言每次卸载都销毁所有纹理 |
| Unity 引擎 | 承担 bundle 内资源对象的实际读取与驻留 | 原生缓存细节不在这两个 DLL 的托管 IL 中，本次未量化 |

因此，潜在瓶颈是冷包加载、条目解压、Unity 资源反序列化、图片解码及 UI 对象操作的组合；本次静态分析没有证明其中任一阶段在实际机器上的占比。

### Sideloader 如何提供 zipmod 资源

`Sideloader.Sideloader.Awake`（`0x0600003f`）启用同步/异步资源重定向，并向 XUnity.ResourceRedirector 注册 `AssetBundleLoadingHook`、`RedirectHook`。此外 `Hooks.IsFileHook`（`0x06000136`）和 `IsFileHook2`（`0x06000137`）带有 HarmonyPostfix：原检查结果为 false 时，用 `IsSideloaderAB` 补判虚拟 bundle 是否存在。该补判识别 bundle 字典、外部 ExcelData 和仅含 PNG 的虚拟目录。

`AssetBundleLoadingHook`（`0x0600004f`）处理文件加载请求，识别 `/abdata/` 后的虚拟路径。存在实体文件时可从文件加载；否则从 `BundleManager.Bundles` 找到虚拟包的 lazy loader。仅有 PNG 或外部表的路径可创建空 AssetBundle 作为重定向载体。

`BundleLoadInfo.LoadBundle`（`0x06000083`）有两条明确路径：

- `CanBeStreamed=true`：调用 `AssetBundle.LoadFromFile(ArchiveFilename, 0, StreamOffset)`，直接从 zipmod 内的偏移读取。`CanBeStreamed`（`0x06000080`）的判据是 `StreamOffset > 0`；下节补充确认 `LoadAllLists` 为 ZIP Stored 条目取得直接读取偏移的分支。
- 否则：`ZipFile.GetEntry → GetInputStream`，按条目长度分配字节数组，读入对应 Unity3D 条目，再调用 `AssetBundleHelper.LoadFromMemory`。这里读取的是该 bundle 条目，不是把整个 zipmod 全部解压。

取得 bundle 后，`RedirectHook`（`0x0600004e`）在纹理兼容请求中构造 `abdata/<去掉 .unity3d 的 bundle.name>/<assetName>.png`，优先调用 `GetPng`；命中则设置 context.Asset 并完成重定向。之后还有 ExcelData 和 `BundleManager.TryGetObjectFromName` 分支。

`TryGetObjectFromName`（非泛型 `0x06000059`）遍历同一虚拟路径下的 lazy bundles，按 `Contains(assetName)` 找资源。普通模式取得首个包含资源的包；调试模式额外检查重复资源。因此图标可能来自提供同名路径的其他 zipmod，不能仅凭当前物品的 GUID 断言图标实际来源。

### Sideloader 缓存的实际边界

| 对象 | 已确认的缓存内容 | 对本方案的意义 |
| --- | --- | --- |
| 启动 metadata cache | 配置文字明确表示缓存 zipmod 元数据，文件未变时减少重复解析 | 不等于已解码的缩略图图片缓存 |
| `BundleManager.Bundles` | 虚拟路径 → `List<LazyCustom<AssetBundle>>` | 可复用已加载 bundle |
| `LazyCustom.Initialize`（`0x0600001a`） | 对象为空，或 Unity 对象 `ToString()=="null"` 时调用 Factory，否则使用已有对象 | bundle 被销毁后可以重新加载；该方法未见 LRU/超时逻辑 |
| `PngList` | PNG 路径 → `ZipmodInfo` | 是来源定位表，不是 `Texture2D` 字典 |
| `GetPng`（`0x06000049`） | 每次成功路径读取 ZIP 图片条目，`new Texture2D` 后调用 `ImageConversion.LoadImage` | 此方法没有缓存生成纹理；也说明 Sideloader 已有“PNG 替代 bundle 纹理”的机制 |

这些是已检查方法和字段的结论，不代表其他安装插件或 Unity 原生层完全没有额外缓存。

### 可拦截位置与建议

| 位置 | 可绕过的工作 | 判断 |
| --- | --- | --- |
| `SetData` 内 IL 362 的缩略图加载调用 | 缓存命中时绕过 `CommonLib`、bundle 获取以及 asset 读取 | 首选：Harmony transpiler 仅替换该调用，保留原生 UI 行为；可增加 `CustomSelectInfo` 上下文传给 helper |
| 受列表上下文限定的 `CommonLib.LoadAsset<Texture2D>` | 命中时可在文件检查和 bundle 读取前返回 | 候选：作用面更大；须验证 Mono 泛型共享、Harmony 补丁及第三方调用的兼容性 |
| `RedirectHook` 的纹理分支 | 可替代 asset 查找或 ZIP PNG 解码 | 时机较晚：调用方通常已取得 bundle，无法保证绕过冷 bundle 加载 |
| `BundleLoadInfo.LoadBundle` | 控制整个包的加载 | 粒度不适合缩略图，返回类型是 AssetBundle，不能直接返回 PNG/Texture2D |
| `SetData` Postfix 仅覆盖 `Image.sprite` | 仅改变最终图片 | 原始加载已经发生，达不到避开读包开销的目标 |

建议的后续插件行为是：`SetData` 缩略图调用 → 查本地映射与插件内存缓存 → 命中则返回 Star Manager PNG 对应的纹理 → 未命中或数据过期则调用原始加载。这里仍需把图片变为 Unity 可显示对象，但无需因此读取原 Unity3D。首次解码后可以缓存纹理，按需要进一步缓存 Sprite，并为两者设计容量和销毁规则。

Star Manager 已有 `thumb_ab`、`thumb_tex`、`thumbnail_cache_path`；`mod_database_assets.py` 的 PNG key 为 `SHA1(UTF8(guid + "|" + item_id + "|" + thumb_ab + "|" + thumb_tex))`。运行时先通过 `category + localSlot` 与 UAR 的 GUID/原始 slot 对齐，原版项使用游戏目录、类别与 ID；再核验缩略图引用和资源覆盖关系。不得按物品名称匹配，也不能仅传运行时重映射 ID 计算本地 PNG key。

建议由 Star Manager 输出缓存映射清单供插件预载，后台读取图片字节，在 Unity 主线程创建/更新显示对象。不要在每次 `SetData` 的主线程路径同步请求 Star Manager HTTP；异步预取后更新循环列表时还要核对行当前绑定的物品身份，避免滚动复用导致错图。映射要跟随游戏目录、模组版本、缓存重建和覆盖顺序失效，缺失时回退原生路径。

### 验证结果与后续边界

已完成两个实际 DLL 的静态调用链和上述 26 个方法体的哈希核对，保存完整 REA Evidence 与可复查的选定 IL。没有修改游戏 DLL、插件源码或运行时设置；本节提供实现依据，不表示缓存桥接已经部署。

本次直接确认的是角色制作器 `CharaCustom` 物品选择列表，以服装列表入口串联到通用滚动列表。Studio 物品列表、人物卡封面、场景卡预览和其他插件自定义 UI 不能据此宣称全部覆盖。尚未实测首屏/滚动耗时、内存上限、第三方 Harmony 补丁顺序、PNG 色彩/透明度一致性和缓存失效行为；原型应分别记录命中/回退次数、原始加载时间、PNG 解码时间、主线程最长帧和资源释放结果，再判断实际收益。

## 2026-10-20：游戏内 U3D 解压方法调查

### 问题与结论

为判断缩略图缓存应绕过哪段开销，继续使用 REA MCP 对实际 HS2 安装目录的 Sideloader、SharpZipLib、XUnity.ResourceRedirector 与 Unity AssetBundle 托管模块进行静态调用和 IL 分析。必须区分 zipmod 外层 ZIP 条目的解压与 `.unity3d` / UnityFS 内部压缩块的解压；两者可以同时存在，也可以只有一层压缩。

游戏代码和 Sideloader 负责取得 bundle、选择文件或内存入口；外层 Deflate 有明确的托管解压实现，U3D 内层处理则跨过 `InternalCall` 进入 Unity 原生层。本次没有定位到 UnityPlayer 内部 LZMA/LZ4 解码函数的地址，不能把下面的托管入口直接称为已找到的底层解码器。

### zipmod 外层：负责调度及实际解压的方法

`Sideloader.BundleLoadInfo.LoadBundle()`（`0x06000083`）负责把 zipmod 内的 U3D 交给 Unity：

```text
BundleLoadInfo.LoadBundle
  ├ StreamOffset > 0
  │   → AssetBundle.LoadFromFile(ArchiveFilename, 0, StreamOffset)
  └ 否则
      → ZipFile.GetInputStream(entry)
      → Stream.Read → U3D byte[]
      → AssetBundleHelper.LoadFromMemory
      → UnityEngine.AssetBundle.LoadFromMemory
```

`ZipmodInfo.LoadAllLists()`（`0x0600007a`）在 IL `0x6B` 读取 `CompressionMethod`，在 `0x70` 对非零压缩方式跳转；ZIP Stored（method 0）分支通过反射调用 `LocateEntry` 得到条目数据偏移，再构造 `BundleLoadInfo`。因此这条直读路径可以省去外层 ZIP 解压，但不能据此认定内部 U3D 未压缩。

外层 ZIP Deflate（method 8）的实际实现位于 `ICSharpCode.SharpZipLib.dll`：

| 方法 | 此构建 token | 作用 |
| --- | --- | --- |
| `ZipFile.GetInputStream(ZipEntry)` | `0x06000134` | 转给按条目索引取流的重载 |
| `ZipFile.GetInputStream(long)` | `0x06000135` | 按压缩方式返回流；Deflate 创建 `Inflater(true)` 和 `InflaterInputStream` |
| `InflaterInputStream.Read` | `0x060002be` | 读取时调用 `Inflater.Inflate` |
| `Inflater.Inflate(byte[], int, int)` | `0x0600025d` | 执行 Deflate 解压流程 |
| `Inflater.Decode` / `DecodeHuffman` | `0x06000257` / `0x06000255` | 下层解码逻辑 |

解压在流读取时推进，不能把 `GetInputStream` 的耗时单独视为完整解压耗时。`GetInputStream(long)` 对 Stored 返回底层条目流，对 method 12 创建 BZip2 流；本次未继续展开 BZip2 算法实现。

`XUnity.ResourceRedirector.AssetBundleHelper.LoadFromMemory(string, byte[], uint)`（`0x06000009`）只有 25 字节 IL、12 条指令，其唯一调用在 IL `0x08`，目标是 `UnityEngine.AssetBundle.LoadFromMemory`。其余主要是设置并在 finally 中清除 `PathForLoadedInMemoryBundle`；它自身不是 U3D 解压器。

### U3D 内层：Unity 托管到原生的边界

实体 `abdata` 路径由 `CommonLib.LoadAsset<T>` → `AssetBundleManager.LoadAsset` → `LoadAssetBundleInternal`（`0x060007b7`）调度；后者在缓存未命中时调用 `UnityEngine.AssetBundle.LoadFromFile`。zipmod 资源则通过上面的 Sideloader 分支进入 Unity。

在实际 `UnityEngine.AssetBundleModule.dll` 中确认以下方法均为 `InternalCall`（`impl_flags=4096`、`RVA=0`），没有可供 C# 反编译的 IL 方法体：

| 方法 | 此构建 token | 边界 |
| --- | --- | --- |
| `AssetBundle.LoadFromFile_Internal(string, uint, ulong)` | `0x0600000b` | 从文件或 zipmod 内偏移进入原生 bundle 加载 |
| `AssetBundle.LoadFromMemory_Internal(byte[], uint)` | `0x06000012` | 从内存 U3D 字节进入原生 bundle 加载 |
| `AssetBundle.LoadFromFileAsync_Internal` | `0x06000007` | 文件异步入口 |
| `AssetBundle.LoadFromMemoryAsync_Internal` | `0x0600000f` | 内存异步入口 |
| `AssetBundle.LoadAsset_Internal(string, Type)` | `0x0600002a` | 取得包内具体资源对象的原生入口 |

这说明 U3D 内部压缩数据的处理交给 Unity 原生实现，而非 `Assembly-CSharp` / Sideloader 中的托管 LZMA/LZ4 方法。不能据此声称所有内部块解压都在 `LoadFromFile` 返回前完成；具体格式可能影响后续 `LoadAsset` 时的读取与解压。本次未测量各阶段耗时、线程归属或解压次数。

### 验证、证据与适用边界

托管模块 SHA256 为 `a11128e604a59eadd61ea870f2017ea18d4c19240dd1c1b8b6d4ffb7976b569b`，MVID 为 `eb713494-64b8-4334-a3a4-4464554de4ed`。方法 token 仅对记录的构建有效。补充证据保存在 [ZIP 解压与转调链](../artifacts/game-thumbnail-trace-20261020/zip-decompression-evidence.json) 和 [Unity 托管/原生边界](../artifacts/game-thumbnail-trace-20261020/unity-assetbundle-boundary-evidence.json)，包括对应 DLL 身份、方法 token、IL 锚点或调用边。

对同一安装目录的 `UnityPlayer.dll`（22,953,416 字节；版本 `2018.4.11.7379119`；SHA256 `5034cdc2bff71dc8d9e038cb71059f8965d0d879f8098af0f3c726ea06e13923`）尝试 Ghidra 原生分析。首次搜索 `LoadFromFile_Internal` 时，导入/分析在 330 秒后返回 `provider_timeout`，没有取得原生搜索结果、伪代码或解码器地址；随后已关闭分析会话。后续若要精确定位 C++ 解码函数，仍需完成该构建的原生分析或取得匹配符号。

没有启动游戏、安装插件或修改游戏 DLL。此处是静态调用边界验证，不是性能结论。对缩略图缓存方案，缓存外层解压后的 U3D 字节只能省去 ZIP 读取/解压，仍会进入 Unity bundle 处理；在 `SetData` 的缩略图加载调用之前命中 PNG/纹理缓存，才有机会同时绕过两层原始资源路径。首次图片解码和 Unity 显示对象创建仍需单独处理与计时。

## 2026-10-20：物品列表滚动时的行缓冲与资源准备

### 问题、结论与证据范围

进一步调查角色制作器滚动物品列表时，是加载可见区域附近物品的全部资源，还是仅请求缩略图。REA 对同一 SHA256 / MVID 的 `Assembly-CSharp.dll` 中 `LoopListView2`、`ItemPool`、`CustomSelectScrollController`、`CustomSelectScrollViewInfo` 和 `AssetBundleManager` 做了静态检查，并核对补充证据中的 31 个方法体原始 IL 哈希。

结论是：循环列表准备视口及两端缓冲区域的 UI 行；新绑定的每个有效物品请求 `ThumbAB + ThumbTex`，不会因为“物品位于附近”就显式加载它的全部模型、材质和换装资源。不过，缩略图包本身的 manifest 依赖、同包布局和压缩格式仍可能扩大实际读取范围。现有已加载 bundle 可以复用，不能把每次行绑定等同于一次磁盘解压。

补充证据：[滚动、对象池、依赖加载方法与 IL](../artifacts/game-thumbnail-trace-20261020/scroll-resource-evidence.json)。这里只检查原生角色制作器链，未测量当前场景的行高、实例字段、插件运行时补丁或实际加载次数。

### 滚动时执行的方法

```text
ScrollRect 拖动 / 滚轮 / 惯性改变 content 位置
  → LoopListView2.Update                      [0x060046ac]
    → UpdateListView                         [0x060046b7]
      → UpdateForVertList                    [0x060046b8]
        ├ 超出回收距离：RecycleItemTmp → ItemPool.RecycleItem
        └ 需要补行：GetNewItemByIndex         [0x060046a6]
          → mOnGetItemByIndex.Invoke
          → CustomSelectScrollController.OnUpdate
            → NewListViewItem → ItemPool.GetItem
            → 逐列 SetData(rowIndex * countPerRow + column)
              → CommonLib.LoadAsset<Texture2D>(ThumbAB, ThumbTex, false, "")
              → Sprite.Create → Image.sprite
            → SetToggleON → SetIsOnWithoutCallback
    → ClearAllTmpRecycledItem → ItemPool.ClearTmpRecycledItem
```

上图区分每帧执行的 `LoopListView2.Update` 与按需执行的取行回调 `CustomSelectScrollController.OnUpdate`。`GetNewItemByIndex` 在 IL 42 调用取行委托；原生 `CreateList` 在 IL 136/147 注册 `OnUpdate` 到 `InitListViewAndSize`。`OnUpdate` 的名字不是每帧给全部物品重新绑定的含义。

`UpdateListView` 在需要增删行时循环处理，直到布局满足条件（含防无限循环的上限），所以快速滚动或较大跳转可能在同一帧同步绑定多行、多张缩略图，并非每帧只读一张。缓冲区域中的行与可见行走相同的 `SetData`，不是仅创建空白占位控件。

行绑定准备的资源是：已生成的 `ScrollData/CustomSelectInfo` 元数据、可复用的 UI 行对象、Toggle/事件监听/选中和新物品状态、缩略图纹理及 Sprite。`SetToggleON`（`0x0600281b`）使用 `SetIsOnWithoutCallback`，恢复选中显示不会因此调用正常选择事件去重新换装。此链未见按每个列表项主动请求衣服/饰品模型 prefab 的操作；若图标和模型恰好在同一包、或图标包存在额外依赖，物理读取范围仍由包结构决定。

### 视口附近准备多少行

`LoopListView2..ctor`（`0x060046be`）中两端的 `mDistanceForNew0/1` 默认为 `200`，`mDistanceForRecycle0/1` 默认为 `300`；`Update` 把这四个值传给 `UpdateListView`。`UpdateForVertList` 取得行的世界角点并转为视口本地坐标，比较边缘距离后补前一行/后一行或回收行。两种距离留有余量，减少边缘来回滚动时反复补行和回收。

这是 UI 本地坐标距离，不是固定条数、整页数量或可以直接断言的屏幕物理像素。以上是代码默认值，实际 prefab/场景序列化字段或其他插件可以覆盖；本次未读取运行中实例，不能声称此安装界面一定采用恰好 200/300。行数还取决于行高、间距、视口尺寸和每行列数。

`ItemPool.GetItem`（`0x06004666`）优先复用本轮暂存回收对象，再用普通空闲池；都没有时才 `CreateItem` 克隆 UI 模板。`RecycleItem` 先放暂存池，帧内未复用的对象经 `ClearTmpRecycledItem → RecycleItemReal` 被隐藏并加入空闲池。池化的是 UI 行，不能据此认定缓存了每个物品的缩略图。已检查的池回收方法没有直接调用 `AssetBundle.Unload`，所以行移出视口不等于包立即卸载。

### 加载哪个 bundle，是否加载依赖

`SetData` 传入的是缩略图 `assetBundle/assetName`，其来源为列表里的 `ThumbAB/ThumbTex`。冷包路径为：

```text
CommonLib.LoadAsset<Texture2D>
  → AssetBundleManager.LoadAsset             [0x060007c4]
    → LoadAssetBundle                       [0x060007b3]
      → LoadAssetBundleInternal             [0x060007b7]
        → 缓存命中：复用并增加引用计数
        → 未命中：Unity AssetBundle.LoadFromFile（可被 Sideloader 重定向）
      → 首次取得包时 LoadDependencies       [0x060007ba]
        → LoadDependenciesCheck             [0x060007b9]
          → AssetBundleManifest.GetAllDependencies(请求的包名)
        → 对返回的每个依赖 LoadAssetBundleInternal
    → AssetBundle.LoadAsset(ThumbTex, typeof(Texture2D))
```

`LoadDependenciesCheck` 的 IL 69 调用 `GetAllDependencies`；manifest 不存在或返回空数组时不加载依赖。这里是缩略图包的 Unity manifest 依赖，不是按物品表去枚举“当前页及周围物品所需的所有模型包”。多个行项目共用同一 ThumbAB 时，不必为每张图重复打开同一个仍驻留的 bundle。

### 滚动是否导致 U3D 解压

| 情况 | 滚动加载新缩略图时可能发生的工作 |
| --- | --- |
| bundle 已驻留，资源对象也可复用 | 跳过重新打开 bundle；仍执行资源取得和原生 Sprite 创建路径，不能断言每次都有磁盘读取/完整解压 |
| 原版实体 U3D 冷加载 | 从 `abdata` 打开 bundle，再取目标纹理；内部压缩数据由 Unity 原生层处理 |
| zipmod 内 U3D 使用 ZIP Stored | Sideloader 可按归档偏移直接 `LoadFromFile`，不需要外层 ZIP 解压；U3D 内层是否需要解压是独立问题 |
| zipmod 内 U3D 使用 ZIP Deflate | Sideloader 通过条目流读取时解压外层，形成对应 U3D 字节数组，再 `LoadFromMemory`；仍可能有 U3D 内层压缩 |
| Sideloader 独立 PNG 覆盖 | 走 `GetPng` 的 ZIP 条目读取与图片解码；这次图片读取本身不要求从 U3D 提取纹理，但到达资源重定向钩子前调用方可能已取得 bundle |

这里的解压不要求把 `.unity3d` 写到磁盘成为解压后的文件。内存读取和 Unity 内部解码同样属于实际开销。U3D 内部压缩方式决定处理粒度，不能统一声称每次都解压整个文件，也不能声称只处理目标纹理的几个字节；本次没有取得该 UnityPlayer 构建内部解码器的可验证实现或实际 I/O 记录。

### 对缓存桥接方案的影响与验证边界

要减少滚动卡顿，仍应在新行 `SetData` 中的缩略图加载调用之前命中 Star Manager 缓存，才能让视口和缓冲行一并绕过原图的 bundle/ZIP 路径。应区分 UI 行池、bundle 缓存、纹理/Sprite 缓存，分别计数和管理生命周期。缩小行缓冲距离可能减少提前加载，但也可能增加临近显示时的同步工作和反复行绑定，不能不测就当作优化结论。

本次静态验证确认了方法、距离判定、UI 池回收和 manifest 依赖调用；没有运行游戏、加载补丁或修改源程序。若要回答当前界面“屏外准确几行、一次滚动实际解压几个 U3D、耗时多少”，需要记录运行时距离字段与行索引，并对 `SetData`、`LoadFromFile/Memory`、`GetPng` 分阶段计时。上节 U3D 解压调查的 Unity 原生边界仍然适用。

## 2026-10-20：点击服装后的模型、材质与贴图加载链

### 问题与结论

为区分列表缩略图与实际装备资源，继续静态追踪同一构建的原生角色制作器服装选择，以更换上衣为完整分支。点击后按类别和运行时 ID 查物品表，取得模型 bundle 和 prefab 名称，加载并实例化，再绑定骨骼、处理遮罩、染色与图案。模型 prefab 自带的网格、材质、贴图引用由 Unity 解析，游戏还会另行请求自定义纹理输入并生成最终服装贴图。

证据保存在 [点击换装资源链、方法与解码 IL](../artifacts/game-thumbnail-trace-20261020/equip-resource-evidence.json)。17 个选定方法的原始 IL SHA256 均与 REA 记录核对通过；没有启动游戏、安装补丁或测量性能。REA 父证据为 `ev_976f05975f6bb4f09183357edcc414f9767f7ea959648ad5ab662cd1e992745b`、`ev_28f931b462455d542772ab7bc968ddcf5a91572d11e6e5447df7daf9b577f574`、`ev_c13d2913dc8fb4588b617bc6c66ade416dfec9ae244f456ed3f310ae723c5c76`。

### 原生点击到 prefab 请求

```text
行 Toggle 选择回调
  → CustomSelectScrollController.OnValueChange
    → onSelect(info)
      → CvsC_Clothes.<Start>b__14_0
        → ChaControl.ChangeClothes(SNo, info.id, false)
          → ChangeClothesAsync(..., asyncFlags=false)
            → ChangeClothesTop(id, forceChange)             [上衣分支]
              → ChangeClothesTopAsync(..., asyncFlags=false)
                → 清理旧服装、旧自定义纹理与遮罩
                → LoadCharaFbxData(category, id, ...)
                  → LoadCharaFbxDataAsync(..., AsyncFlags=false, ...)
                    → ChaListControl.GetCategoryInfo(category)
                    → 按 id 取得 ListInfoBase
                    → 取得 manifest、MainAB、MainData
                    → CommonLib.LoadAsset<GameObject>(bundle, asset, true, manifest)
                      → AssetBundleCheck.IsFile
                      → AssetBundleManager.LoadAsset
                        → 取得/加载 bundle 和 manifest 依赖
                        → Unity AssetBundle.LoadAsset
                      → Object.Instantiate
                    → AddLoadAssetBundle 登记使用中的 bundle
                    → 设置父节点、组件信息、蒙皮骨骼权重与包围盒
                → 初始化动态骨骼、更新服装 ID
                → alpha 遮罩、自定义贴图与材质更新
```

`CvsC_Clothes.Start` 状态机在 IL 140 取得选择回调，IL 151 写入 `CustomSelectScrollController.onSelect`；`OnValueChange`（`0x06002814`）在 IL 162 调用该委托。服装回调（`0x06002bb2`）在 IL 59 调用 `ChangeClothes`，已选相同 ID 时存在提前返回。滚动时设置 Toggle 使用无回调接口，不能把滚动行绑定等同于执行这里的换装链。

`LoadCharaFbxDataAsync` 状态机（`0x06006c71`）通过 `GetInfo(14)` 取得 manifest，`GetInfo(15)` 取得 bundle 名，`GetInfo(16)` 取得通用 prefab 名；男性还可能使用 `GetInfo(17)` 的替代名。IL 427 调用同步 `CommonLib.LoadAsset<GameObject>`，其 `instantiate` 参数为 true；IL 451 登记 bundle。这里的 FbxData 是方法命名，读取的是已打包的 Unity GameObject/prefab，不能理解成现场解析外部 `.fbx` 文件。

原版资源从实体 `abdata` 读取；zipmod 的虚拟路径由 Sideloader 重定向。已驻留 bundle 可命中缓存；冷加载时，ZIP Stored 条目可按归档偏移直接交给 Unity，其他分支通过条目流读取 U3D 字节再从内存加载。仅按请求加载对应 bundle 及依赖，不是先解压整个 zipmod；U3D 内层读取/解压仍由 Unity 原生层处理，具体时点不能从这些托管调用完整推出。

### 材质与贴图的两类来源

1. **prefab 自带的引用。** GameObject 的 Renderer/SkinnedMeshRenderer 引用网格和材质，材质引用贴图。Unity 根据序列化引用及 bundle 依赖解析这些对象；不能假设每个材质、每张贴图都对应一个显式 C# `LoadAsset` 调用，也不能由本次 IL 分析断言原生层逐对象的读取顺序。
2. **游戏按服装设置追加的输入和输出。** 上衣协程加载身体/内衣隐藏用的 alpha 遮罩，并调用 `InitBaseCustomTextureClothes` 和 `ChangeCustomClothes`，根据染色、图案与光泽等设置更新材质。

| 位置 | 可验证的工作 |
| --- | --- |
| `LoadAlphaMaskTexture`（`0x06003269`） | 条件加载 Texture2D，登记 bundle，并更新身体、胸罩、内衣或裤袜遮罩 |
| `InitBaseCustomTextureClothes`（`0x0600314e`） | 按物品表字段条件调用 `CommonLib.LoadAsset<Texture2D>`；IL 155/205 包含基础输入的取图/回退路径，253/284/313/344 是其他条件取图调用；初始化颜色与光泽的 `CustomTextureCreate` |
| `ChangeCustomClothes`（`0x0600315e`） | 读取服装颜色和 pattern 设置，IL 345 条件加载图案纹理，设置颜色、图案布局/旋转、光泽和金属度等参数 |
| `CustomTextureCreate.RebuildTextureAndSetMaterial`（`0x060033ad`） | IL 75 执行 `Graphics.Blit(texMain, createTex, matCreate, 0)`，返回合成输出；该方法本身不直接绑定服装 Renderer |
| `ChangeCustomClothes` 后段 | IL 1546/1566 取得合成输出；IL 1631/1666 调用 `Material.SetTexture` 绑定到服装材质 |

因此，实际装备除读取模型与贴图，还包含实例化、骨骼绑定和自定义材质输出。上衣/下装兼容判断还可能触发下装刷新，不能保证一次点击只处理一个独立对象。

### 同步加载与适用边界

须修正“用了协程就是后台异步加载”的理解：原生点击调用的 `ChangeClothes`（`0x0600324e`）明确传入 `asyncFlags=false`，上衣和 `LoadCharaFbxData` 包装器继续传 false，最终走同步 prefab 请求。另有 `AsyncFlags=true` 分支使用 `AssetBundleData.GetAssetAsync` 并 yield，但不能把该分支当成这里已确认的原生点击行为。同步 Unity 请求仍可能阻塞主线程；Unity 内部是否使用工作线程是另一个问题。

上衣状态机（`0x06006c23`）还包含旧对象释放；当 `Manager.Character.customLoadGCClear` 条件成立时，在 IL 455/461 调用 `Resources.UnloadUnusedAssets` / `GC.Collect`。这些均是可能影响点击耗时的阶段，静态分析未给出各阶段占比。

Star Manager 的缩略图 PNG 缓存能替代列表取图，不能替代上述模型、材质、遮罩、骨骼及运行时合成。若缩略图与模型恰好共包，原始浏览可能提前暖包；跳过浏览读包后，首次换装仍可能需要冷加载，应分别测量滚动与点击收益。

本节完整分支限于原生角色制作器上衣，服装分发器可见其他栏位入口；没有据此宣称头发、配饰、面部/身体、Studio 物品或第三方换装插件的后处理完全相同。未检查运行时 Harmony 补丁顺序、实际资源驻留、原生解压次数与耗时。

## 本次对话的关键结论与变更记录

本专题记录了“从 Star Manager 外部浏览物品并让 HS2 角色制作器或 H 场景角色换装”的调查、实现和验证结果。当前已完成 Star Manager 前端接入；结论如下：

1. zipmod 的 `guid`、`kind`、名称或 CSV `item_id` 不是可以直接传给游戏换装方法的唯一运行时 ID。
2. GameBridge 实际依赖游戏当前的 `CategoryNo + localId`，再通过 `ChaListControl` 和 UniversalAutoResolver 补齐原始槽位及模组信息。
3. 已新增独立的 `StarManager.GameItemProbe` 主线程换装接口，避免探针依赖 GameBridge DLL。
4. 已修复原先每 5 秒全量扫描导致的周期性卡顿：静态目录只在首次初始化成功或手动 `/api/refresh` 时扫描；当前角色状态单独轻量更新。
5. 已在当前 HS2 游戏中实际调用接口，将角色上衣切换到原生物品后又恢复为原来的模组服装，两个命令均返回 `succeeded`。
6. 已确认 HS2 `ChaControl.ChangeHair(Int32 kind, Int32 id, Boolean forceChange)` 的真实签名；头发类别与 `ChaFileHair.parts` 栏位一一对应，探针 `0.5.0` 支持固定栏位换装和面部/身体当前状态读取。
7. `0.9.6` 起，单件服饰和配饰换装会在启动原生协程前把目标字段写入 `ChaFileControl.coordinate`，并保留 `nowCoordinate` 给原生协程更新，避免画面已换装但随后保存人物卡仍写入旧服饰，也不触发原生 `forceChange=false` 的已装备短路。
8. `0.8.0` 已增加面部物品换装：脸型、脸部肌肤/细节、胡子、眉毛、睫毛、眼影、美瞳、瞳孔、眼睛高光、腮红、口红和痣/雀斑均通过当前 HS2 原生面部更新路径提交；美瞳和瞳孔必须显式指定左眼或右眼。
9. `0.9.0` 已增加身体物品换装：身体肌肤、身体细节、身体晒痕、身体彩绘、乳头和阴毛均使用当前 HS2 原生身体更新路径；身体彩绘必须显式指定彩绘层。
10. `0.9.0` 已增加 H 场景单件物品目标：通过 `HScene.GetFemales()`/`GetMales()` 定位角色，支持服装、头发、面部、身体和配饰的单件换装，不执行整卡替换。
11. `0.9.0` 已增加 `GET /api/context`，用于枚举当前场景、角色制作器角色以及 H 场景中的女性/男性角色槽位，并返回每个角色的完整当前装配状态。

### 装配模式的产品约定

本次对话进一步明确了物品浏览器与运行时探针的交互边界：

- 装配模式右侧展示角色编辑器的实际服装、头发、面部、身体和配饰栏位；点击栏位后由 Star Manager 用该栏位的 `CategoryNo` 筛选左侧物品。
- 筛选结果的表格行和紧凑卡片支持左键直接换装，不需要先打开右键菜单；普通物品浏览仍使用右键菜单作为换装入口。
- 头发栏位不可跨槽位装配：前发物品不能改装到后发、侧发或扩展发，界面直接显示对应栏位名称，不提供跨槽位的禁用选项。
- 服装必须显示具体栏位名；配饰必须保留实际角色槽位映射。空配饰槽（`CategoryNo 350`）需要先指定 13 个饰品部位之一，再按该部位筛选和提交。面部和身体栏位都可以读取、筛选和提交对应物品换装；身体彩绘需要额外选择彩绘层。
- 运行时请求仍必须经过类别、栏位和物品 ID 校验；模组物品还必须经过 GUID + CSV slot 映射，原版物品使用已索引的 `CategoryNo + localSlot`。配饰和头发仍分别校验 `slotNo`/`hairSlotNo`；左键入口只是交互方式变化，不降低探针的安全校验。

### 调查到的运行时映射

GameBridge/探针使用的可靠映射链为：

```text
ChaControl.nowCoordinate 中的当前 ID
  + CategoryNo
  -> ChaListControl.GetListInfo(category, localId)
  -> UniversalAutoResolver.LoadedResolutionInfo / TryGetResolutionInfo
  -> GUID + CSV 原始 Slot + LocalSlot + Property
```

其中：

- `localSlot`/`resolvedId` 是当前游戏实际使用的 ID，换装时应传这个值；
- `slot` 是 zipmod CSV 中的原始槽位，不能当作 `localSlot` 使用；
- `kind`、`listId` 和名称是列表或显示信息，不足以独立完成跨模组唯一映射；
- 同一个 `categoryNo + localSlot` 可能出现多个 UAR 记录，探针会保留全部候选；
- GUID + `categoryNo` + 原始 `slot` 若解析出多个不同 `localSlot`，接口拒绝执行并返回 `ambiguous_mapping`；
- 原版物品通常没有 UAR 记录，此时可以直接使用原生列表中的 `categoryNo + localSlot`。

头发的类别/栏位映射已经通过当前 HS2 的 `Assembly-CSharp.dll` 反射确认：

| CategoryNo | `ChaFileHair.parts` kind | 游戏栏位 | `ChangeHair` 调用含义 |
| --- | ---: | --- | --- |
| `300` (`so_hair_b`) | `0` | `HairBack` / 后发 | `ChangeHair(0, localSlot, false)` |
| `301` (`so_hair_f`) | `1` | `HairFront` / 前发 | `ChangeHair(1, localSlot, false)` |
| `302` (`so_hair_s`) | `2` | `HairSide` / 侧发 | `ChangeHair(2, localSlot, false)` |
| `303` (`so_hair_o`) | `3` | `HairOption` / 扩展发 | `ChangeHair(3, localSlot, false)` |

这里的 `categoryNo` 是物品所属的游戏分类，`hairSlotNo` 是明确的目标栏位索引；当前实现要求两者必须匹配，不能把类别 300 的物品提交到栏位 1。

服装当前状态读取使用 `ChaFileCoordinate.parts` 的通用栏位索引，而不是把返回数组压缩成连续类别：男性为 `0→140`、`1→141`、`4→144`、`7→147`，女性为 `0..7→240..247`。因此男性手套和鞋的当前状态仍能对应到正确的 `CategoryNo`。

已在运行中的游戏中观察到：完整目录约有 `33045` 个物品，UAR 记录约 `83241` 条，因此不应在每帧或短周期内重复生成全量快照。

### 换装命令实现

探针的 HTTP 服务绑定 `127.0.0.1:7880`。网络线程只解析 JSON 并将命令放入队列，Unity API 只在 `GameItemProbePlugin.Update()` 主线程调用：

```text
POST /api/apply
  -> 校验命令
  -> 入队
  -> Unity 主线程取出命令
   -> 按 target 查找角色制作器角色或 HScene 角色
   -> 校验性别、类别、localSlot、配饰 slotNo、头发 hairSlotNo、面部 facePartNo 和身体 bodyPartNo
   -> 调用 ChaControl 的服装、头发、面部、身体或配饰原生更新路径
   -> 返回命令状态
```

H 场景单件物品请求示例（以下为服装）：

```json
{
  "type": "clothes",
  "target": "hscene",
  "sex": 1,
  "characterIndex": 0,
  "categoryNo": 240,
  "localSlot": 100008284
}
```

`target` 缺省或为 `editor` 时保持原有角色制作器行为；设置为 `hscene` 后必须提供 `sex`（`0` 男性、`1` 女性）以及 `characterIndex` 或 `targetCharacterId`。女性索引对应 `HScene.GetFemales()`，男性索引对应 `HScene.GetMales()`；同时提供索引和 `targetCharacterId` 时必须指向同一个 `ChaControl`。H 场景支持 `type: "clothes"`、`"hair"`、`"face"`、`"body"` 和 `"accessory"` 的单件换装，也支持完整 `type: "card"` 人物卡读取；整卡读取与单件换装使用不同的执行流程。

H 场景目标的实际调用链是：

```text
Manager.HSceneManager.Instance.Hscene
  -> HScene.GetFemales()/GetMales()
  -> 选中的 ChaControl 原生单件更新方法
```

它不会调用 `LoadCharaFile`、`ChangeNowCoordinate` 或 `Reload`，因此保留当前 H 场景角色、动画状态以及 H 场景控制器引用。`succeeded` 仍只表示原生方法已接受调用，模组资源的异步加载应另行通过画面或当前状态确认。

### H 场景人物卡读取

H 场景整卡命令示例：

```json
{
  "type": "card",
  "target": "hscene",
  "sex": 1,
  "characterIndex": 0,
  "targetCharacterId": 12345,
  "path": "UserData/chara/female/favorites/example.png",
  "face": true,
  "body": true,
  "hair": true,
  "parameter": true,
  "clothes": true,
  "accessory": true
}
```

H 场景人物卡必须六项全选。探针在已定位的 `ChaControl` 上调用：

```text
ChaFileControl.LoadCharaFile(path, sex, false, true)
ChaControl.ChangeNowCoordinate(false, true)
ChaControl.Reload(false, false, false, false, true)
```

该流程与已经验证的 `HS2_HCharaSwitcher` 原生换人路径一致。原生 `Reload` 返回后命令立即完成，不再额外调用 `HSceneManager.SetFemaleState`、碰撞/命中、动态骨骼、Yure、FeelHit、声音、角色选择 UI 或 `ProcBase.setAnimationParamater()` 的反射重绑定。HTTP 线程仍只入队，Unity 调用都在主线程的延迟命令协程中执行。

场景和角色枚举使用只读接口：

```http
GET http://127.0.0.1:7880/api/context
```

返回内容包括 `scene`（`editor`、`hscene` 或 `none`）、角色制作器角色，以及 H 场景中非空的女性/男性角色。每个角色包含 `characterIndex`、`characterId`、`sex`、`characterName`、`characterFileName` 和 `current`；`current` 的结构与 `/api/current` 一致，包含 `hairs`、`clothes`、`faces`、`bodies`、`accessories` 五类当前装配栏位。`femaleCount`、`maleCount`、`totalCount` 是当前实际角色数。

示例：

```json
{
  "available": true,
  "scene": "hscene",
  "editor": {
    "available": false,
    "characterIndex": -1,
    "characterId": 0,
    "sex": -1
  },
  "hscene": {
    "available": true,
    "femaleCount": 1,
    "maleCount": 0,
    "totalCount": 1,
    "females": [
      {
        "available": true,
        "active": true,
        "characterIndex": 0,
        "characterId": 12345,
        "sex": 1,
        "characterName": "女性角色",
        "characterFileName": "female.png",
        "current": {
          "available": true,
          "source": "hscene",
          "characterId": 12345,
          "sex": 1,
          "hairs": [],
          "clothes": [],
          "faces": [],
          "bodies": [],
          "accessories": []
        }
      }
    ],
    "males": []
  }
}
```

服装调用对应 `ChaControl.ChangeClothes(kind, localSlot, false)`；配饰调用对应 `ChaControl.ChangeAccessory(slotNo, categoryNo, localSlot, parentKey, false)`；头发调用对应 `ChaControl.ChangeHair(hairSlotNo, localSlot, false)`；面部调用按类别使用 `ChangeHead`、面部贴图更新方法或 `CreateFaceTexture`；身体调用 `ChaFileBody` 的 ID 写入、`AddUpdateCMBodyTexFlags`/`AddUpdateCMBodyLayoutFlags` 和 `CreateBodyTexture`，乳头/阴毛分别使用 `ChangeNipKind`/`ChangeUnderHairKind`。这些路径对角色制作器角色和 H 场景角色共用，命令结果通过 `/api/command?id=...` 查询。

### 卡顿原因与修复

早期实现的 `Update()` 每隔 5 秒调用一次完整 `GameItemSnapshotBuilder.Build()`。该过程在 Unity 主线程上：

- 遍历约 83000 条 UAR 记录；
- 遍历约 33000 个原生列表项；
- 读取每项 `dictInfo`、资源路径和解析候选；
- 序列化完整 JSON；
- 同步写入约 78 MB 的快照文件。

这会造成主线程长时间占用、GC、磁盘 I/O 和周期性掉帧。0.3.0 将其改为：

- 首次检测到列表初始化完成时执行一次完整扫描；
- `/api/refresh` 显式请求时才再次完整扫描；
- 默认使用 `Server/CurrentPollSeconds=1` 轻量读取当前角色状态（低于 1 秒的配置会被限制为 1 秒）；
- 换装成功只刷新当前角色状态，不触发完整目录重建；
- 首次扫描或手动重扫仍可能造成一次短暂卡顿，这是全量构建本身的成本。

### 实际游戏验证

2026-08-27，在角色制作器中确认：

- 插件加载版本：`StarManager.GameItemProbe 0.3.0`；
- 角色：女性角色，`sex=1`；
- 测试前上衣：`categoryNo=240 / localSlot=100008284`，名称 `T043_base`；
- 第一次测试：切换到原生上衣 `categoryNo=240 / localSlot=1`，命令状态 `succeeded`，当前状态同步为“连衣裙”；
- 第二次测试：恢复 `categoryNo=240 / localSlot=100008284`，命令状态 `succeeded`，当前状态恢复为 `T043_base`；
- 日志确认全量 `Captured ...` 只发生在插件启动初始化阶段，换装测试没有触发再次全量扫描。

上述测试只验证了 `0.3.0` 的角色制作器服装接口；配饰接口已按相同主线程机制实现，但仍应在需要时使用明确的 `slotNo` 做单独验证。`0.4.0` 的头发接口已完成当前 HS2 程序集签名、栏位映射和构建确认；`0.5.0` 增加了面部/身体当前状态采集。H 场景五类单件物品路径已完成代码和程序集级编译验证，但尚未在目标 H 场景内逐类实测，因此不能把命令成功视为动画、碰撞、动态骨骼和模组资源均已验证。

## 问题背景

Star Manager 的 zipmod 物品记录使用 `zipmod_guid + kind + item_id/name` 等字段；这些字段来自 zipmod 的 manifest/CSV，不能直接当成游戏当前物品的唯一运行时 ID。HS2 Sideloader 会在加载时为冲突物品分配 resolved/local ID，因此同一个 CSV `item_id` 在游戏中可能对应 `LocalSlot`，而角色卡和游戏物品界面保存的是当前 ID。

GameBridge 的现有链路已经验证为：

1. 从角色制作器的 `ChaControl.nowCoordinate` 读取服装部件的当前 ID。
2. 按性别和部位把部件转换为 `ChaListDefine.CategoryNo`。
3. 使用 `Manager.Character.Instance.chaListCtrl.GetListInfo(category, localId)` 读取原生 `ListInfoBase` 的名称。
4. 使用 `UniversalAutoResolver.TryGetResolutionInfo(category, localId)` 把当前 ID 反查为 `GUID + Slot + LocalSlot`，并补齐 manifest 的作者、版本、网站和 zipmod 路径。

所以 GameBridge 的可靠识别链是：

```text
当前物品界面/角色坐标的 localId
  + CategoryNo
  -> ChaListControl.GetListInfo
  -> UniversalAutoResolver.TryGetResolutionInfo
  -> GUID + 原始 Slot + LocalSlot + Property
```

名称只用于显示，不参与唯一匹配。

## 探针实现

`apps/tools/star-manager-game-item-probe/` 提供 BepInEx 插件 `StarManager.GameItemProbe.dll`。插件在 Unity 主线程执行初始化/手动触发的目录扫描、轻量当前状态读取和排队的换装命令：

- `UniversalAutoResolver.LoadedResolutionInfo` 的全部 UAR 记录；
- `ChaListControl.GetCategoryInfo` 中男性/女性服装、头发和 13 个配饰类别的原生列表；
- `CharaCustom.CustomBase.chaCtrl.fileHair` 与 `nowCoordinate` 的当前头发、服装和配饰部件。

每个原生列表项会输出：

```text
categoryNo / categoryName / categoryEnumName
localSlot / resolvedId / listId / originalId
kind / name / listIndex / distribution
mainManifest / mainAB / mainData
thumbAB / thumbTex / texAB
dictInfo（包含原生列表所有字段）
resolverRecords（可能有多个候选）
```

`originalId` 只有在 UAR 候选唯一时才会填入；多个候选时为 `null`，完整候选保留在 `resolverRecords`，避免把冲突物品错误映射到某一条记录。没有 UAR 记录的原版物品将 `resolverRecords` 置为空，并把当前原生 ID 作为原始 ID。

## 接口和输出

插件只绑定回环地址 `127.0.0.1:7880`：

```text
GET /api/status
GET /api/items
GET /api/items?category=240&guid=hyman.cloth.jinqipao
GET /api/item?category=240&localSlot=100017053
GET /api/resolve?category=240&localSlot=100017053
GET /api/current
GET /api/refresh
POST /api/apply
GET /api/command?id=<commandId>
```

首次初始化成功时，插件会生成一次完整快照并默认写入：

```text
<HoneySelect2>/BepInEx/config/StarManager.GameItemProbe.items.json
```

路径可以通过 BepInEx 配置中的 `Output/SnapshotPath` 修改。完整目录不会按定时器反复扫描；`/api/refresh` 只排队一次手动重建请求，实际抓取仍在游戏主线程执行。当前角色的 `hairs`/`clothes`/`faces`/`bodies`/`accessories` 会独立轻量更新，不会重建完整物品目录。

## 主线程换装命令

`POST /api/apply` 的 HTTP 接收线程不会访问 Unity 对象，只会将命令放入有上限的队列；插件每帧最多执行有限数量的命令。每个命令默认 15 秒过期，并保留最近一段时间的结果供查询。换装成功后只请求当前角色状态更新，不会触发 33000+ 物品和 83000+ UAR 记录的完整扫描。

直接指定游戏当前 ID：

```json
{"type":"clothes","categoryNo":240,"localSlot":100016311}
```

使用 zipmod 的 GUID 和 CSV 原始槽位严格映射：

```json
{"type":"clothes","guid":"hyman.cloth.jinqipao","categoryNo":240,"slot":1}
```

配饰指定角色配饰槽位 `slotNo`：

```json
{"type":"accessory","slotNo":0,"categoryNo":361,"localSlot":100000291}
```

头发必须显式指定与类别匹配的 `hairSlotNo`（`0..3`）：

```json
{"type":"hair","hairSlotNo":0,"categoryNo":300,"guid":"hyman.hair","slot":1}
```

`hairSlotNo` 不是物品的 `localSlot`，也不能跨类别复用；插件会按上面的固定映射再次校验。

面部类别使用 `type: "face"`。脸型、脸部肌肤/细节、胡子、眉毛、睫毛、眼影、眼睛高光、腮红、口红和痣/雀斑不需要额外栏位；美瞳 `317` 和瞳孔 `318` 必须提供 `facePartNo`（`0` 为左眼，`1` 为右眼）：

```json
{"type":"face","facePartNo":1,"categoryNo":317,"guid":"mod.face","slot":4}
```

身体类别使用 `type: "body"`。男性身体类别为 `8`（身体彩绘布局）、`131`（肌肤）、`132`（细节）、`133`（晒痕）；女性身体类别为 `231`（肌肤）、`232`（细节）、`233`（晒痕）、`313`（身体彩绘类型）、`334`（乳头）和 `335`（阴毛）。男性 `8` 修改 `paintInfo[index].layoutId`，女性 `313` 修改 `paintInfo[index].id`；两者都必须提供 `bodyPartNo`（`0` 为彩绘层 1，`1` 为彩绘层 2）：

```json
{"type":"body","bodyPartNo":1,"categoryNo":313,"guid":"mod.body","slot":4}
```

身体肌肤和细节会重建身体纹理，晒痕只更新晒痕纹理；`334`/`335` 分别调用原生乳头/阴毛刷新方法。

服装请求在当前角色性别对应的类别中转换为 `ChaControl.ChangeClothes(kind, localSlot, false)`；配饰请求校验 `slotNo` 为 `0..19` 后调用 `ChaControl.ChangeAccessory(slotNo, categoryNo, localSlot, parentKey, false)`；头发请求校验 `hairSlotNo` 为 `0..3` 且与 `categoryNo 300..303` 匹配后调用 `ChaControl.ChangeHair(hairSlotNo, localSlot, false)`；面部和身体请求按类别校验 `facePartNo`/`bodyPartNo` 后调用相应原生更新路径。上述调用在 `target: "hscene"` 时作用于选中的 H 场景角色。执行成功后只请求一次轻量当前角色状态刷新，不触发完整物品目录扫描。

提交响应是 `202`：

```json
{"accepted":true,"commandId":"...","status":"queued"}
```

使用 `GET /api/command?id=...` 查询 `queued`、`executing`、`succeeded`、`failed` 或 `expired`。失败结果带有 `errorCode`，包括 `not_in_editor`、`not_in_hscene`、`invalid_target`、`invalid_target_sex`、`invalid_character_index`、`target_not_found`、`target_mismatch`、`invalid_category`、`item_not_found`、`ambiguous_mapping`、`invalid_accessory_slot`、`invalid_hair_slot`、`queue_full` 和 `execution_error`。

## H 场景地图替换

物品管理器地图条目的右键菜单提供“替换 H 场景地图”。该操作提交 `POST /api/apply` 的 `type: "map"` 命令，目标固定为 `hscene`，不需要角色索引。原版地图的 `mapNo` 对应 `Manager.BaseMap.Change` 使用的地图键；模组地图的 `Map_kPlug.csv` 或作者目录 `Map_*.csv` 第一列通常只是占位值 `0`，不能直接作为运行时地图键。后端会返回模组地图的 `mainAB/mainData`，探针再按 `MapInfo.Param.AssetBundleName/AssetName` 从 `Manager.BaseMap.infoTable` 解析 Sideloader 注册后的真实地图 ID，只有无法匹配时才回退到请求中的 `mapNo`。仅有 mapinfo 而没有地图注册 CSV 的旧条目会显示为 `game-map:*`，需要重建数据库后才能被识别为可替换的模组地图。

探针在 Unity 主线程调用 `Manager.BaseMap.Change` 的现有重载，兼容当前 Map Selector Lite 使用的 `Change(int, Fade, bool)` 形态，并等待 `Manager.BaseMap.isMapLoading` 清零。加载完成后尝试重建 H 点列表并调用 `HSceneManager.HResourceTables.HPointInitData`，使新地图的 H 点位和场景控制器同步。地图加载沿用延迟命令队列，超时上限为 120 秒。资源路径比较会统一斜杠、大小写和 `abdata/` 前缀，并支持路径后缀匹配，以适配 zipmod 登记路径与运行时资源路径的差异。

这条链路不修改地图文件、zipmod 或数据库，只改变正在运行的 H 场景；必须先进入 H 场景并确保游戏内地图注册表已准备完成。若 `Manager.BaseMap` 或地图键不存在，命令会以 `not_in_hscene`、`invalid_map` 或 `execution_error` 失败。

编译验证（2026-10-05）：使用 `E:\game\HoneySelect 2 DX - TSYMQ` 中的游戏程序集和 BepInEx/Sideloader 引用执行 Release 构建。首次编译发现地图辅助方法被插入到 `Execute` 的服装分支内部，造成 C# 括号结构错误；将其移到同一类的独立方法区域后重新编译，结果为 0 警告、0 错误，产物为 `apps/tools/star-manager-game-item-probe/bin/Release/net472/StarManager.GameItemProbe.dll`。此验证只确认插件与当前游戏程序集兼容编译；H 场景中的实际地图切换仍需在游戏运行时检验。

## 构建和验证

```powershell
cd apps
dotnet build tools/star-manager-game-item-probe/StarManager.GameItemProbe.csproj `
  --configuration Release `
  -p:GameDir="E:\game\HoneySelect 2 DX - TSYMQ"
```

2026-08-27 已使用当前 HS2 安装的 `BepInEx.dll`、`Assembly-CSharp.dll` 和 `HS2_Sideloader.dll` 构建通过，输出位于：

```text
apps/tools/star-manager-game-item-probe/bin/Release/net472/StarManager.GameItemProbe.dll
```

本次已在当前 HS2 安装的引用上构建通过；安装新 DLL 后需要重启游戏，让 BepInEx 加载新版本，再通过 `/api/apply` 和 `/api/command` 验证实际运行时换装。日志中的 `Captured ...` 应只在首次初始化或手动 `/api/refresh` 后出现。

## 与右键换装的适用边界

这个探针已经解决“数据库物品如何对应游戏实际 ID”的观测问题，并提供了右键换装所需的游戏侧写入入口。Star Manager 当前通过后端固定回环代理接入，右键流程使用：

```text
数据库 CSV item_id + CategoryNo + GUID
  -> 探针 / GameBridge 的 resolver 记录找到 LocalSlot
  -> POST /api/apply 入队
  -> 插件主线程调用 ChaControl 的换装流程
  -> 轮询 /api/command 和 /api/current
```

如果一个 GUID、CategoryNo、原始 Slot 仍对应多个候选，调用方必须显示候选或要求用户确认，不能用 `name` 自动选择。原版物品没有 GUID 时，应使用 `CategoryNo + Coordinate ID/localSlot`。

Star Manager 当前界面把服饰类别 `140`、`141`、`144`、`147`、`240`–`247`、头发类别 `300`–`303`、面部类别 `110`–`112`、`121`、`210`–`212`、`314`–`320`、`322`、`323`、身体类别 `8`、`131`–`133`、`231`–`233`、`313`、`334`、`335` 和饰品类别 `351`–`363` 放入换装入口。普通物品浏览通过右键菜单提交换装；装配模式下点击右侧角色栏位后，左侧筛选结果改为通过鼠标左键直接提交到该栏位。服饰提交到对应服装栏位，头发提交到类别匹配的 `hairSlotNo` `0`–`3`，面部提交到当前面部栏位，美瞳/瞳孔提交到当前栏位的 `facePartNo` `0` 或 `1`，身体提交到当前身体栏位，身体彩绘提交到当前栏位的 `bodyPartNo` `0` 或 `1`，饰品提交到当前栏位 `partIndex` 对应的角色 `slotNo` `0`–`19`；装配模式中每个配饰槽可先指定 `351`–`363` 的部位类别，再筛选并提交该部位饰品。头发颜色预设 `305`、发网格/发型选项资源 `306`、姿势和地图等其它类别仍是只读浏览资源。

### Star Manager 集成边界

- 前端调用 `/game-item-probe/apply`，后端只代理到 `127.0.0.1:7880`（可用 `STAR_MANAGER_GAME_ITEM_PROBE_PORT` 覆盖），并通过 `/game-item-probe/command` 轮询结果。
- 默认换装只影响当前 `CharaCustom.CustomBase.chaCtrl`；若请求显式使用 `target: "hscene"`，则只影响所选的 H 场景 `ChaControl`。普通模式从右键菜单提交，装配模式从已筛选物品的左键提交；不会写入数据库、zipmod、CSV 或服装卡。角色制作器单件服饰/配饰换装会同步内存中的 `chaFile.coordinate`，因此用户随后通过游戏原生保存人物卡时会保存当前物品；探针不自行创建或写入人物卡文件。原版物品使用 `CategoryNo + item_id/localSlot`，模组物品使用 GUID + CategoryNo + CSV slot。
- 探针端口不携带游戏目录认证；调用方必须确认当前运行并占用该端口的 HS2 与 Star Manager 选中的游戏目录一致，否则可能对另一份游戏进程中的角色执行操作。
- 命令 `succeeded` 只表示游戏原生换装方法已接受调用，不代表所有贴图已完成异步加载。
- 插件未运行、未进入角色制作器、类别无效、头发栏位与类别不匹配、物品缺失、映射冲突、队列满和命令超时都必须作为失败反馈；前端不得回退到名称匹配。
- 后端代理使用固定 allow-list，不接受来自前端的任意目标 URL 或任意探针路径。
- 装配模式读取 `/game-item-probe/current` 时，Star Manager 后端对模组物品按 `GUID + CategoryNo + CSV slot` 查询本地物品库，对原版物品按所选 `game_dir + CategoryNo + localSlot` 查询 `builtin_items`；只有唯一匹配且存在缩略图缓存时才附带 `thumbnailUrl`。冲突映射、索引未收录或缩略图缺失的状态保留占位图，不按名称猜测。
- 探针仍会返回 `characterName`（`ChaFile.parameter.fullname`）供接口数据使用；装配模式界面当前只显示“角色编辑器”，不显示人物姓名、角色文件名或坐标。姓名读取失败不影响当前装配栏位读取。

## 适用边界与安全

- HTTP 只监听 `127.0.0.1`；不应改为对外网卡监听。
- 不能在 HTTP 工作线程直接调用 Unity API；所有 `ChaControl` 调用都发生在 `GameItemProbePlugin.Update()`。
- `localSlot` 是当前游戏解析后的 ID；GUID + `slot` 是严格映射输入，若映射到多个不同的 `localSlot` 会拒绝执行。
- `hairSlotNo` 是 `ChaFileHair.parts` 的栏位索引，必须按 `300→0`、`301→1`、`302→2`、`303→3` 固定映射提交；不能用类别或 `localSlot` 以外的名称猜测目标栏位。
- `bodyPartNo` 只用于类别 `8`/`313` 的身体彩绘，接口限制为 `0..1`；男性 `8` 使用 `paintInfo[index].layoutId`，女性 `313` 使用 `paintInfo[index].id`。身体其它类别按角色性别映射，男性不能使用女性专属的 `334`/`335`。
- 当前实现调用游戏原生换装方法，不依赖 GameBridge DLL；这样探针可以独立安装，但不会自动复用 GameBridge 的额外通知/颜色同步逻辑。
- 资源加载是游戏侧异步行为；命令成功表示原生换装调用已接受，不代表所有贴图已经完成加载。
- `0.8.0` 已完成当前 HS2 程序集中的 `ChangeHair` 签名、类别映射、面部/身体状态读取和人物卡选择性读取优化；人物卡读取会先同步 `ChangeNowCoordinate`，再复现原生 `Reload` 调用链，并临时关闭 `customLoadGCClear`。不再直接调用 `ReloadAsync` 或额外的服装/装饰聚合协程。选择性读取的接口契约与边界见[人物卡选择性读取](game-card-loading.md)。
- `0.7.1` 已在当前 HS2 角色编辑器中完成“仅衣服”和“仅装饰”实测：两次命令均返回 `succeeded`，仅装饰不会覆盖已读取的服装，用户确认人物、服装和装饰在画面中均正常显示。
- `0.8.0` 增加面部栏位写入。脸型使用 `ChangeHead`，面部贴图类别使用游戏原生面部更新方法；眼睛类别 `317`/`318` 通过 `facePartNo` 严格绑定左右眼。当前完成程序集级编译验证和代理 payload 测试，仍需将新 DLL 安装到目标 HS2 并在角色制作器内逐类实机验证资源加载结果。
- `0.9.0` 增加身体栏位写入。身体类别已加入静态目录扫描和装配模式；普通身体项直接执行，身体彩绘通过 `bodyPartNo=0/1` 绑定彩绘层。当前完成代码接入和代理 payload 测试，仍需将新 DLL 安装到目标 HS2 并在角色制作器内逐类实机验证资源加载结果。
- `0.9.0` 增加 H 场景角色枚举、完整当前装配状态和单件物品目标。通过 `Manager.HSceneManager.Instance.Hscene` 获取活动场景，再按 `sex + characterIndex` 调用 `GetFemales()`/`GetMales()`；服装、头发、面部、身体和配饰均只执行对应的原生单件更新方法。
- `2026-09-24` 增加 H 场景人物卡完整读取：解析器接受 `target: "hscene"` 的 `type: "card"`，使用 `LoadCharaFile → ChangeNowCoordinate → Reload`；后端 payload 测试、前端生产构建和当前 HS2 程序集编译均已通过。
- `2026-09-24` 修复 H 场景人物卡加载超时：完整 `type: "card"` 流程使用 120 秒专用延迟超时。此前沿用 12 秒通用超时，遇到 `ChaControl.Reload`、Sideloader 或第三方角色控制器同步耗时时，会在人物卡已经写入后误报 `execution_error`。该调整不改变普通单件换装和角色编辑器人物卡读取。
- `2026-09-25` 根据 `HS2_HCharaSwitcher` 实机探针记录移除额外 HScene 控制器重绑定和后台队列锁；原生 `Reload` 返回后直接释放命令队列，避免连续读取时后续命令过期。
- `2026-10-11` 修复装配模式单件服饰/配饰换装后保存人物卡仍保留旧服饰的问题。调查当前 HS2 `Assembly-CSharp.dll` 的 IL 后确认：`ChangeClothes` 和 `ChangeAccessory` 启动的协程把运行时状态写入 `ChaControl.nowCoordinate`，而 `ChaFileControl.SaveCharaFile` 直接序列化 `chaFile.coordinate`；原生编辑器 UI 另有同步步骤，探针原先没有复现。`0.9.6` 在调用原生换装方法前把目标服装或配饰字段写入 `chaFile.coordinate`，保持 `nowCoordinate` 的旧值供原生 `forceChange=false` 判断，然后仍调用原生 `ChangeClothes`/`ChangeAccessory` 负责资源加载。配饰的 `parentKey` 从同一 `ListInfoBase` 解析，显式请求值优先。插件已使用目标 HS2 程序集 Release 构建通过（0 警告、0 错误）。适用边界：这是单件运行时换装的卡片持久化修复，不替代模组异步资源加载；保存前仍应确认画面和 `/api/current` 已显示目标物品，H 场景角色的运行时状态不会自动变成一个新的角色卡文件。
- `2026-10-11` 增加服装和配饰栏位清除语义：装配模式清除按钮对服装提交对应 `categoryNo + localSlot=0`，对配饰提交 `categoryNo=350 + localSlot=0 + slotNo`；探针对服装允许空栏位即使 `ChaListControl` 没有 `localSlot 0` 的列表项，并先将对应 `ChaFileCoordinate.parts[kind].id` 写为 `0`，再调用 `ChangeClothes(kind, 0, false)`。配饰沿用已有的 `categoryNo=350/id=0` 空物品路径，调用 `ChangeAccessory(slotNo, 350, 0, "", false)`。两种操作只影响当前角色或选中的 H 场景角色，不删除物品库数据，也不创建人物卡文件。
- 装配模式栏位二次点击定位使用探针当前项的 `resolverRecords`。模组项按 `GUID + CategoryNo + CSV slot` 查询物品库，原版项按 `CategoryNo + localSlot` 查询；探针只提供当前状态和解析记录，不执行定位或列表滚动。
