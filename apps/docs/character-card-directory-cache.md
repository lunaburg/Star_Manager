# 人物卡目录缓存插件

## 背景和根因

HS2 人物卡目录的原生入口是 `CharaCustom.CustomCharaFileInfoAssist.AddList`。对每个 PNG，原生实现都会创建 `ChaFileControl`，同步调用 `LoadCharaFile(string, byte, bool, bool)`，读取人物卡数据后才创建 `CustomCharaFileInfo`，最后由 `CustomCharaScrollController.CreateList` 创建目录行。一次 124 张卡的实机探针记录到 135 次完整 `LoadCharaFile`、约 5936 ms，相关读取全部发生在 Unity 主线程，GC 增长约 515 MiB。

## 实现边界

`StarManager.CharacterCardDirectoryCache` 是一个可回退的 BepInEx/Harmony 插件。`AddList` 补丁负责目录元数据阶段：

1. 后台线程以只读方式打开 Star Manager 的 `star_manager.sqlite`，查询 `character_cards` 中 `parse_status='ok'` 的行。
2. 从 `file_path` 推导 `UserData/chara/female` 或 `male` 和性别，从 `file_name`、`chara_name`、`card_uid`、`metadata_file_size`、`metadata_modified_ns`创建轻量记录。
3. 进入目录时只枚举当前目录顶层 PNG，并逐项核对数据库中的文件大小和 `mtime_ns`。全部命中后直接创建 `CustomCharaFileInfo`，按当前目录从源卡读取截止到 `IEND` 的封面并写入 `pngData`。后台快照只保留元数据。
4. 任一记录缺失、路径不在人物卡目录、性别分支不匹配、文件签名变化、SQLite 不可读，或者调用要求下载卡/预设卡时，返回 `true` 继续执行原生 `AddList`。
5. 插件不补丁 `LoadCharaFile`，不改人物卡文件，不写 SQLite。点击目录卡片后的完整加载仍由游戏原生流程处理。

插件会检查 `AddList` 的参数签名和 `CustomCharaFileInfo` 必要字段；游戏更新导致签名或字段变化时不会安装补丁，保留原生目录行为。

### 0.1.7 列表封面

`SetData` 的补丁只接管本地女卡、男卡的封面绘制。原方法继续绑定行数据、选中状态和事件，点击仍完整加载原卡。缩略图使用后台 WIC 解码并等比缩到最长边 352 px。未命中时使用游戏占位图，可见项优先，沿滚动方向最多预取 24 项。每帧最多上传两张，开始下一张前检查约 2 ms 的调度预算。

纹理按文件路径、大小和修改时间复用，默认估算预算为 64 MiB，当前正在显示的纹理保留。回收行时只给仍绑定对应卡片的行赋图。无法匹配游戏方法时回到原生列表，也可以用 `[Thumbnails] Enabled=false` 关闭封面加速，保留目录索引加速。

BepInEx 日志的 `Character-card thumbnails` 记录命中、上传、回退、失败、内存和最长上传耗时。使用目标游戏程序集检查了补丁分支、原生回退和行状态。目标游戏 Mono 对 60 张真实人物卡封面完成 WIC 解码，其中 24 张需要缩小。

2026-11-22 实机复测 `古装/s` 时，纯滚动的最长一次采样覆盖 217 个列表活动帧及 1770 次行绑定，同步封面转换 0 次，最长帧 26.1 ms。另一段滚动出现 308.1 ms 的孤立慢帧，该帧行绑定耗时 0.25 ms。同次游戏的缩略图日志记录 1133 次上传、3044 次缓存命中、最多约 64 MiB 纹理、单次上传最长 2.87 ms，回退及失败均为 0。切换到该目录的首屏仍观测到约 573 ms 的帧。帧样本来自实际浏览操作，未执行固定输入的基准对照。

## 数据库和缓存边界

0.1.6 起插件使用已有 `character_cards` 索引和源卡封面，独立于旧版 `card_previews/`。数据库路径由 Star Manager 自动安装流程写入 `BepInEx/config/star.manager.charactercarddirectorycache.cfg` 的 `[Cache] DatabasePath`；也可以手动设置该字段，或设置 `STAR_MANAGER_RUNTIME_DIR` 后留空。

`star_manager.sqlite` 还包含收藏、评分、标签和成就状态。插件只读打开数据库，并在每轮刷新建立自己的内存快照。源 PNG 的大小或 `mtime_ns` 变化会让该目录回退到原生流程，等待下一次建库更新索引。

## 构建和安装

```powershell
dotnet build tools/star-manager-character-card-directory-cache/StarManager.CharacterCardDirectoryCache.csproj `
  --configuration Release `
  -p:GameDir="E:\game\HoneySelect 2 DX - TSYMQ"
```

发布构建通过 `npm run stage:plugins` 将 DLL 放入 `apps/tools/StarManager/`，Star Manager 启动或选择游戏目录时会和其它 Star Manager 插件一起复制到 `BepInEx/Plugins/StarManager/` 并同步数据库路径。手工安装时复制 `bin/Release/net472/StarManager.CharacterCardDirectoryCache.dll`，重启游戏后查看 BepInEx 日志中的 `Character-card directory database ready`。

判断实际目录是否命中时，还要查看同一日志中的 `Character-card directory cache hit`。若出现 `Character-card directory cache fallback: ...`，后面的原因就是该目录继续使用原生读取的原因；`database ready` 只代表数据库快照成功建立。

### 2026-10-25 实机回退诊断

目标游戏当前加载的是 `0.1.3`，数据库快照为 2531 张卡。打开 `UserData/chara/female/` 和 `female/ls/` 时均记录了 `Character-card directory cache fallback: download-or-preset`，没有记录 `cache hit`；因此这两次目录仍走原生 `AddList`，人物卡数量多时的主线程读取和 GC 卡顿仍会出现。当前日志只合并记录了两个布尔条件，不能判断究竟是 `useDownload` 还是 `preset` 触发回退。

`0.1.4` 增加了 `useDownload`、`preset`、`useMyData` 和 `isFindSaveData` 的逐项日志。实机结果显示普通 `UserData/chara/female` 和 `female/ls` 目录为 `useDownload=true, preset=false`，而数据库和文件签名均可校验。`0.1.5` 因此只对 `preset=true` 保留原生回退，允许普通本地目录继续使用数据库缓存；目录仍必须通过 SQLite 记录、性别、文件大小和修改时间校验。若数据库校验失败，仍回退原生流程。

## 验证结果和限制

2026-10-25 对实际数据库做了只读校验：2530 条 `parse_status='ok'` 记录全部位于 female/male 目录，文件大小和 `mtime_ns` 全部匹配，2530 条 `preview_cache_path` 均存在。这次校验针对仍使用预览副本的旧版插件。

0.1.6 使用实际 HS2 程序集构建，通过真实人物卡验证 DLL 只返回 PNG 封面字节。游戏内目录命中和滚动性能仍需实机验证。

仍需在目标游戏中确认：女卡和男卡目录、卡片点击后的单张原生加载、缩略图显示、筛选/排序/收藏标记，以及制造一条缺失或过期索引后的原生回退。插件只填充目录必要字段，原生从完整 `ChaFile` 派生的性格、声音、身高、胸围、发型、生日、特征和部分分类标记不会在缓存命中时重新计算；若某版本 UI 依赖这些字段，应关闭插件或让该目录回退原生流程。

相关证据和原生读取审计见[人物卡读取审计探针](character-card-read-probe.md)；缓存路径和清理边界见[缓存与运行时文件登记](runtime-cache-registry.md)。
