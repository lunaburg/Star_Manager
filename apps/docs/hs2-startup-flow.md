# HS2 游戏启动流程分析

本文记录 HoneySelect 2 DX - TSYMQ 的一次真实启动日志，以及对启动器、Doorstop 注入层、BepInEx 和 Sideloader 的 REA 分析。它描述的是 `HoneySelect2.exe` 主游戏进程；Studio 和 VR 进程会因为 BepInEx 的进程过滤加载不同插件。

## 证据范围

- **运行事实**：`E:\game\HoneySelect 2 DX - TSYMQ\BepInEx\LogOutput.log`，文件最后修改时间为 2026-10-25 10:23:47。日志行号用于定位本次样本，不保证下一次启动保持不变。
- **启动器静态分析**：`HoneySelect2.exe` SHA-256 为 `eedfa13290ef209ff3be7b15a774f1d86d1add9df34555c93a90a1d3283d0243`。REA 总览证据为 `ev_e237bdfb5d5c8ee828fd2ef4e2cc37b388286f348cf5012860e03f03e097b1d4`，入口为 `ev_208da664c4649e668ce402f3a8c9b7193eb62f0a9fca714b7fad1414841b52c3`，调用 `UnityMain` 的伪代码为 `ev_2988355b4bef1632d93563350ceebab449ac03533374663fec9981efc6736e01`。
- **Doorstop 静态分析**：替换层 `winhttp.dll` 的 SHA-256 为 `d3b62f4c9c3e2196ef82603c52d6b98c043a0d6c125c081fd33d7ca3798b41b8`。DllMain/入口证据为 `ev_9b678bcc5b7670804d4526564dcb9f2fd9bce680d9caf383a0876ba8c231c341`，伪代码为 `ev_826324a8521188ac1b4cc102ca840f14198560403bbf28741eaff0533bea06f8`。
- **托管程序集静态分析**：BepInEx.Preloader、BepInEx 和 HS2_Sideloader 的成员/流程证据分别为 `ev_9b8cfffecc4bc32665c50a1382f8763bd80a7e72eb3e36a553089e588e50153e`、`ev_950f9be61ffc5853cc84d7c0414b81f118c6e21b04d0daaaa031770fc29019ec` 和 `ev_624a09c3ebcf5100b75ae1a094e8370b56ee34865266d0af034263028221a30a`。

REA 的 Windows 适配器不支持当前环境下的 `capture_process_scenario`，因此没有把进程级事件、Unity 场景加载和磁盘访问时间冒充为实时采样结果。下面的“启动链”是日志事实与静态结构相互对应后的结论。

## 实际启动链

```text
HoneySelect2.exe
  -> UnityPlayer.dll!UnityMain
  -> Doorstop 替换的 winhttp.dll
  -> Doorstop 读取 doorstop_config.ini 并加载 BepInEx.Preloader.dll
  -> BepInEx Preloader 加载 patcher 并修改 Unity/Assembly-CSharp
  -> Chainloader 发现、过滤、排序和加载 BepInEx 插件
  -> Sideloader 扫描 mods 下的 zip/zipmod，建立资源注册表和缓存
  -> 其它插件 Awake/Start 初始化
  -> Chainloader startup complete
  -> Unity 后续场景、UI、角色和资源按需加载
```

### 1. 原生启动器和 Unity

REA 显示原生入口先完成 CRT、命令行和启动环境初始化，随后调用 `UNITYPLAYER.DLL::UnityMain`。这一步只说明游戏进程如何进入 Unity，不能从启动器静态代码推断具体游戏场景已经加载完成。

### 2. Doorstop 注入

本机 `doorstop_config.ini` 为：

```ini
enabled = true
target_assembly=BepInEx\core\BepInEx.Preloader.dll
redirect_output_log = false
```

REA 在 `winhttp.dll` 中确认了 `doorstop_config.ini`、`Doorstop.dll`、`Doorstop.Entrypoint:Start`、Mono API 和 `DOORSTOP_*` 环境变量字符串。替换 DLL 会优先尝试 `winhttp_alt.dll`，失败后加载系统目录的 `winhttp.dll`，并把当前目录切换到游戏目录；配置允许时还会为 Unity 构造 `-logFile` 参数。这里的作用是把托管入口接入 Unity 进程，不负责扫描 zipmod。

### 3. BepInEx Preloader

本次日志第 6-19 行显示：Preloader 启动，发现并调用 6 个 patcher，随后完成对 `UnityEngine.CoreModule`、`Assembly-CSharp`、`Sirenix.Utilities` 和 `Sirenix.Serialization` 的补丁。REA 对 `Preloader.Run`、`PatchEntrypoint` 和 `LoadCriticalAssemblies` 的成员分析与这一顺序一致。

### 4. Chainloader 和插件过滤

第 20-22 行显示 Chainloader ready/start，并发现 177 个插件。之后按进程过滤；例如 Studio、VR、CharaStudio 专用插件在 HoneySelect2 主进程中被跳过。这些 `Skipping ... because of process filters` 是预期的选择性加载，不等于插件损坏。REA 的 `Chainloader.Start` 证据还确认了插件发现、版本过滤、进程过滤、依赖处理、加载和最终完成日志的顺序。

### 5. Sideloader 扫描和资源注册

第 84-145 行是本次启动最重的明确阶段：

| 项目 | 观测值 |
| --- | ---: |
| 扫描归档数 | 11,066 |
| 扫描耗时 | 990 ms |
| 成功加载 | 11,020 |
| 未加载/跳过 | 46 |
| 加载阶段耗时 | 2,032 ms |

这两个计时不是同一件事：

- **扫描 990 ms**：Sideloader 递归查看配置的 `mods` 目录，枚举 `.zip`/`.zipmod` 候选，读取文件名、路径和文件元数据，并建立后续处理列表。这个阶段主要受归档数量、目录层级和磁盘随机访问影响；被识别为 AI Girl 或其它目标不匹配的归档，也要先经过发现和初步判断。
- **加载 2,032 ms**：对候选归档创建 `ZipmodInfo`，打开 ZIP，读取 `manifest.xml` 和归档内的列表/注册文件，解析角色/服装/Studio 等 CSV 或 `ChaListData`，建立虚拟资源路径和提供者映射，生成 `UniversalAutoResolver` 的 `CategoryNo`、`Slot`、`LocalSlot`、`ModID` 等解析记录，处理同名/冲突和目标游戏过滤，并读写基于大小/修改时间判断的 `sideloader_zipmod_cache.bin`。因此日志中的“Successfully loaded 11020 mods”表示完成了这批归档的注册处理，不表示 11,020 个模组的所有模型和贴图已经进入内存。

Sideloader 的 `Awake`、`LoadModsFromDirectories`、`AddAllLists`、`WriteCache` 和 `LoadCache` 成员均已由 REA 定位；字符串和成员还显示存在 `sideloader_zipmod_cache.bin`，并按文件大小/修改时间判断缓存是否可复用。因此，启动时并不是把所有 Unity 资源完整解压到磁盘，而是枚举归档、读取 manifest/列表并登记可解析资源，具体贴图、模型和 bundle 通常在游戏功能访问时再加载。

需要特别区分两种“加载”：Sideloader 的启动加载通常只读取 ZIP 条目和注册信息；真正请求 `.unity3d`/AssetBundle 时，ZIP Stored 条目可以按偏移直接交给 Unity，压缩条目才读取并解压对应条目，再由 Unity 原生层处理 bundle 内部压缩。它不会因为启动扫描就把每个 zipmod 整包解压，也不会在这 2,032 ms 内创建全部物品模型、材质和贴图。

46 个未加载归档中，日志明确列出 45 个 AI Girl 目标归档或其它被识别为 AI Girl 的包，以及 `Imported\WRSP.zipmod`。`WRSP.zipmod` 在 Sideloader 的 `UniversalAutoResolver.GenerateResolutionInfo` 中抛出 `System.FormatException`，堆栈指向 `Int32.Parse`；这表明其某个自动解析字段不是合法整数，属于需要单独修复或移走的坏包。日志随后仍继续加载其它插件，说明该错误被 Sideloader 隔离，没有阻断整个进程。

### 6. 其它插件和游戏本体

Sideloader 完成后，日志继续加载 `MoreAccessories`、`Modding API`、`Skin Overlay Mod`、`Uncensor Selector` 等插件，并在第 333 行记录 `Chainloader startup complete`。这只表示 BepInEx 插件启动阶段完成；Unity 场景、UI、角色卡和缩略图仍可能在此之后按需初始化。

本次日志还显示 XUnity AutoTranslator 在 `Font.get_fontSize` 路径产生大量空引用警告，以及 Star Manager Thumbnail Cache 在后续按需缩略图读取中逐步出现 provider/texture/source 错误。它们发生在 Chainloader 完成之后，不能归因于原生启动器或 Preloader，也不能用它们的计数直接代表游戏启动失败。

整份日志有 34 条 `[Error]` 和 565 条 `[Warning]`。其中 Chainloader 完成前只有 1 条错误，就是 `WRSP.zipmod`；完成后才出现 Modding API 的两条 `InvalidCastException`（第 448、451 行）以及大量 `Null Checks` 的“Swallowing exception to prevent game crash”记录。这些属于运行期插件/UI 交互问题，应与启动链故障分开定位。

## 启动耗时和异常优先级

当前不能给出从双击 `HoneySelect2.exe` 到首个可交互画面的完整总耗时。游戏目录中的 `BepInEx\\LogOutput.log` 共 3,409 行且没有时间戳，也没有找到 Unity 原生 `output_log.txt` 或 `Player.log`；因此它只能提供阶段边界，不能提供进程启动和首屏时间。已量化的 Sideloader 阶段约为 3.022 秒（扫描 0.990 秒 + 归档加载 2.032 秒；两条日志计时可能包含少量边界差异），这是完整启动耗时的一部分，不应当当作总耗时。

优化应按可测量的成本排序：

1. **减少扫描输入**：优先移出不属于 HS2 的 AI Girl 归档，再清理失效、重复或不再使用的 zipmod。当前 11,066 个归档会同时增加枚举、manifest/CSV 读取和 Sideloader 注册成本；即使被进程或游戏类型跳过，也仍会被发现和判断。
2. **修复或隔离坏包**：先备份并移走 `Imported\\WRSP.zipmod`，确认启动日志不再出现 `FormatException`。它未必是主要耗时来源，但会触发异常路径并污染启动诊断。
3. **保留并验证 Sideloader 缓存**：不要在每次启动前删除 `sideloader_zipmod_cache.bin`；修改大量 zipmod 后再观察缓存是否按文件大小/修改时间失效。缓存只能减少重复解析，不能替代减少归档数量。
4. **减少启动即执行的插件**：在确认功能不需要后，停用会在 `Awake/Start` 扫描大量文件、构建 UI 或预热资源的插件。通过逐个禁用并记录 `Chainloader startup complete` 前后的外部计时，才能判断实际收益。
5. **拆分首屏与后台工作**：对缩略图、翻译字体、角色卡索引等非首屏任务使用延迟初始化，避免把可交互画面等待时间与资源预热绑定。当前日志中的 XUnity AutoTranslator 和 Star Manager Thumbnail Cache 活动主要发生在 Chainloader 完成之后。

建议用一次受控基准得到完整总耗时：在启动器记录 `Process.Start` 时间，在游戏侧记录第一条 BepInEx 日志、`Chainloader startup complete`、首个场景加载完成和首屏交互事件；连续冷启动/热启动各测 5 次，分别报告中位数。这样才能把“进程/Unity 初始化”“BepInEx/Sideloader”“首场景/首屏资源”三段拆开比较。

### 如何测量完整启动时间

建议同时记录以下时间点，而不是只看 `Chainloader startup complete`：

```text
T0  启动器调用 CreateProcess/Process.Start
T1  HoneySelect2.exe 进程创建并进入运行状态
T2  第一个 BepInEx/Preloader 标记
T3  Chainloader startup complete
T4  Unity 首个目标场景完成加载
T5  主菜单或目标页面出现，且窗口获得焦点并可响应输入
```

- **最快的外部测量**：用 PowerShell 或一个小型启动器在 `Process.Start` 前启动 `Stopwatch`，轮询进程和主窗口句柄，得到 `T0→T1`、`T0→T5` 的近似值。窗口句柄只能说明窗口已创建，不能单独证明游戏已经可操作。
- **可靠的游戏内测量**：增加一个极小的 BepInEx 诊断插件，在 `Awake`、`Start`、`SceneManager.sceneLoaded`、首个 `Update` 和已知主菜单对象可用时写入 `Stopwatch.GetTimestamp()`。启动器把 `T0` 通过环境变量或临时文件传入插件，便能覆盖 Unity 原生阶段到首屏的完整区间。
- **系统级测量**：使用 Windows Performance Recorder/Analyzer 或 PresentMon，把进程创建、Unity 首次窗口呈现和首个有效 Present 对齐。它适合确认“画面已经显示”的时间，但仍需要游戏内标记来确认 UI 是否可交互。

每种模式至少连续测 5 次，分别报告冷启动和热启动中位数，并保留每一段 `T0→T2`、`T2→T3`、`T3→T5`。当前 REA Windows 适配器的 `capture_process_scenario` 不可用，所以不能用 REA 替代这些测量；现有 `LogOutput.log` 也没有时间戳，无法单独恢复 `T0` 或 `T5`。

11,066 个归档是当前最明显的可优化输入。异常优先级建议如下：

1. **高**：处理 `Imported\WRSP.zipmod`。先隔离备份，再检查其 manifest/CSV 中被 UniversalAutoResolver 当作整数解析的字段；不要直接覆盖原文件。
2. **中**：将 AI Girl 专用归档移到游戏不扫描的备份目录，或按库边界分开。它们当前被正确跳过，但仍占用扫描枚举和日志输出成本。
3. **中/低**：单独排查 XUnity AutoTranslator 的字体空引用和缩略图 provider/texture/source 错误。它们不属于 BepInEx 主启动链，只有在对应 UI 或缩略图大量访问时才可能影响后续帧时间。
4. **低**：不要把进程过滤警告当作故障；只有当主游戏确实缺少应加载的插件时，才检查其 manifest 的 `Process` 设置。

## 结论边界

当前可以可靠回答“HS2 启动时主要做什么”：先由 Unity 原生入口建立进程，再由 Doorstop 注入 BepInEx；Preloader 修改程序集，Chainloader 过滤并启动插件，Sideloader 扫描和登记 zipmod，随后插件和 Unity 场景继续初始化。

当前不能仅凭这组证据回答：Unity 首个可交互画面何时出现、每个插件各自占用多少毫秒、某个角色或场景具体触发了哪些 bundle 读取。这些问题需要支持 Windows 进程捕获的 REA 适配器，或在游戏内增加受控的启动里程碑和性能采样。

## 插件日志冲突定位（2026-10-25 附件样本）

样本来源为用户粘贴的 `已粘贴的文本.txt`，共 539 行。该样本的 Sideloader 计时为：扫描 11,066 个归档 1,178 ms，成功处理 11,020/11,066 个归档 1,899 ms；第 347 行已经出现 `Chainloader startup complete`。以下按“是否影响功能”排序，不能把所有 Warning 都视为冲突。

### 高优先级：AssetBundle CAB 冲突

- `Imported\\HposUnlock.zipmod` 在第 412-433 行反复出现“another AssetBundle with the same files is already loaded”，共 11 次；XUnity 在每次失败后尝试用随机 CAB-string 从内存重载。
- 随后还有 5 次 `Memory` bundle 冲突，涉及 `[FFFQ] Pants`、`[linlin] Secret`、`[roy12] Vanilla Face Moles 2 Body Paint`、`[FFFQ] Pantyhose_1 (2)` 和 `[3dh9527] NewMakerPoses`，见第 477-489、526-528 行。
- 这是资源包内部 CAB 标识/内容重复导致的加载冲突，不是 BepInEx 插件 DLL 之间的直接 Harmony 冲突。随机 CAB 重试可能恢复加载，但会增加内存复制和加载时间，并可能让重复资源覆盖关系不稳定。应先隔离 `HposUnlock.zipmod`，再逐个恢复相关资源包确认重复来源。

### HposUnlock.zipmod 结构核对

对 `E:\\game\\HoneySelect 2 DX - TSYMQ\\mods\\Imported\\HposUnlock.zipmod` 做了只读归档和 UnityFS 检查。REA 归档证据为 `ev_170974847afc2bbd768641060b1c5bbe3ce1e1d73d28bf2b8c43733d1da71ec3`，完整库存视图为 `ev_ba632243c18353b9330e32a1e48fd1232830a5e4bf3812caf243d27c20cb9626`；归档 SHA-256 为 `4825904d8d1cb4a33d8e4111763df0924b3d4da604ab6b281a3702b0b9ce2a85`。

- 归档有 16 个 ZIP 文件条目（另含 4 个目录项），只有 `manifest.xml` 和 11 个 UnityFS bundle，没有 CSV；CRC 校验通过，所有条目均为 `ZIP_STORED`。
- `manifest.xml` 的描述是 `Unlock all H positions in HS2 DX`，作者为 `4chan`，版本 `v4`。资源路径全部落在 `abdata/list/h/animationinfo/`，文件名为 `01、08、10、13、30、34、36、40、41、50、54.unity3d`。
- 11 个 bundle 都是 UnityFS format 6、生成器 `2018.4.11f1`、flags `67`（内部压缩类型 3，即 LZ4/LZ4HC），UnityPy 能正常读取。模组 bundle 合计约 1,437,992 字节；游戏原版对应文件约 180,429 字节，差异主要集中在 `01.unity3d`。
- 每个模组 bundle 都有原版同路径文件，且 CAB 标识与原版对应文件相同（例如 `01` 为 `CAB-6d0350b14ec97a6a784867c72d71f627`、`08` 为 `CAB-37ca03285bd4f295ac225c2153aa0cf8`、`10` 为 `CAB-82f8bdef3a60818a8a2a1c0a97804350`）。对象名称和 H 动画相关对象仍在，但大量 `MonoBehaviour` 序列化数据已改变，符合“替换原版 H 动画注册/数据表以解锁位置”的特征。

因此，日志里的 11 次 HposUnlock CAB 报错可以由文件证据直接解释：Sideloader 用同一虚拟路径提供修改后的 bundle，而 Unity 已经加载了带相同 CAB 标识的原版 bundle，于是把后者视为同一组文件的重复加载。该模组不是普通新增物品包，也没有发现 ZIP、UnityFS 或资源解析损坏；冲突来自替换包沿用了原版路径和 CAB 身份。

排查时先备份并临时移出原始 `HposUnlock.zipmod`，确认 11 次报错消失后再判断 H-position 功能是否仍需要。若必须保留，应在副本上对 11 个 UnityFS 做唯一 CAB 标识重写，并重新校验 UnityFS 头、目录块和对象加载；不能只改 ZIP 文件名或 manifest，也不应直接覆盖原始模组。CAB 重写后的运行效果仍需在实际游戏中验证，因为它可能改变资源覆盖顺序。

### 高优先级：插件运行时异常

- `Modding API` 捕获到 `AdvIKPlugin.AdvIKCharaController.OnReload` 的 `InvalidCastException`（第 498-500 行），对应 **AdvIKPlugin / AdvIK**；通常表示角色重载时 KKAPI/游戏状态对象类型与插件预期不一致。
- `Modding API` 捕获到 `KK_Plugins.EyeControlCharaController.LoadExtendedSaveData` 的 `InvalidCastException`（第 504-507 行），对应 **Eye Control**；同样发生在角色重载/ExtendedSave 数据读取路径。
- 这两条不是启动器加载失败，但可能导致角色重载后 IK 或眼睛控制状态丢失。应分别禁用 AdvIK、Eye Control 做 A/B 测试，并确认 KKAPI、Extended Save 与插件版本匹配。

### 中优先级：XUnity AutoTranslator 兼容性问题

- 第 190-191 行：`GUI.DoButtonGrid` 的 `GUI_DoButtonGrid_Hook_2019` 无法挂钩。日志明确提示是 Unity/文本框架版本差异；当前游戏是 Unity 2018.4.11，因此这是 **XUnity AutoTranslator 5.3.1** 的兼容性降级，不代表整个翻译插件未加载。
- 第 224-265、370-475 行：UI discovery 反复触发 `UnityEngine.Font.get_fontSize` 的 `NullReferenceException`，共 18 次 UI discovery 警告/36 次字体堆栈行。影响通常是部分 UI 字体未替换、日志刷屏和额外开销。
- 第 192-193 行还有两张翻译图片未加载。应检查 `BepInEx\\Translation\\zh-CN\\Texture\\Texture.zip` 内的路径/哈希是否与当前 UI 版本对应；不要把图片缺失误判成资源包 CAB 冲突。

### 中优先级：功能插件自身停用或补丁不匹配

- **Wet Accessories Fix** 在第 272-273 行主动禁用自身，原因是某些配饰 zipmod 会导致游戏崩溃。这是插件的保护逻辑，不是它已经崩溃；但相关配饰仍需隔离以找出触发包。
- **Cloth colliders support** 在第 348 行无法解析 `sjjpl.yztop.127` 的 `cloth` collider 类型。对应数据不会被加载，相关服装碰撞可能缺失。
- 第 351-352 行的 `Playboop.BreastCollider.OnDestoryWearing` 找不到 `AIChara.ChaControl.SafeDestroy()`，但在基类 `ChaInfo` 找到，说明 **Cloth colliders support/Playboop BreastCollider** 与当前 HS2 `Assembly-CSharp` 方法归属不一致，属于版本兼容风险。
- 第 476 行找不到 `HeelConfig`，与 **HS2Heelz** 相关的补丁查找最可疑，但该行没有插件前缀，不能仅凭日志做绝对归属。需要在对应 DLL 中搜索 `HeelConfig` 或做单插件禁用验证。

### 中低优先级：资源或场景引用缺失

- **Material Editor** 第 361 行找不到 `Hanmen/Condom Shader`，对应材质预览或相关服装可能显示异常；需要补齐 shader 所属资源包或移除引用。
- Unity 第 362-369、483-487 行报告缺失脚本：`EyeAdv_AutoDilation`、`MoreMakeup.MoreMakeupToAcc`、`TopBAnim.CopyHairColor`。这是场景/模组引用了未安装、被禁用或版本不匹配的脚本，不等同于某个 BepInEx DLL 加载失败。
- **BonesFramework** 第 508-515 行出现 `AssignedAnotherWeights_AssignedWeights_Postfix` 的空引用；**Chara Measurements** 第 517-522 行在 `Measurements.Band.Calculator.GetValue` 空引用。前者可能与异常角色骨骼/权重对象有关，后者可能导致尺寸显示失败，均需用对应角色或场景复现。
- 第 526 行材质缺少 `_Exposure` 属性，属于 shader/material 不匹配，和前面的 `Hanmen/Condom Shader` 缺失可能属于同一类资源版本问题，但日志不足以证明二者是同一个材质。

### 不应当当作故障的记录

- 第 23-76 行的 Studio、VR、CharaStudio 插件被主游戏进程过滤，是预期行为。
- 第 87-131 行的 45 个 AI Girl 归档被 Sideloader 正确跳过；真正的 Sideloader 错误是第 132 行 `WRSP.zipmod` 的 `FormatException`。
- AI Girl 判定不是按文件名中的 `AI`、作者名或目录名猜测。当前 `HS2_Sideloader.dll`（SHA-256 `c8ce772403a4250820402fbbf593bb4af65eebdf514fe56b6c5eef59073cb102`）的 `Sideloader.Manifest` 有 `Games` 集合；`Sideloader.Sideloader.LoadModsFromDirectories` 读取 `manifest.xml` 后，在 `Games.Count > 0` 时把每个游戏名调用 `String.ToLower()`，再与静态 `GameNameList` 做 `Any/Contains` 匹配。该 DLL 的内置目标名字符串是 `hs2`、`honeyselect2`、`honey select 2`。命中表示归档属于当前支持游戏，未命中就记录 `Skipping archive \"...\" because it's meant for <game>` 并跳过加载。对本次日志列出的 45 个归档逐一读取 manifest，45/45 的 `<game>` 值都是 `AI Girl`，与日志完全一致；`HposUnlock` 的 `<game>Honey Select 2</game>` 则会命中 `honey select 2` 并继续加载。
- `BonesFramework` 成功补丁 UncensorSelector（第 217-222 行），`HS2_BetterPenetration` 也报告补丁成功（第 152-153 行）；仅凭两个插件都修改同一功能，不能认定它们冲突。

推荐排查顺序是：先隔离 `HposUnlock.zipmod` 和其它 CAB 冲突包，再分别禁用 AdvIK/Eye Control，最后处理 XUnity 字体发现、缺失脚本和 shader。每次只改一个变量并重新记录日志，才能把“插件问题”和“特定模组资源问题”分开。
