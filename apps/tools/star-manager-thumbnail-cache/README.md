# Star Manager Thumbnail Cache 0.3.2

HS2 Windows BepInEx 插件，为角色制作器原生物品选择列表复用 Star Manager 现有 SQLite 与 PNG/JPEG 缩略图。按文件头识别格式，兼容扩展名为 `.png` 的 JPEG。不依赖 Star Manager 进程常驻，不新增磁盘索引，不修改游戏 DLL、数据库或缓存原图。

## 安装

Star Manager 在选择或恢复 HS2 游戏目录时，会自动安装/更新 `StarManager.ThumbnailCache.dll` 到 `BepInEx/Plugins/StarManager/`，并在 `BepInEx/config/star.manager.thumbnailcache.cfg` 中同步 `[Cache] DatabasePath` 到当前运行目录的 `runtime/star_manager.sqlite`。其他配置项会保留；游戏关闭时完成文件更新，之后重新启动游戏。

手动安装时，将构建产物 `StarManager.ThumbnailCache.dll` 放到游戏的 `BepInEx/Plugins/StarManager/`，并将下方配置中的 `DatabasePath` 改为现有数据库的绝对路径。

```ini
[General]
Enabled = true
ReloadKey = F8

[Cache]
DatabasePath = D:\path\to\Star_Manager\runtime\star_manager.sqlite
ThumbnailDirectory =
RefreshSeconds = 60

[Performance]
MemoryMiB = 128
MainThreadBudgetMs = 2
ThumbnailMaxSide = 256
PrefetchItems = 24
NativeReadMiB = 512
NativeReuseMiB = 32
NativeIdleMs = 150
NativeFailureCooldownSeconds = 30
```

`DatabasePath` 必须指向已经建库的实际数据库。开发版通常是 `apps/backend/runtime/star_manager.sqlite`；打包版通常是 EXE 同级 `runtime/star_manager.sqlite`。`ThumbnailDirectory` 留空时使用数据库同级 `thumbnails/`。数据库路径留空则尝试 `STAR_MANAGER_RUNTIME_DIR`；两者均未提供时插件记录提示并保留原生行为。路径配置变更需要重启游戏。

支持 Windows 10/11 的系统 `winsqlite3.dll`、Windows Imaging Component（WIC）、BepInEx 5 与 HS2 Sideloader。0.3.2 在 0.3.1 的 WIC/GDI+ 修复基础上增加整段 `Update()` 耗时、慢帧、重复解码和准备结果统计；已准备结果按当前可见绑定优先上传，纹理只在容量或条目数超限时按 LRU 淘汰；失败的原生回退按 key 做有界冷却，避免损坏/缺失资源被反复读取。仅注入 `HoneySelect2.exe`；不注入 Studio/VR。无需复制 SQLite 驱动、游戏 DLL 或验证程序。

## 行为

- 在主线程中对 `CustomSelectScrollViewInfo.SetData` 做特征校验，仅替换缩略图加载/创建/赋图代码，保留 Toggle、事件和新物品状态。游戏方法不匹配时取消本插件补丁。
- 后台通过系统 SQLite 以 `SQLITE_OPEN_READONLY` / `query_only` 读取 `mod_items`、`zipmods` 与当前游戏的 `builtin_items`。单次事务只读取行，结束连接后才检查文件；支持 WAL，不复制数据库，不建立/迁移表。
- 按类别、UAR 的 `category + localSlot` 到 GUID/原始 slot 映射、ThumbAB/ThumbTex 匹配。Sideloader 当前 provider/archive 路径不再作为硬条件；数据库读取阶段仍校验 zipmod 位于当前游戏 `mods/`、大小和修改时间新鲜、状态有效且缓存文件存在。重复数据库身份、重复 UAR local mapping、改动的 zipmod、stale/失败行、跨资源引用或资源名不一致的模组项走原生回退。这样可避免 Sideloader 运行时路径表示与建库路径不同导致全部缓存被拒绝，同时保持源文件新鲜度和资源身份校验。
- 后台读取 PNG/JPEG，检查文件头与源尺寸，再用 WIC 内置 PNG/JPEG 解码器和原生内存流解码、按比例缩小，输出 Unity 底部起行的直通 alpha RGBA32。缩小时先转换预乘 alpha，避免透明边缘色晕；每次调用独立管理 COM 初始化、原生接口及流生命周期，不使用托管流回调和运行时 COM 包装器。默认最长边 256px，不放大小图；`ThumbnailMaxSide` 可设 64..512，重启生效。主线程仅 `LoadRawTextureData` / `Apply(false,true)` 上传小纹理、创建 Sprite，所有压缩图片路径（含 Sideloader PNG 提供者）都不再调用 `LoadImage`。
- 当前绑定行优先，沿列表移动方向预取附近物品；256 条待处理上限，读取/解码/等待上传中的相同 key 持续合并，过期需求在解码前后丢弃。最多暂存 4 张已解码 RGBA，每张最多 1 MiB（默认最多 256 KiB），另有一个原生结果和运行中的解码工作；已准备结果中当前可见绑定优先上传。每帧最多上传一张 RGBA 图片。
- 原生回退沿用后台 ZIP 读取、外层解压及 Unity 异步 bundle/asset 加载；ZIP 读取复用游戏 Sideloader SharpZipLib。新增单条 bundle 字节复用，默认最多保留 32 MiB（`NativeReuseMiB=0` 关闭，0..128，重启生效），避免连续请求同一 bundle 的不同纹理时重复读取/外层解压；源路径、归档成员、文件大小和修改时间共同决定有效性。每次返回独立字节副本，再进行 CAB 随机化，避免修改保留数据。该 CPU 内存及请求副本不包含在纹理预算内。等待列表稳定默认 150ms，并可取消失去可见需求的请求；Unity bundle/asset 创建仍是逐请求异步处理。
- 原生回退失败按 key 保留最多 2048 条冷却记录，默认 30 秒（`NativeFailureCooldownSeconds`，5..600）；冷却到期后，可见失败条目能够自动重试，F8 清除冷却和 bundle 字节复用。源变化也会使字节复用失效，但失败条目仍最多等待剩余冷却时间。取消请求不写入失败冷却；损坏资源包或缺失纹理本身仍需修复。
- 默认 128 MiB 插件纹理预算，当前活动格子固定驻留；只有超过纹理预算或 4096 个条目时才按最近使用淘汰，避免仅因短时间离开列表就重复解码。隐藏列表保留绑定信息，重新显示时能够恢复已淘汰图片；销毁的游戏纹理也会重新请求。只销毁插件自己的 Sprite/纹理，不销毁借用的原生纹理。
- 默认 60 秒重新查询，比较数据库更新时间与图片大小/时间戳来识别同路径替换；未变的缓存绑定保留，避免周期性清空再赋图。F8 可手动刷新数据库并重建运行时映射。模组变更后建议重启游戏，避免已加载资源与磁盘版本不同。

`MainThreadBudgetMs` 仍是操作间预算，不能承诺单帧绝不超过 2ms：纹理上传、Sprite 创建、驱动以及 Unity 异步请求的完成处理不能抢占。压缩图片解码与缩放已经移出主线程，不能再用该预算解释为分片解码。

源图保护上限为 32 MiB 文件、32768 单边及 64M 像素，分配前检查 PNG IHDR / JPEG SOF；旧版 4096 单边 / 4M 像素限制内外的正常大图均统一后台缩小。超过新上限、未知格式、损坏或读取失败仍走原生回退。WIC 单次解码不能中途抢占，但只阻塞后台工作，阶段之间检查取消；同一时间最多一个缓存解码和一个原生图片解码。完整源图的瞬时 CPU 内存不包含在 GPU 软预算内。GPU 预算是 `width*height*4` 估算，不包含游戏自己的 bundle、驱动和 Sprite 对象开销，活动图片也可能超过预算。

日志位于游戏 `BepInEx/LogOutput.log`。搜索 `Star Manager Thumbnail Cache` / `Thumbnails`。每 30 秒输出累计统计，正常卸载时补充 `Thumbnails final`；原生崩溃不能保证输出 final。

| 字段 | 含义 |
| --- | --- |
| `png/jpeg/resized/decoded` | 已成功上传的图片格式/缩小/总量，含原生 PNG/JPEG provider |
| `workerDecodeMs` | 已成功上传图片的累计后台解码耗时，保持旧字段含义 |
| `cacheDecoded/cacheDecodeMs/redecoded` | 缓存工作线程实际完成的解码数/累计耗时/相同 key 的额外成功解码次数，包含解码后因过期而未上传的结果，不包含原生图片 provider；key 包含记录版本和路径 |
| `prepared` | 缓存结果进入主线程缓冲的累计数量，包含错误结果 |
| `uploadMs/maxUploadMs/slowUploads` | 主线程上传累计/最大耗时/至少16ms次数 |
| `updateCount/updateMs/updateAvgMs/maxUpdateMs/slowUpdateFrames` | 插件整段 Update 的次数/累计/平均/最大耗时/至少16ms次数；包含映射维护、绑定扫描、回退轮询、淘汰和统计日志，不等于整个游戏帧时间；当前采样帧在下一次统计中计入 |
| `bindCount/bindMs/maxBindMs` | 游戏 SetData 调用中的绑定与预取次数/累计/最大耗时，与 Update 分开统计 |
| `nativeCooldown/nativeReadReuse` | 冷却跳过的回退尝试数/同一 bundle 字节复用命中数 |
| `nativeFailureKinds` | 最终回退失败阶段计数：source/provider/read/bundle/texture/request/upload 等，非逐候选资源失败总数 |

图片准备错误带实际路径；回退错误带阶段。开启 BepInEx Debug 日志后记录至少16ms的 `RGBA upload`。

## 构建与验证

在仓库根目录 PowerShell 执行：

```powershell
$env:DOTNET_CLI_HOME = Join-Path (Get-Location) 'apps/.dotnet-home'
dotnet build apps/tools/star-manager-thumbnail-cache/StarManager.ThumbnailCache.csproj -c Release '-p:GameDir=E:\game\HoneySelect 2 DX - TSYMQ'
dotnet run --project apps/tools/star-manager-thumbnail-cache/validation/StarManager.ThumbnailCache.Validation.csproj -c Release '-p:GameDir=E:\game\HoneySelect 2 DX - TSYMQ'
```

DLL 输出到 `bin/Release/net472/`。验证程序创建隔离数据库，检查中文、SQL 参数、只读拒写、未 checkpoint 的 WAL、源文件变动、重复身份、原版路径迁移、队列优先级、在途去重和取消；调度夹具检查可见优先随滚动变化、无容量压力不淘汰、LRU/可见/在途固定驻留、失败冷却到期/容量/F8清理及 bundle 字节复用的 CAB 不可变性、源文件替换、读限制和取消；图片夹具检查 JPEG 伪扩展名、透明度/通道/上下方向、索引色、5000px 大图缩小、损坏/安全限制和 200 次双线程解码；检查程序集不再引用 `System.Drawing` / `System.IO.Compression`，主线程 IL 不再调用压缩解码。保留实际游戏方法 IL 的替换范围、分支标签和 UI 调用检查。测试夹具生成仍使用 .NET Framework 的 System.Drawing，与游戏内插件依赖无关。它不启动 Unity、不实例化插件，也不验证游戏内 detour/画面。

`validation/mono-smoke/` 将同一套解码器编译为无游戏依赖的独立 EXE；`validation/run_mono_decoder_smoke.py` 通过 Python ctypes 在独立进程加载目标游戏 Mono 和 Managed 标准库，执行双线程真实缓存解码。先用 `dotnet build apps/tools/star-manager-thumbnail-cache/validation/mono-smoke/MonoDecoderSmoke.csproj -c Release` 构建，再向脚本依次传入游戏目录、数据库、EXE 和样本清单输出路径。数据库只读，样本清单写入工作区；不启动游戏。2026-10-21 目标 Mono 通过 175 张实际图片（PNG=114、JPEG=61、缩小=162），覆盖全部 JPEG 和旧限制超尺寸 PNG。此结果验证目标 Mono 与 WIC 的接口兼容性，尚不包含游戏内纹理上传与画面验证。

可额外传入数据库、缩略图根目录、游戏目录三个参数做只读查询抽查；或传 `--audit-images <数据库路径>`，按数据库 ready/ok 路径去重，检查所有文件头，解码全部 JPEG、旧限制下超尺寸 PNG 及确定性抽样的普通 PNG。统计仅表示文件兼容性，不表示这些图片均通过源文件/运行时提供者匹配。

游戏方法 IL 由 180 条变为 147 条，缩略图原始加载及 Sprite 创建已被替换。各版本验证记录见 [游戏物品运行时探针](../../docs/game-item-probe.md)。游戏内颜色/方向、快速滚动、切换分类、内存回收、其他 Harmony 插件兼容性与实际帧时间仍需实机验证。此版本只影响角色制作器原生物品缩略图，不加速物品点击后的模型/材质加载。

追踪证据和设计边界见 [游戏物品运行时探针](../../docs/game-item-probe.md)。
