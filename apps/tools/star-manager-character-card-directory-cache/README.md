# Star Manager Character Card Directory Cache

这是一个可回退的 HS2 BepInEx 插件。它只替换 `CustomCharaFileInfoAssist.AddList` 的目录元数据阶段：
从 Star Manager 的只读 SQLite `character_cards` 表创建 `CustomCharaFileInfo`，并按当前目录直接读取源卡截止到 `IEND` 的封面。后台快照只保存索引元数据。用户点击卡片时仍使用游戏原生的 `LoadCharaFile`，插件不修改
人物卡文件、不写 SQLite，也不补丁原生卡片点击加载方法。

插件只在以下条件全部满足时跳过原生目录扫描：数据库可读、目录下每个 PNG 都有当前大小和 `mtime_ns` 匹配的
索引行、目录位于 `UserData/chara/female` 或 `male`，封面可读，并且调用没有要求预设卡。任一条件失败时走原生流程。

配置文件为 `BepInEx/config/star.manager.charactercarddirectorycache.cfg`：

- `Cache/DatabasePath`：现有 `star_manager.sqlite` 的绝对路径；为空时读取 `STAR_MANAGER_RUNTIME_DIR`。
- `Cache/RefreshSeconds`：后台快照刷新间隔，范围 10..600 秒。
- `General/Enabled`：重启后生效。

构建：

```powershell
dotnet build tools/star-manager-character-card-directory-cache/StarManager.CharacterCardDirectoryCache.csproj `
  --configuration Release `
  -p:GameDir="E:\game\HoneySelect 2 DX - TSYMQ"
```

安装 `bin/Release/net472/StarManager.CharacterCardDirectoryCache.dll` 到游戏的
`BepInEx/Plugins/StarManager/`，设置数据库路径后重启游戏。日志会记录命中或回退原因。

诊断日志使用以下前缀：`Character-card directory cache hit` 表示该目录跳过了原生完整卡片读取；`Character-card directory cache fallback` 后面的原因表示该次调用保留原生流程。数据库快照就绪只说明 SQLite 可读，不等于某个目录已经命中。

插件要求当前 HS2 程序集仍存在以下签名：

```text
CustomCharaFileInfoAssist.AddList(
  List<CustomCharaFileInfo>, string, byte, bool, bool, bool, bool, ref int)
```

如果游戏更新改变该签名，Harmony 补丁会自动禁用并保留原生行为。
