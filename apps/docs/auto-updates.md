# GitHub Releases 自动更新

## 当前方案（2026-11-06）

Windows x64 发行采用 electron-builder NSIS 安装包和生产依赖 electron-updater。更新源固定为 `lunaburg/Star_Manager` 的 GitHub Releases；不在客户端保存 GitHub Token。仓库的更新资源必须可公开访问。私有源码如需保密，应另建公开发行仓库并同步修改 `build.publish` 与发行校验脚本。

### 当前发行：V0.1.0 覆盖版与 V0.1.1 撤下（2026-11-07）

- 用户明确要求将包含启动更新弹窗及按版本忽略的当前工作区作为 `V0.1.0` 正式版覆盖发布，并删除 `V0.1.1` 发布。已将 `package.json` 和 `package-lock.json` 的应用版本同步为 `0.1.0`，完整重建 Windows x64 NSIS 安装包。
- [V0.1.0](https://github.com/lunaburg/Star_Manager/releases/tag/V0.1.0) 的三个正式附件已替换，`draft=false`、`prerelease=false`，`/releases/latest` 确认返回 `V0.1.0`。安装包为 121125159 字节（约 115.5 MiB），SHA-256 为 `ed858ebe1c38ce92e8835f7321592be3a68c23abc6c90c880a636077bfe4fd83`；blockmap 为 `b2c1f809445caca1adb7613d84722a3f5b66fd9b1f8205a5e498db306315d689`，latest.yml 为 `7911e4fd9a11ba574316dae2cd3c55821e9830ecebd9080839b679410c5ee3d3`。三份 GitHub 附件的大小及 SHA-256 均与本地构建一致，最终无暂存/备份附件。
- 先上传并验证完整新附件再替换旧附件；确认 V0.1.0 正式 Latest 后，已删除 `V0.1.1` Release 及其附件，按标签查询 Release 返回 404。Git 标签未删除或改写；V0.1.0 标签仍指向 `5387cac21a7ad388c427f5937af45ec56a3f0c13`。工作区源码未提交/推送，发行说明继续说明源码归档与工作区构建的差异。
- 此次通过完整 `package:win`、`release:verify`、冻结后端维护门禁 smoke、隔离 NSIS 的 9 组路径和升级/卸载 runtime 保留测试，以及更新弹窗的隔离交互回归；另验证 ASAR 内版本、ignore IPC 和弹窗 bundle，打包后 renderer 字节与通过交互测试的构建一致。49 项 Electron、100 项 renderer 单元回归已在上一轮功能完成时通过，本轮只修改应用版本并重新打包。未对用户安装执行真实覆盖或自动重启升级；安装包未签名。
- 同版本覆盖不会触发旧 0.1.0 的版本更新；已安装旧 0.1.0 或撤下的 0.1.1 的用户须手动下载安装本包，客户端仍禁止自动降级。发布校验记录位于 `apps/artifacts/release-0.1.0-20261107/published.json`。下方 V0.1.1 记录是历史发布过程，已由本次操作取代。

### V0.1.1 工作区安装版发布（2026-11-07）

- 用户授权打包当前应用并发布最新正式 Release。核对 GitHub 最新为 `V0.1.0` 后，按发布约定将 `package.json` 与 `package-lock.json` 的应用版本同步递增为 `0.1.1`，使用当前工作区执行完整 `npm run package:win`。
- [V0.1.1](https://github.com/lunaburg/Star_Manager/releases/tag/V0.1.1) 已正式发布，`draft=false`、`prerelease=false`，并经 `/releases/latest` 确认为 Latest。三个同次构建附件上传后逐项核对 GitHub SHA-256 和字节数，无备份附件。安装包 `Star_Manager-Setup-0.1.1-x64.exe` 为 121123958 字节（约 115.5 MiB），SHA-256 为 `b6cd6d266c08c5cdbdadceac7df0a01b4341ec37d2c30cb12c7fb67f58b7366f`；blockmap 为 `fc57a0692decdb032001277c7fe276a0fd936854584ad55f3981ed03c5f7db91`，latest.yml 为 `fa7ec60d28546b8b0f49d4571ec95ce1d3d61eb4d7cdbbfef1071a16d26550ef`。安装包确认为未签名。
- 通过 46 项 Electron 测试、100 项 renderer 逻辑测试、Python 编译检查、完整构建与 `release:verify`；另核对 ASAR 中应用版本为 `0.1.1`、四个配套插件存在，诊断探针及构建 runtime 均未随包携带。
- 冻结后端隔离测试通过 health/revision、在途 HTTP 阻止更新、维护期新读写拒绝及取消恢复；隔离 NSIS 验证通过 9 组路径各两次归一化，以及升级/卸载中 runtime 字节、中文路径、空目录保留；更新界面测试使用 `--no-sandbox --disable-vulkan` 通过 production preload、下载进度、全局提示、任务阻止/重试与 1440/1180 布局。未执行真实用户安装或从旧版下载/重启升级，模拟测试不替代该边界。
- 未提交或推送工作区源码。标签指向发布时 GitHub `main` 提交 `5387cac21a7ad388c427f5937af45ec56a3f0c13`，发行说明明确源码归档不包含工作区尚未提交的改动，不能代表安装包完整构建源码。发布校验记录保存在 `apps/artifacts/release-0.1.1/published.json`。
- 原有 Vite 大 chunk/Lottie eval 与 PyInstaller 可选 `isa-l.dll`、ctypes `fmod.dll` 发现警告仍在；后端 smoke 通过不代表所有资源解码路径已回归验证。

仅由 NSIS 安装、具有 EXE 同级 `star-manager-installed.json` 标记的正式包启用更新；开发和 `package:dir` 输出禁用更新，避免未安装的目录包调用 NSIS 更新器。安装标记由 `build-resources/installer.nsh` 写入，构建目录不会携带该标记。`appId` 和安装身份在后续版本中必须保持不变。

渲染器就绪 10 秒后异步检查一次稳定版，不阻塞首屏。发现未忽略的新版时弹出居中玻璃弹窗，显示版本、更新内容及“更新”“不再提示此版本”；设置页提供“应用更新”分区。下载、重启均须点击；`autoDownload=false`、`autoInstallOnAppQuit=false`、`allowPrerelease=false`、`allowDowngrade=false`，普通退出不会安装已下载的版本。联网失败可在设置页重试。更新下载由 electron-updater 校验 SHA-512；`.blockmap` 供其尝试差量下载，不能保证每次都能差量。

## 启动更新弹窗与版本忽略（2026-11-07）

- 背景：原有启动自动检查仅提供右下角短提示，未传递 Release 更新内容，也不能在重启后记住不再提示的版本。
- 主进程沿用首屏就绪后 10 秒的一次异步检查，并标识为自动检查。`update-available` 保存 `releaseNotes`，兼容字符串和多版本说明数组；状态增加 `ignored`、`prompt`、`promptId`，每次检查结果使用独立提示编号，避免“稍后”误吞下一次主动检查。
- `AppUpdateNotice.vue` 在发现可提示版本时展示居中弹窗，支持关闭、Escape 和 Tab 焦点循环；正文在 inert template 内去除脚本等节点并转为纯文本后由 Vue 插值显示，保留段落/列表换行，不执行发行说明 HTML，不加载其图片。无说明时显示简短回退文字；长说明在弹窗正文内滚动。
- “更新”调用既有显式下载流程，随后沿用右下角进度/下载完成提示和“重启更新”，不自动绕过任务与后端退出门禁。“不再提示此版本”通过 `ignoreAppUpdate` / `app-update:ignore` 保存当前版本；成功后关闭弹窗，保存失败则保留弹窗并显示错误，允许重试。
- 忽略版本保存在 `%APPDATA%/star-manager/update-preferences.json` 的 `ignoredVersions` 数组，先写临时文件再替换。此文件独立于 renderer 的旧 settings 快照，普通设置保存不会覆盖忽略选择；重启后从磁盘恢复。已忽略版本仍可在设置页手动下载，显式检查也可重新展示该版本；后续未忽略的新版照常自动提醒。关闭弹窗只对当次提示生效。
- 验证：生产构建、49 项 Electron 测试、100 项 renderer 回归通过。隔离 `test:updates -- --no-sandbox --disable-vulkan` 使用生产 preload 和真实 Vue 构建，覆盖自动弹窗、HTML 说明的纯文本显示、落盘忽略、重建主进程控制器及 renderer 后同版本静默、主动检查、新版提醒、下载进度、任务阻止与重试安装；1440/1180 两种宽度截图与边界断言通过。截图位于 `apps/artifacts/app-update/dialog-1440.png` 和 `dialog-1180.png`。更新服务为模拟源，未执行真实安装/升级。功能完成后按用户要求已重新打包并覆盖发布 V0.1.0，见本文当前发行记录。

## 构建与发布

### 用户发布约定（2026-11-06）

用户说“打包应用并发布新版 release”或同义请求时，直接完成当前工作区的构建、必要验证、上传与正式发布，并在 `lunaburg/Star_Manager` 标记 Latest；不以本地安装包或 Release 草稿作为完成，也不再例行询问是否发布。版本由执行者推断：先核对已发布版本与本地版本；本地已有更高的未发布正式版本时沿用，否则默认在较高版本上递增 patch，明显新增功能或不兼容变更再判断 minor/major。同步 `package.json` 与 `package-lock.json` 中的应用版本，标签使用 `V<version>`，如普通修复由 `V0.1.0` 递增到 `V0.1.1`。用户当次明确指定的版本优先。

每次上传同次构建的安装包、`.blockmap`、`latest.yml`，检查哈希与 Latest 状态后提供发行页和安装包链接。正式附件不附加备份包；同版本覆盖仅在用户明确要求时执行。安装目录自动追加 `Star_Manager` 和 runtime 保留规则始终适用。发布产物不等于授权提交/推送全部源码，源码归档与工作区构建有差异时须在发行说明中说明；登录缺失或实际阻塞才请求用户协助。

### 构建步骤

在 `apps/` 中执行：

```powershell
# 每次正式发布前递增版本，首个支持自动更新的版本可用当前 0.1.0。
# 之后示例：npm version patch --no-git-tag-version
npm run package:win
npm run release:verify
```

构建仍需要项目既有 Python 环境、配套插件 DLL 和 `backend/runtime/remote/remote_zipmod_index.sqlite`。这份远端数据库不在 Git 中，不能直接假设全新的 GitHub Actions runner 已具备所有打包输入。当前提供本机构建发布流程，未添加不具备输入的云端工作流。

应发布同一次构建生成的三个文件（以当前版本为例）：

```text
release/Star_Manager-Setup-0.1.0-x64.exe
release/Star_Manager-Setup-0.1.0-x64.exe.blockmap
release/latest.yml
```

`release:verify` 校验版本、安装包大小、SHA-512、blockmap 存在性、ASAR 内更新模块、更新源和后端/索引资源。构建脚本显式使用 `--publish never`，不会自动上传。

源码发布已获授权时，先将对应源代码提交推送到 GitHub，再在对应提交建立版本标签（如 `V0.1.1`）；仅发布工作区安装包时不强制提交全部源码，核实标签目标并说明源码归档边界。创建 Release 草稿并上传上述三个文件只是中间步骤，检查完成后须发布为普通正式 Release 并标记 Latest。版本标签与 `package.json` 的版本一致。不要标记为 prerelease，也不要只上传 EXE，或手工编辑生成的校验值。保留旧版本及 blockmap，以便历史版本尝试差量下载。

如使用 GitHub CLI，可在 `apps/` 中按实际版本执行以下**发布准备命令**，随后在 GitHub 检查草稿并正式发布：

```powershell
gh release create V0.1.0 --repo lunaburg/Star_Manager --draft --title "Star_Manager 0.1.0" --generate-notes ./release/Star_Manager-Setup-0.1.0-x64.exe ./release/Star_Manager-Setup-0.1.0-x64.exe.blockmap ./release/latest.yml
```

此命令会写入 GitHub，不由构建或测试自动执行。GitHub CLI 的登录令牌、后续 CI 的 `GH_TOKEN` 只用于发布端。未配置代码签名证书时产物为未签名安装程序；若以后启用签名，保持发行者身份稳定，并在真实安装升级中验证签名策略。

## 数据目录与旧版导入

| 运行方式 | 数据目录 |
| --- | --- |
| NSIS 安装版 | `Star_Manager.exe` 同级的 `runtime/` |
| 解压目录版 | `Star_Manager.exe` 同级 `runtime/` |
| 开发 | `apps/backend/runtime/` |

设置和导入字体继续保存在 `%APPDATA%/star-manager/`。用户于 2026-11-06 要求安装版 runtime 改为 EXE 同级，并明确不处理数据迁移；旧 AppData 数据不自动复制、移动或删除，安装目录已有 runtime 直接使用，没有时创建新 runtime。当前安装/升级不覆盖目标 runtime，卸载配置不删除用户数据。随包远端索引位于 `resources/runtime-seed/remote/remote_zipmod_index.sqlite`，启动时只更新目标 runtime 的索引副本，不替换本地数据库、成就、回收站或待处理队列。安装位置须对当前用户可写；权限错误时退出并提示，不静默切回 AppData。

此次修改通过 46 项 Electron 测试（含 EXE 同级路径及不自动读取 AppData）、80 项 renderer 测试、完整 `package:win`、`release:verify` 和隔离 NSIS 目录/升级/卸载 runtime 保留检查。实际打包 ASAR 的 runtime 模块已验证返回 EXE 同级目录，主进程不再传入自动导入来源；冻结后端 health、在途 HTTP 更新阻止、维护门禁和取消恢复检查通过。用户要求继续覆盖 `V0.1.0`，已用本次构建的三个正式文件替换旧附件，不附带备份文件；同版本用户仍须手动下载安装。安装包为 121119670 字节，SHA-256 为 `c5321ed8d18a81d84c6f0a66baa7a58e23c3bbc37fa3f9b4e94a46267523f3cc`。

### 安装目录旁 runtime 保留（2026-11-06）

交互式安装目录统一使用所选父目录下的 `Star_Manager` 子目录：选择 `D:\` 得到 `D:\Star_Manager`，选择 `D:\软件` 得到 `D:\软件\Star_Manager`；最后一级已是 `Star_Manager`（忽略大小写）时不重复追加。目录页允许选择磁盘根目录，在离页时同步修正输入框与实际目录；不再用路径中任意位置的包含关系判断。生成的 `assistedInstaller.nsh` 加载 `build-resources/install-directory.nsh`，上游页面模板变化时构建失败。静默更新沿用原有安装路径，不强制迁移旧安装。隔离 NSIS 检查覆盖根目录、中文、末尾分隔符、同名目录、父目录包含应用名、UNC 和重复归一化。

同日修正版验证：9 组路径各执行两次归一化全部通过，升级/卸载仍保留 runtime；`test_installer_runtime.cjs --ui` 生成无产品注册表和文件安装操作的目录向导，实测输入 `D:\` 后安装按钮可用，离页记录的最终路径为 `D:\Star_Manager`。修正版安装包通过 `release:verify`。按用户要求仍使用 `V0.1.0`，同版本替换不会让已安装的 0.1.0 触发版本升级，须手动重新下载安装。

- 用户明确要求安装时不删除已有 `runtime`。根因是 electron-builder 默认升级会调用旧卸载器，而默认卸载器会递归移除整个 `$INSTDIR`；仅设置 `deleteAppDataOnUninstall=false` 不能保护 EXE 旁的数据。
- `build-resources/installer.nsh` 通过 `customRemoveFiles` 仅暂存/移除程序文件，逐项跳过安装目录根部的 `runtime`（大小写不敏感），成功后只尝试非递归移除安装根目录。runtime 原地保留，不移动、不清空、不覆盖；升级与普通卸载均使用这条规则。程序文件繁忙时保留原有暂存/恢复机制，失败退出。
- `afterPack` 根据当前 electron-builder 生成 `build/nsis-runtime-preserve/installUtil.nsh`，让升级使用本次构建的安全卸载器，包含从此前默认递归删除版本升级的情况；不回退执行旧的不安全卸载器。上游模板关键文本变化或编译时未加载保护 helper 都会阻止构建，避免悄悄退回全目录删除。生成文件在 `apps/build/`，不修改 node_modules。
- 安装标记记录 `preserveRuntime=true`。`afterPack` 对 `release/win-unpacked/runtime` 的清理只作用于构建输出，防止将本机数据打入安装包，不作用于用户已安装的目录。
- `node scripts/test_installer_runtime.cjs` 编译真实 NSIS 删除宏，在隔离目录中验证 `--updated` 升级清理与普通卸载；数据库、中文路径的缩略图/回收站记录逐字节一致，空目录保留，程序文件移除。该 harness 不写产品注册表、不创建快捷方式。完整安装包还须通过 `release:verify`。

启动不自动导入任何旧目录。2026-11-06 按用户截图要求，设置页移除“应用数据”路径和“导入旧版数据”按钮整行，不再提供导入入口。底层旧版导入 IPC 仍保留，其实现要求先退出旧版应用，检查任务和在途操作、退出后端，然后在目标目录旁创建完整 staging 副本，成功后替换目标并重启；原目录保留，现有目标数据保留为 `runtime.backup-<时间戳>`。不合并两个数据库/回收站。

JSON 中属于旧 runtime 的路径在副本内重定位；Python 在任何 worker 启动前重定位 SQLite 的物品/本体缩略图、卡片预览和数据库元数据路径，保留游戏资源路径和成就。`legacy-runtime.json` 记录来源及完成状态。备份不自动清理；确认导入成功后由用户自行处理。复制失败不会替换当前目标，可能留下 `.import-<时间戳>` 供排查；损坏的 SQLite 或后续启动失败时，可在退出应用后用保留的 backup 恢复，源文件始终保留。

## 退出与更新保护

### 原目录覆盖更新（2026-11-21）

V0.1.1 首次公开安装器的更新向导仍可重新选择安装范围。实机中，0.1.0 在 HKLM 注册为所有用户安装，0.1.1 在 HKCU 注册为当前用户安装，分别使用各自 EXE 同级的 runtime。旧目录及数据库仍存在。

修正版把运行中 EXE 的父目录传给 electron-updater。NSIS 用此路径匹配 HKLM 或 HKCU 的有效安装记录，并锁定对应的范围和目录。旧更新器没有传目录时，仅在可确认唯一现有安装时继续。应用内更新只覆盖选定记录对应的程序文件，复用该目录的 runtime。双安装或无有效记录时需要手动选定原安装。

验证覆盖两种安装范围、双安装路径匹配、旧更新器、缺失记录、带空格和中文的路径，以及升级时 runtime 逐字节保留。修正版构建位于 `release/update-path-fix/`，验证使用隔离目录。

- Electron 的普通 IPC handler 通过统一 maintenance gate，阻止在准备重启后继续提交操作；已在运行的单项写入和工作台操作会阻止重启。
- 主进程请求 `POST /app/prepare-update`。后端同时检查在途 HTTP 请求（含按需生成缩略图）、待删除 worker 与全部 task；queued/running/paused 等非终态任务都会阻止更新，须完成或取消后再点击重启。
- 准备成功后后端拒绝新 HTTP 请求和 worker 重试，再由既有 Windows 进程树清理退出后端；主进程确认监听端口关闭后才调用 `quitAndInstall`。不接管用户自行启动的外部后端。
- 准备失败、安装器同步报错或 updater 错误事件会恢复 admission，并尝试重启/解锁后端；下载仍可重试安装。`POST /app/cancel-update` 解除后端维护状态。安装器启动后的外部错误、系统关机等不构成受验证的自动回滚；数据库迁移也不承诺降级兼容。

## 验证与边界

本次通过 `npm run build`、`check:python`、41 项 Electron 测试、80 项 renderer 测试、3 项 Python 维护/路径迁移测试、完整 `package:win` 和 `release:verify`。0.1.0 x64 安装包约 115.5 MiB，SHA-512 与同次构建的 latest.yml 一致，确认为未签名产物。PyInstaller 的可选 `isa-l.dll` 警告与原有 Vite 大 chunk/Lottie eval 提示仍在；这些检查不代表所有现有压缩路径的功能回归。

`node scripts/smoke_update_backend.cjs` 使用隔离目录启动真实冻结后端，通过 health/revision、在途 HTTP 阻止准备、维护期间新读写返回 503、取消后恢复服务；测试进程树已清理。

`npm run test:updates -- --no-sandbox --disable-vulkan` 在隔离 profile 中使用正式 preload、实际 Vue 构建及更新控制器，模拟发布源，通过检查/下载进度/全局提示/后台任务阻止安装/重试安装和 1440/1180 两种宽度的布局断言；退出码 0，截图位于 `apps/artifacts/app-update/`。无这些测试启动参数时，本环境的 GPU 子进程报 `-1073741515` 并退出；测试参数未写入正式应用。此模拟不访问真实 Release，也不运行安装器。

仍须以两份不同版本的真实 NSIS 安装包、可访问的 GitHub Release 执行完整下载/重启升级测试，检查设置、成就、回收站、DLL 资源和后端退出。单元测试、构建和产物校验不能替代该实机升级。2026-11-06 已按用户要求发布并在同一个 [V0.1.0](https://github.com/lunaburg/Star_Manager/releases/tag/V0.1.0) 替换为目录修正版；安装包、blockmap、latest.yml 的 GitHub SHA-256 均与本地一致。正式文件名指向修正版；首轮 `archived-initial-*.bak` 附件随后已按用户要求删除，发行说明中的备份提示同步移除。未在用户系统安装或覆盖应用。旧版无更新代码，用户必须手动安装一次新安装版。

