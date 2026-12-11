# Unity 6 原生预览器（2026-11-17）

## Star Manager 内使用（2026-11-18）

支持预览的本体物品（含原版地图）在名称卡片下方自动加载 3D 预览，资源信息显示在预览下方。

物品浏览中选中支持 3D 预览的物品后，右侧详情在名称卡片下方自动加载预览，包括服装、头发、饰品、女性姿势、工作室道具和地图。只加载当前物品，不批量加载列表里的模型；失败后可点击 **重新尝试**。拖动旋转、右键/中键拖动平移、滚轮缩放。预览区获得焦点时按 **F** 恢复取景，右上角可放大。预览默认使用浅灰背景 `#DEDFE4`。放大按钮下方的月亮切换为黑色背景，太阳切回浅灰。底栏仅在有地图视角切换或材质提示时显示。应用内固定使用原材质路径，不提供近似材质切换。支持重建缩略图的模组物品加载完成后，预览按钮列末尾显示相机。点击后直接以当前相机的 512×512 PNG 重建缩略图。无需手填 Bundle 或 MainData。

2026-11-20 从头发列表缩略图取样确定浅灰色。Unity 相机直接绘制该背景，屏幕 JPEG 和当前相机截图 PNG 实测均为 RGB `(222, 223, 228)`。用 `SF_Nikki_hair_033`（12997）通过 Electron 首帧、黑色切回浅灰和页面返回复用的像素检查，记录在 `apps/artifacts/unity-preview-ui-1795143691551/`。

集成采用后台 Unity Windows x64 / D3D11 Player，通过随机命名管道接收有限相机命令，返回离屏渲染图像，Vue 显示画面。静态预览仅在加载、操作或尺寸变化时绘制，JPEG 用于交互显示，PNG 用于截图，画面上限 1280×1280。女性服装和四类头发可使用固定 Furuta Yuka 模特。工作台 FBX、显式 modelUrl/previewLoader 保留 Three.js 路径。

原生 Unity 预览与截图使用发型预览的超采样抗锯齿。输出面积在 512×512 像素以内时，按宽高各 4 倍渲染并逐级缩回，平均 16 个采样点。更大的输出按宽高各 2 倍渲染，受显卡最大纹理尺寸约束。用 `SF_Nikki_hair_024` 后发（12958）同视角比较，刘海和发梢的颗粒减少，最初的抗锯齿对比见 `apps/artifacts/unity-embedded-1795166717953/`。

所有原生 Unity 类别共用发型预览的中性环境反射、随相机转动的主光、补光和侧逆光。显示模特时，主光组采用 70% 强度，并启用同一套脸部和身体补光。服装试穿另启用一盏只照衣物的中性补光。单件和场景采用发型单件查看时的主光组强度。侧逆光避开模特专用灯光层。应用沿用原材质 Shader，反射响应随材质而异。GPU 回归覆盖头发、服装、饰品、女姿势、Studio 道具和地图。统一前后 Nikki 024 和三件服装模特的截图逐字节一致，记录见 `apps/artifacts/unity-embedded-1795174555568/`。

`POST /mods/items/<id>/unity-preview` 从只读索引选出 MainAB / MainData 并提取主资源。可用的外部 `TexAB` 资源包随请求提交，字段格式错误、文件缺失或提取失败时显示「材质提示」，继续用主模型及其已有材质渲染。服装使用 prefab 的绘制 Shader，将默认染色和花纹合成到预览材质实例的主贴图。头发仍读取匹配 ID 的 CSV TexD/TexC 并准备 `hair_shader_mat`，缺材质上下文时保留 prefab，有明确的回退告警。地图 SceneBundle 走专用加载与室内视角。

2026-11-19，`[TuBge]Kafka Brooch`（物品 11132）的 `TexAB` 填入 `texture5_D-DXT5`，预览曾在提取该路径时中止。主包 `KFXZ.unity3d` 包含模型 `tou` 和材质直接引用的贴图。修复后用 `node scripts/smoke_unity_preview.cjs --samples --items 11132,1672,38819,29326` 验证了原包胸针、服装、头发与工作室物品的 Unity 渲染。资源准备回归覆盖贴图名误填、贴图包缺失和非法路径，并保留对主资源的校验。

Electron `unity-preview.cjs` 负责启动、管道协议、参数上限、renderer 会话归属及取消。renderer 只能传物品 ID、会话 ID 和有限的取景、背景及截图操作，不能切换材质模式或指定可执行文件和任意资源路径。Unity 使用 `-batchmode` 保留 D3D11，不能加 `-nographics`。协议为一行 UTF-8 JSON 请求、4 字节小端长度及 UTF-8 JSON 响应，一次仅一个在途请求。每个 renderer 最多复用一个 Player，切换物品或停用页面时释放资源，空闲 30 秒后退出。renderer 销毁/崩溃、普通退出和更新前停止 Player。管道断开和父 PID 消失也会令 Player 退出。

临时资源为 `<runtime>/model_previews/unity/<随机会话>/`，包含请求、资源副本和诊断报告。复用 Player 的 `Player.log` 在同级独立目录，随进程退出清理。正常关闭会话删除副本，应用退出仍清理整个 `model_previews`。开发使用 `apps/build/unity6-preview-builtin/`，打包使用 `resources/unity-preview/`，需要完整 Player/Data/Mono 文件夹；用户运行时无需 Unity Editor 或 Editor 许可证。打包另附仍在使用的 HS2Next 材质复制助手和兼容组件的许可证及来源记录。

截图中的独立文件选择曾在 `NativeFileDialog.Show` 出现 `StackOverflowException`，已将 OPENFILENAME 内的 StringBuilder 字段改为显式 Unicode 非托管缓冲区，避免 Mono 的结构体字段封送问题。应用内路径由后端准备，不使用这个文件选择器。

验证：6 项 Python 资源准备测试及 4 项 Node 协议/参数/关闭测试通过，现有 Electron 与 112 项 renderer 回归通过；Unity 6 构建成功。真实服装、头发、Studio 各一项通过后台 GPU 渲染、轨道相机、平移、缩放、复位、背景、尺寸变更、512 PNG 及关闭后资源清理，记录在 `apps/artifacts/unity-embedded-1794983688159/`。分别使用 `HS2Next/AIT Clothes True`、`HS2Next/Shader Forge/hair_07`、`HS2Next/Standard`，三角形 3164 / 3352 / 4576。Electron 页面回归脚本为 `scripts/smoke_unity_preview_ui.cjs`，GPU 资源回归为 `node scripts/smoke_unity_preview.cjs --samples`。

隔离 Electron 实测通过自动加载、背景、滚轮、放大、512 PNG、KeepAlive 停用/返回、物品切换和加载中取消九项，完成绘制截图为 `apps/artifacts/unity-preview-ui-1794984876986/embedded.png`。该页面挂载真实 ModelPreview/Vue 组件和正式 preload/会话管理器，不访问用户数据库。

已生成可运行目录包 `apps/release/unity6-preview/win-unpacked/Star_Manager.exe`；原 `release/win-unpacked/resources/app.asar` 被运行中的进程占用，改用独立输出目录。`--packaged` 回归使用独立数据库启动包内冻结后端与包内 Player，三类真实资源全部通过，记录为 `apps/artifacts/unity-embedded-1794985034300/summary.json`。ASAR 内会话模块与源文件字节一致，并包含 HS2Next 许可证。目录包使用独立 EXE 同级 runtime，未复制或迁移原用户数据；首次使用需选择游戏目录并建库。验证没有执行安装、发布或完整游戏画面对照。

以下“独立工程”“未接入 Electron”相关段落保留为本次集成之前的历史实现记录，以本节为当前使用边界。

## 常驻 Built-in（2026-11-19）

开发版和新构建的打包版均只使用 Unity 6000.6.9f1 Built-in / D3D11 / Mono。URP 试用开关、包依赖、管线资产、映射表和复制的 Shader 已移除。历史验证保留作对照；不替换既有安装包或发行目录。开发版重启后使用新 Player。

Built-in 保留原 Shader，通过 `Camera.Render()` 离屏绘制；构建显式包含 Standard，供独立 Player 材质诊断。这不影响应用内按原材质绘制本身使用 Standard 的物品。贴图预检、缓存、头发初始化、预热和会话清理均保留，不更改原 zipmod 或游戏文件。

纯 Built-in Player 以 `node scripts/smoke_unity_preview.cjs --samples --item 14424 --expect-kermo` 复验 `Sakuraba_23-12-s01` 的 24 个材质、6 种 Kermo Shader 和 Standard 对照（`apps/artifacts/unity-embedded-1795052883594/`）。真实服装、头发、Studio、地图室内视角及 Player 复用通过（`apps/artifacts/unity-embedded-1795052883633/`）。43947 首次修复两张纹理，第二次命中缓存而不重复预检（`apps/artifacts/unity-embedded-1795052883687/`）。样例不代表所有原 Shader 都兼容或与 HS2 游戏画面完全一致。

测试目录包为 `apps/release/unity6-builtin-preview/win-unpacked/Star_Manager.exe`，使用冻结后端和包内 Player 验证了物品 14424（`apps/artifacts/unity-embedded-1795053096613/summary.json`）。Electron 嵌入预览的交互验证截图位于 `apps/artifacts/unity-preview-ui-1795052916293/embedded.png`。

## 首帧加载优化（2026-11-18）

Electron 并行启动 Unity Player 和请求 Python 后端准备资源，等两者完成后通过命名管道提交本次会话的请求文件。新版 Player 通过 `build-info.json` 的 `embeddedDeferredLoad` 声明支持这一流程，旧版 Player 继续在资源准备完成后启动。短间隔连接重试只在启动前 2 秒生效。

Unity 按唯一的资源路径读取 `MainData` 对应的 prefab。路径无法唯一定位或资源名称不符时走既有枚举逻辑，场景包继续走专用场景加载。后端按 1 MiB 块复制 Unity3D 资源，维持单资源 512 MiB 上限和只读源文件。首帧命令最多在 Player 内等待 3 秒，加载完成后直接用当前背景绘制，长加载由 renderer 继续等待。PNG 截图及相机交互沿用现有协议。

常驻 Python HTTP 后端在测试开始前已启动，旧版和新版用同一后端及隔离数据库。每个样本新开 Player 三次，以发起预览到收到第一张 640×480 白背景 JPEG 的中位耗时比较：

| 项目 | 优化前 | 优化后 | 耗时减少 |
| --- | ---: | ---: | ---: |
| 服装 `moon_top` | 1159 ms | 971 ms | 16.2% |
| 头发 `moon_hair` | 1029 ms | 957 ms | 7.0% |
| Studio `PS4 PRO` | 1008 ms | 910 ms | 9.7% |
| 地图 `Cozy Room 1` | 2141 ms | 1958 ms | 8.5% |

四个样本首轮的前后 JPEG 字节一致。验证覆盖相机控制、512×512 PNG、地图室内视角、后台准备期间取消和会话目录清理。新版样本首轮结果位于 `apps/artifacts/unity-embedded-1794988960484/` 和 `apps/artifacts/unity-embedded-1794988965593/`。在 `apps/` 中运行 `node scripts/smoke_unity_preview.cjs --source-backend`，地图追加 `--maps`。对照旧版 Player 时用 `STAR_MANAGER_PREVIEW_PLAYER_DIR` 指定目录并追加 `--legacy-first-frame`。

### Player 预热与复用

选中支持预览的模组物品后，指针移入「工具」标签或标签获得焦点时预热 Player；模型资源仍在实际打开预览时提取。支持 `embeddedReusable` 的 Player 通过 `clear` 卸载上一个模型和资源包，地图等待附加场景完全卸载再接收下一件物品。关闭期间仍在准备的资源会在准备结束后删除。已提交给 Player 且未完成的加载或渲染会终止 Player，再按需重建。旧 Player 保留单次会话流程。

在独立目录包中用真实 `moon_top` 和同一冻结后端测量。从发起预览到收到第一张 640×480 JPEG，三次冷启动分别为 975 / 943 / 946 ms，中位数 946 ms。Player 完成预热后第一次打开为 360 ms，依次切换头发、Studio 物品和地图后再打开同一件服装为 141 ms。冷、热加载的服装 JPEG 字节一致。该次暖机序列的头发、Studio 和 `Cozy Room 1` 地图分别为 119 / 73 / 1278 ms。冷启动包含进程启动，预热样本的 Player 在计时开始前已启动。地图仍需加载 986910 三角形的场景。

隔离 Electron 界面验证了手动预热、自动加载、KeepAlive 停用/恢复、快速跨物品切换、加载失败恢复、取消后的临时文件清理和 renderer 销毁。独立目录包为 `apps/release/unity6-reuse-preview/win-unpacked/`。包内复用报告在 `apps/artifacts/unity-embedded-1794990532605/summary.json`。在 `apps/` 下将 `STAR_MANAGER_PREVIEW_PACKAGE` 指向该目录，运行 `node scripts/smoke_unity_preview.cjs --packaged --reuse` 可复测。

## NightclubSlipDress 空白修复（2026-11-18）

`[3dh9527] NightclubSlipDress`（索引物品 `43947`）的 prefab 有 10208 个三角面。两张 4096×4096 DXT1 贴图 `slipdress_t`、`slipdress_mc` 只包含一层数据，却声明了零层。Unity 6 D3D11 拒绝创建纹理资源视图，服装预览全白。修正主贴图即可恢复绘制，两张都修正后 D3D11 报错消失。旧 Player 也可复现，非进程复用引入。

首版只检查服装 CSV 前两组主贴图和染色遮罩，现已扩展到服装资源包内的纹理，见下节。仍沿用 HS2Next 的加载前预检和缓存思路，不引入完整 HS2Next 资源加载器。Player 不等首帧失败后重试。

在 `apps/` 中运行 `node scripts/smoke_unity_preview.cjs --source-backend --item 43947 --expect-texture-repair`。真实物品打开两次，第一次预检一个包并修正两张贴图，第二次命中同一缓存且不重新预检；每次只发起一次准备请求，首帧均无对应 D3D11 报错，旋转和缩放改变实际像素。

本次源码后端与现有 D3D11 Player 对照报告位于 `apps/artifacts/unity-embedded-1794996087531/`。普通服装、头发、Studio、地图及返回服装的 Player 复用序列也通过，报告位于 `apps/artifacts/unity-embedded-1794996200560/`；同一普通服装重复打开命中无需修复的判定，后端不再解析该包。未重打包安装版。

历史目录包 `apps/release/unity6-texture-fix/win-unpacked/` 验证的是首帧报错后修复重载的旧实现，截图与报告位于 `apps/artifacts/unity-embedded-1794992586126/`；它不包含当前预检缓存改动。

## Longskirt04 预览断连修复（2026-11-19）

`[JSS]Longskirt04`（6918）在复用 Player 时触发 NVIDIA D3D11 原生崩溃（`0xC0000005`）。两张材质直接引用的法线贴图 `cq04x`、`dz01x` 和第三组主贴图 `yuan01` 不在原预检范围内；它们的数据各有一层，但声明 `m_MipCount=0`。修正这三张贴图的隔离对照消除了崩溃，未替换 `AIT/Clothes True` 原 Shader。

借鉴 HS2Next 的逐包加载前检查，后端现在扫描服装 MainAB、TexAB 中隶属于当前包的 `Texture2D`，不再依赖 CSV 名单。预检仍只修改 64 MiB 以内 UnityFS 副本中，字节布局证实只有一层、且只需改一个序列化字节的 DXT1/DXT5 2D 纹理。正常判定与修复副本按原包 SHA-256 和新版预检算法缓存，同包不同物品可复用。解析异常时保留原样副本并返回提醒；头发、Studio 物品和地图不进入此路径。原 zipmod、游戏文件和数据库不改写，清理边界见[运行时登记](runtime-cache-registry.md#26-物品模型预览缓存)。

在 `apps/` 中运行 `node scripts/smoke_unity_preview.cjs --samples --reuse --items 38821,6918,38819,6918,6918,29326,6918,2,38821`。同一个 Built-in Player 四次打开长裙均出图，首次修正包内 22 张贴图，后三次命中缓存；报告无 D3D11 纹理错误。普通服装、头发、Studio、地图及返回服装均通过，报告位于 `apps/artifacts/unity-embedded-1795056363838/`。隔离 HTTP 后端也返回了 22 张修复及再次命中缓存的结果（`apps/artifacts/unity-embedded-1795056967495/`）。

## Sakuraba ycyz 非对齐 BC7 预览修复（2026-11-21）

`Sakuraba_ycyz@QQ1534942647` 上衣（15066）的 `sakuraba_ycyz.unity3d` 约 85.7 MiB，超过旧预检的 64 MiB 上限。Unity 6 尝试把 `Female_Skirts_0267_Equip46_01_Wrap_BC1` 的 512×502 BC7 贴图回退到 RGBA32 时原生崩溃。原包和仅 LZ4 重打包的隔离副本均复现。转换该贴图后，嵌入 Player 正常显示原 Kermo 材质。 [原包日志](../tmp/sakuraba-ycyz-preview/original.log) · [隔离对照](../tmp/sakuraba-ycyz-preview/embedded-results.json)

服装预检现在检查宽高未按 4 对齐的 Windows BC7 2D 贴图。验证包内数据长度和资源流边界后，逐层解码为 RGBA32，保留尺寸、已有 mip 层及颜色空间。转换仅写入预览副本。扫描上限为 128 MiB，UnityFS 声明的展开数据上限为 512 MiB，单包 BC7 转换输出累计上限为 64 MiB。无法转换的主包在提交 Unity 加载前返回贴图名称和尺寸。外部贴图包遇到同类错误时跳过该依赖并提示，继续加载主模型。更新后的预检缓存按源内容和算法版本生成。

用开发 Player 验证了裙子首次转换一张贴图、再次命中缓存和驻留主包、原 Kermo 材质、旋转与截图。Asslie 上衣和 NightclubSlipDress 同序列通过，45 项后端测试覆盖内联与流式 mip、无效主包和可跳过的外部依赖。Electron 自动加载、页面切换和取消回归通过。 [GPU 报告](../artifacts/unity-embedded-1795243200554/15066-initial.report.json) · [Electron 截图](../artifacts/unity-preview-ui-1795243436104/capture.png)

## 冷缓存复用单块 LZMA 的预检解压结果（2026-11-19）

服装预检首次打开旧版 UnityFS 时，Python 已经解开资源，Unity 直接加载原样副本会再解一次。对可验证的未加密 UnityFS format 6 单块 LZMA 布局，且本次预检没有修复贴图时，直接将已解压的原始字节写成未压缩 UnityFS 会话副本。保留原目录、序列化对象与资源流，原 zipmod 不改写。只处理约 16–128 MiB 的展开范围，输出不超过 128 MiB，空间不足或写入失败时继续加载原样副本。贴图修复仍优先，命中贴图预检缓存时行为不变，临时展开副本不写入持久缓存。

真实物品 `[Alice]kqnjpx_top`（737）在同一预热 Built-in / D3D11 Player 上做隔离对照，强制预检冷缓存，允许与禁用临时展开各测 5 次。640×480 首帧 JPEG 中位数从 **1,281 ms**（1,237–1,349 ms）降至 **782 ms**（770–802 ms）；首帧 JPEG 字节一致，展开副本约 96.7 MiB。计时不含 Player 冷启动及 Electron 上屏。记录见 `apps/artifacts/unity-embedded-1795061796499/cold-preflight-comparison.json`。`NightclubSlipDress`（43947）首次仍修复两张贴图，再次打开命中原修复缓存（`apps/artifacts/unity-embedded-1795061863222/`）。

### 多块 LZMA 展开与跨会话复用（2026-11-19）

`[TuBge]Kafka coat`（38624）的 UnityFS format 6 包含 856 个 LZMA 块，原包内资源约 33.4 MiB，展开后约 107 MiB。服装预检现在可以重用符合布局校验的多个 LZMA 块，只改副本的块存储信息，保留目录和资源字节。适用范围仍为 16–128 MiB 的解压数据，完整副本最大 128 MiB。贴图修复产生的 LZ4 副本优先。与预检结果同键缓存展开副本，后续预览命中缓存时复制到会话目录再交给 Unity。磁盘空间不足时可用原压缩副本。

使用独立的常驻 Python HTTP 后端和实际 Built-in / D3D11 Player，测量从请求开始到收到 640×480 首张 JPEG。预热 Player、首次预检的单次结果由 2,709 ms 降到 2,021 ms。预热 Player、命中缓存的五次中位数由 1,208 ms 降到 331 ms。重新启动 Player、命中缓存的五次中位数由 1,695 ms 降到 784 ms。新版 11 张首帧与旧版首帧的 SHA-256 一致。前后原始计时分别位于 `apps/artifacts/kafka-coat-first-frame/star-xYPsDs/timing.json` 和 `apps/artifacts/kafka-coat-first-frame/star-1rzYO1/timing.json`。

### 首次贴图预检的 LZMA 块并行

Python 使用现有 liblzma 对符合校验的 UnityFS format 6 独立 LZMA 块并行解码。至少 8 块才启用并行，通常最多 4 个线程，同时达到 512 块及 64 MiB 时可使用最多 8 个线程。线程数还受可用逻辑处理器一半的限制。每批最多提交线程数的 4 倍任务，按原块顺序写入同一缓冲区。同一后端进程同时只启动一个预览解码线程池。单块、混合编码、加密或对齐格式，以及并行解码失败的包，继续使用 UnityPy 的原有路径。缓存键和缓存格式沿用展开副本方案。

同一台 Ryzen 9 8940HX、预热 D3D11 Player、首次预检条件下，实装 A/B 的 640×480 首帧中位数由串行到并行分别为 Kafka coat **2,020 → 949 ms**（5 次，8 线程），NightclubSlipDress **2,227 → 1,764 ms**（3 次，4 线程）。单块服装 `[Alice]kqnjpx_top` 走串行。每件物品的首帧 SHA-256 均一致，NightclubSlipDress 仍修复两张贴图。Kafka coat 命中展开缓存后首帧中位数为 353 ms。原始数据位于 `apps/artifacts/lzma-decoder-comparison-20261119/production-first-frame.json`。

### 减少预检复制与修复后压缩（2026-11-21）

服装预检解析 UnityFS format 6 时，UnityPy 直接读取已解压缓冲区中经过边界检查的文件切片。大型独立 LZMA 块的解码线程上限升到 16，仍限制在可用逻辑处理器的一半，单次只允许一个请求启动线程池。`fo_balu_top2` 的 734 个块在隔离测试中，从 8 线程的 182 ms 降至 16 线程的 137 ms。已符合展开条件且需要修复贴图的包，可以用 UnityPy 序列化为最大 128 MiB 的未压缩副本。超出范围、空间不足或写入失败时沿用 LZ4 修复副本。已有的预检缓存继续可读。

每次使用空预检缓存，在同一个预热的 D3D11 Player 上交替运行修改前后的代码，计时至收到 300×300 JPEG。下表为中位数，四个物品各自的首帧 SHA-256 全部一致。

| 物品 | 每版次数 | 预检耗时 | 首帧耗时 |
| --- | ---: | ---: | ---: |
| `[asslie] fo_balu_top2`（15621） | 5 | 426 → 397 ms | 807 → 760 ms |
| `NightclubSlipDress`（43947） | 4 | 1,586 → 395 ms | 1,897 → 698 ms |
| `[JSS]Longskirt04`（6918） | 2 | 3,410 → 3,399 ms | 3,697 → 3,697 ms |
| `[Alice]kqnjpx_top`（737） | 3 | 695 → 682 ms | 963 → 941 ms |

43947 的修复副本约 55 MiB，原 LZ4 修复副本约 19 MiB。实际修复仍为两张贴图，重开命中缓存。6918 的展开数据约 139 MiB，走 LZ4 回退并修复 22 张。40 项后端预检回归通过。原始计时见 `apps/tmp/clothing-preflight-optimization/results.json`，修复与缓存命中回归见 `apps/artifacts/unity-embedded-1795236307280/summary.json`。开发后端重启后加载新代码。

### 命中预检缓存时复用文件（2026-11-21）

原缓存把元数据和资源写进同一个文件。命中时，后端仍需将约 92 MiB 的 Asslie 展开资源复制到会话。缓存现将元数据与 UnityFS 文件分开。会话通过硬链接读取已校验的 UnityFS 文件，关闭会话和淘汰缓存各自移除对应路径。首次生成缓存时也可共用文件。旧格式第一次成功读取后迁移，硬链接不可用时继续复制。源资源仍按内容 SHA-256 验证。 [缓存登记](runtime-cache-registry.md#26-物品模型预览缓存)

在同一个预热的 D3D11 Player 上交替打开服装。Asslie 上衣在每种条件下各测 12 次，命中缓存的处理从 39.8 ms 降到 2.7 ms，300×300 JPEG 首帧从 378 ms 降到 335 ms。NightclubSlipDress 的首帧从 301 ms 降到 283 ms，Alice 上衣从 287 ms 降到 249 ms。三个样本各自的前后 JPEG 逐字节一致。另通过同包上下装、修复贴图服装交替切换，以及 40 项后端测试。 [原始计时](../tmp/clothing-preflight-optimization/link-results.json) · [GPU 回归](../artifacts/unity-embedded-1795237020670/summary.json)

### 已启动 Player 的服装首帧实验（2026-11-21）

用独立的 Unity 6000.6.9f1 / Built-in / D3D11 Player、常驻源码后端及已命中的贴图预检和默认发型缓存测试 Asslie 上衣、下装。计时从发起请求到收到 300×300 JPEG。上衣的阶段中位数包括后端准备约 45 ms、打开 AssetBundle 16 ms、Unity 请求 prefab 和依赖 122 ms、服装材质初始化 14 ms、两次取景和试穿约 16 ms、模特皮肤初始化 39 ms、从提交 GPU 绘制到读回约 37 ms。JPEG 编码约 0.8 ms。读回区间包含等待 GPU 完成前序工作。

| 实验 | 基线 → 实验首帧中位数 | 首帧 |
| --- | ---: | --- |
| 上衣继续使用同一已加载 AssetBundle，保留原来的每会话模型实例 | 338 → 200 ms | JPEG 逐字节一致 |
| 上衣和下装交替，共用同一已加载 AssetBundle | 335 → 222 ms | 各自 JPEG 逐字节一致 |
| 同包上下装交替，加载期间使用 120 FPS | 335 → 185 ms | 各自 JPEG 逐字节一致 |
| 上衣单独测试 120 FPS | 356 → 317 ms | JPEG 逐字节一致 |
| 上衣改用同步加载主包和目标 prefab | 356 → 335 ms | JPEG 逐字节一致，需另测主线程占用和取消 |
| 上衣复用已初始化的模特皮肤材质 | 338 → 285 ms | JPEG 发生变化，需进一步定位 |
| 提高 Unity 后台加载优先级 | 356 → 359 ms | JPEG 逐字节一致 |
| 首帧输出宽高折半 | 356 → 343 ms | 首帧画面变化 |

当前代码切换物品时释放主包。隔离实验改为在同一 Player 内保留一个已校验的同包资源，按缓存文件身份判定复用，每次仍按目标 prefab 创建实例。原型使用无外部依赖的同包服装。正式接入需要补齐缓存内容身份、生命周期、文件占用、内存边界、失效和取消验证。进一步测试可比较选择物品后提前准备资源、合并管道加载与首帧命令、以及打开预览后先展示上次同视角截图。预先保存的截图只影响再次打开时的可见反馈。 [原始分段计时](../tmp/warm-preview-first-frame/timing-15621-300x300-1795238026501.json) · [上衣驻留实验](../tmp/warm-preview-first-frame/timing-15621-300x300-1795238174839.json) · [上下装交替对照](../tmp/warm-preview-first-frame/timing-15621-300x300-1795238590389.json)

Sideloader 对可流式读取的 ZIP 项使用 `LoadFromFile` 的 offset 参数。Unity Addressables 示例展示了资源实例及引用计数的生命周期，适用于设计短期资源驻留。Unity C# 引用源码提供 `AsyncGPUReadback`，可用于测量 GPU 回读是否能与别的工作重叠。 [Sideloader](https://github.com/IllusionMods/BepisPlugins/blob/master/src/Core_Sideloader/Core.Sideloader.ZipmodInfo.cs) · [Unity Addressables 示例](https://github.com/Unity-Technologies/Addressables-Sample) · [Unity GPU 回读接口](https://github.com/Unity-Technologies/UnityCsReference/blob/master/Runtime/Export/Graphics/AsyncGPUReadback.bindings.cs)

### 短期保留服装资源包（2026-11-21）

开发版在同一 Player 中保留最近加载的一个服装主包。适用范围是 128 MiB 内的预检缓存资源、会话通过硬链接读取且没有外部 `TexAB` 依赖的服装。后端以源内容摘要和缓存文件身份识别资源。切换到不同资源或类别、加载失败、关闭预览后空闲 10 秒、Player 退出时释放旧包。每次仍重新实例化选中服装，会话临时目录按原生命周期清理。服装加载到首帧期间临时使用 120 FPS，随后恢复原帧率和垂直同步设置。

量产代码用常驻后端、预热的 D3D11 Player 和已命中的预检缓存交替打开 Asslie 上衣和下装。各测 12 次，300×300 JPEG 首帧中位数由 346 ms 降到 173 ms。两件服装各自的 JPEG 逐字节一致。另验证了空闲释放、缓存文件替换、加载失败恢复、取消、同包切换和跨包切换。Electron 回归覆盖自动首帧、KeepAlive 停用后返回、截图和 renderer 销毁。40 项 Python 测试和 5 项 Node 协议测试通过。Windows 进程内存对照为单次采样，范围是工作集和私有内存。开发 Player 使用现有 Unity Windows Player 编译配置更新托管程序集。 [首帧计时](../tmp/warm-preview-first-frame/production-results.json) · [进程内存采样](../tmp/warm-preview-first-frame/production-memory.json) · [GPU 回归](../artifacts/unity-embedded-1795239832010/summary.json) · [Electron 截图](../artifacts/unity-preview-ui-1795240052761/capture.png)

## Furuta Yuka 服装模特

默认发型使用从 `PickleHair46.zipmod` 原样提取的 `[Pickle] Hair 46` 后发。Prefab 和贴图包位于 `Assets/StreamingAssets/pickle-hair-46/`。Player 直接读取这两个包，从当前 HS2 安装目录只读加载 `chara/hair_shader_mat.unity3d`，用 `diffuse` 与 `hair_dithering` 初始化 `Hair0307`，再挂到 `N_hair_Root`。服装和女姿势预览无需索引或打开头发模组。资源缺失时使用模特快照里的原发型。显示新发型的预览沿用头发超采样。只含 T020 的隔离索引渲染结果见 `apps/artifacts/unity-embedded-1795173059639/`。

`Baiken top`（2075）同时含 `CmpClothes` 和 `CmpHair`。已登记的服装 Kind 优先决定试穿流程，服装上的 `CmpHair` 不触发发型试戴或缺少发型材质上下文的提示。D3D11 实测上衣绑定 1 个蒙皮网格、挂接 2 条附加骨链，并加载默认 `Hair0307`。同一 Player 顺序验证 Baiken 上衣、独立 Baiken 发型、Hair 46、Asslie 上衣和女姿势，记录见 `apps/artifacts/unity-embedded-1795255580040/`。

2026-11-21 衣服 `[asslie] fo_balu_top2` 的首帧分段计时发现，复用 Player 时，每次重新打开三个发型资源包并初始化材质约占 0.32 秒。Player 首次使用默认发型时保留一份已初始化的模特发型模板，后续试穿或女姿势实例化该模板。模板由其 shader 包路径、大小和修改时间约束，其他安装目录或更新后的 shader 包走常规加载。Unity 关闭模板使用过的 bundle 文件句柄，并保留模板所引用的对象，因此同一 Player 也可单独打开 Hair 46 发件。

命中预检缓存且复用 Player 时，从请求到收到 300×300 JPEG 的四次中位数从 **785 ms 降至 398 ms**。首帧 JPEG 的 SHA-256 全部一致。缓存从该进程里的首次试穿或姿势加载开始生效。实际 D3D11 顺序验证了上衣、Hair 46 发件、T-pose、Studio 道具、地图及返回上衣，并验证了试穿切换和 512×512 PNG。可在 `apps/` 运行 `node scripts/smoke_unity_preview.cjs --samples --items 15621,42232,17984,29326,2,15621 --reuse --expect-mannequin --expect-default-hair --expect-default-hair-cache --expect-hs2-skin`。计时见 `apps/tmp/asslie-preview-diagnosis/`，GPU 回归见 `apps/artifacts/unity-embedded-1795234439011/`。开发 Player 使用现有 Unity Windows Player 编译配置更新托管程序集。完整 Editor 构建受本机许可证限制。

隔离 Electron 使用更新后的开发 Player 验证自动首帧、KeepAlive 停用和返回、快速切换、截图与取消。截图见 `apps/artifacts/unity-preview-ui-1795234530518/capture.png`。

物品浏览的「工具」对可绑定的女性服装默认显示模特。服装预览只启用当前选中的单品。预览区右上角、背景按钮下方的人形图标切换试穿和单件查看。上衣和内衣取景会包含脸部。素材来自用户提供的人物卡在 HS2Next 中装配后的自然站姿快照。Player 按骨名重绑服装，保留原权重，以四骨蒙皮绘制。固定站姿预览对特殊体型和自定义辅骨可能出现穿插，2BdlcTop Cloth 的局部裙摆形状与游戏布料模拟有差别。

服装预览实例在合成材质、测量取景范围和绑定模特前，按 `CmpClothes` 的 `objTopDef` / `objBotDef` 启用穿着模型，并隐藏 `objTopHalf` / `objBotHalf` 指向的半脱分支。共用的穿着分支保持启用。`sjjpl_yz_top_123`（33921）原本同时启用两套网格，修复后实际绘制和绑定均由 4 个网格减为 2 个，穿着状态在试穿和单件模式中一致。同包下装（33920）及上衣、连身裙、头发和道具切换通过 D3D11 回归，记录见 `apps/artifacts/unity-embedded-1795270064928/`。

试穿时按 HS2Next 的 `additional_bones` 规则读取主包中属于当前 prefab 的骨链登记，将登记的骨链挂到模特同名父骨骼下，保留局部变换和原有权重。可挂接的骨链计入网格的绑定覆盖率，切回单件时恢复原父级和同级顺序。Sakuraba 23-12-s01 的 24 条骨链和 22 个蒙皮网格通过实际 GPU 绑定、切换、旋转及截图验证。23-12-s02 同样通过。回归见 `apps/artifacts/unity-embedded-1795182730597/` 和 `apps/artifacts/unity-embedded-1795182792470/`。预览使用静态蒙皮。

模特几何与基础贴图约 9.9 MiB，由 `tools/unity6-preview/scripts/build_clothing_mannequin.py` 从站姿 GLB 和 HS2Next 骨骼快照生成。Player 每进程加载一次模板，切换物品时释放实例。服装回归用 `node scripts/smoke_unity_preview.cjs --samples --items 25022,16074,16076,16078 --reuse --expect-mannequin`。Electron 界面复验使用 `scripts/smoke_unity_preview_ui.cjs --item 25023 --expect-mannequin`。

Furuta Yuka 的原睫毛贴图 `c_t_eyelash_012` 将覆盖率存于红色通道。模型资源保留 2048×1024 的覆盖率贴图，并把原材质阈值应用到 Alpha。Built-in Player 为睫毛单独启用双面透明混合，避免 Standard 画出整片深色网格。使用 2BdlcTop 的 512×512 面部近景确认可辨别单根下睫毛。

人物使用随相机朝向的暖色主光与中性补光，两盏聚光灯以头部为中心，照亮脸和颈部，仅照射模特网格。原颈线来自头部边界与身体颈口内翻边重叠。资源生成时裁掉颈口内翻边，把 28 对颈部顶点对齐到同一位置并使用相同法线。正面和侧面 GPU 截图覆盖睫毛、打光和颈部缝合。

模特从当前物品关联的 HS2 安装目录读取 `fo_head_30.unity3d` 和 `mm_base.unity3d` 的原版 `AIT/Skin True Face` 与 `AIT/Skin True`，保留人物卡合成肤色和妆面，叠加 `furuta-yuka.skin` 中的法线、遮蔽和细节贴图。脸和身体共享一盏随相机转动的暖白补光，让头颈连续、腰腹和腿部更亮。暖白补光只照模特。原版材质不可用时整组使用 Standard。报告字段 `mannequinSkinShaders` 记录实际使用的 Shader。

### 默认站姿（2026-11-20）

服装和头发预览共用按用户截图调整的站姿。两侧上臂向躯干收近 11°，在肘部加轻微的向前、向外弯曲，让手腕在胯部外侧留出空间。参考图只显示上半身，腿部用现有站姿。HS2Next 先恢复既有骨骼快照，再用四个手臂骨骼的旋转烘焙身体与随模特上衣，并将同一套骨骼写入 `furuta-yuka.bytes`，供试穿服装使用。检查确认资源内几何差异仅在身体和上衣，材质、贴图、UV 和三角形索引逐字节一致。项目资源与开发 Player 都使用新版快照。

服装和发型模特共用 35° 的透视投影及正面平视的初始朝向。服装按衣物范围取景，发型按头部取景。切换服装模特时等待骨骼绑定更新后再出图，首帧和按 `F` 复位使用同一取景逻辑。此前针对 `[3dh9527] MiniCheongsam`（16114）的正交取景对照保存在 `apps/artifacts/preview-upright-20261120/`。

2026-11-21 移除了服装试穿时绕骨盆施加的 11° 整体前倾，恢复模特原始站姿。用 Alice 的 `qszltop`（29694）在同为水平的相机下对比正面和侧面，确认侧面头肩不再整体前移。对照见 `apps/artifacts/preview-standing-20261121/`。

上衣和文胸试穿（Kind 240、242）使用接近眼睛高度的机位。相机沿自身上方向抬高，垂直移轴根据相机距离更新，让按服装范围计算的取景目标留在画面中心。默认俯仰为 0°，正面和水平环绕时使用同一机位高度。单件模式使用其自身范围取景。实测 LS `2BdlcTop Cloth`（25023）的正面和 90° 侧面，确认机位由 13.35 升到 16.07（Unity 坐标），复位及切回试穿均恢复相同相机参数。截图见 `apps/artifacts/preview-camera-height-20261121/`，八项 D3D11 回归见 `apps/artifacts/unity-embedded-1795251310944/`。

- HS2Next 可作为姿势预览和导出环境。此次由 HS2Next 的蒙皮渲染器烘焙模型，然后通过现有生成脚本写入 Unity Player 的模特资源。
- 姿势模组样本 `[DeathWeasel]_Mannequin Pose.zipmod` 已确认有 `Kind=501` 登记、`edit_F` 控制器和 `f_manekin` 动画。复用此类姿势需按 CSV 定位动画状态、在匹配骨架上采样一帧，再生成模特快照。参见[女性姿势转换](mod_manage/pose_zipmod_conversion.md)。
- 用户提供的 `2020_0102_2248_05_472.dat` 通过 HS2Next `pose.load` 实测加载并烘焙。64 个 FK 键解析出 62 个映射，文件包含 13 条 IK 记录且全局 IK 关闭。该文件用于验证蹲姿的导入路径。

隔离 Built-in / D3D11 Player 实测 2BdlcTop、Kafka coat、两款头发、Studio 道具和地图，并覆盖四骨绑定、模特切换、相机复位和 Player 复用。正面同取景前后对比及斜侧截图位于 `apps/artifacts/mannequin-standing-pose/`，GPU 回归位于 `apps/artifacts/unity-embedded-1795150023873/`。隔离 Electron 使用开发 Player 验证了实际头发预览的自动首帧、模特开关、截图和页面返回复用，记录位于 `apps/artifacts/unity-preview-ui-1795150188991/`。

### 高跟鞋试穿（2026-12-11）

女性鞋（`Kind=247`）按包内 CSV 的原始物品 ID 读取本 zipmod `manifest.xml` 的 `AI_HeelsData`，包括原始 ID 0。登记顺序和非法 ID 的处理沿用 HS2 Next 的 `HeelsData`。没有对应条目的鞋沿用普通站姿。

Player 参考 HS2 Next 的 `HeelsLift` 和 `HeelsFoot`，抬升 `cf_N_height`，按顺序应用双侧脚踝、脚掌和脚趾的局部位移、缩放、固定朝向和带限幅的逐轴旋转。模特与鞋共用这套骨架，模特皮肤使用现有四骨数据重新烘焙。每次试穿从模板实例生成一次高跟姿态，切到单件时恢复鞋的原始骨骼绑定。

D3D11 对比了鱼嘴高跟 16570、厚底鱼嘴高跟 16501 和低跟鞋 10936。三款鞋切回试穿及重复加载后的画面逐字节一致。单件模式、普通靴 469 和上衣 15621 的对照截图与修复前逐字节一致。56 项后端测试通过，另用隔离 HTTP 接口验证了这五个真实物品的预览请求。开发 Player 已更新托管程序集，现有安装版需重新打包才能使用修复。 [侧视对照](../artifacts/high-heel-preview-compare/side-by-side.jpg)

### 模特身体补光（2026-11-20）

所有显示模特的预览共用身体皮肤柔光。头颈保留共用基础补光，身体柔光在颈圈附近衰减，从锁骨向胸口和四肢平滑增强。站姿资源的 28 对颈圈顶点及法线逐字节相同。柔光中心上移后，红裙的胸口、手臂和腿部取样进一步提亮，脸部和裙面取样一致。红裙、T020、发型近景、女姿势及无模特道具的实测见 `apps/artifacts/unity-embedded-1795175952462/`。

服装和头发预览共用一对随相机转动的宽角聚光灯。取用面部主光和补光的颜色，以身体网格为定位基准，从斜上方补亮躯干、手臂和腿部。灯光作用于模特层，覆盖肤色和头发预览中模特自带的衣物，切换单件预览时关闭。

Darkruler 2B 的正面和斜侧全身对照见 `apps/artifacts/mannequin-body-light-20261120/`。同一正面取景下，上衣、腰腹、手和裤腿的取样亮度分别提高约 21、30、23 和 20，面部取样一致。实际 D3D11 Player 复验了 2B、其他头发、试穿上衣和下装、Studio 道具及地图。同一预览路径的 2B 单件、Studio 和地图截图与修改前逐字节一致。Electron 页面通过首帧、模特开关和会话复用检查。开发 Player 已更新程序集。

## Furuta Yuka 头发模特（2026-11-20）

后发、前发、侧发、扩展发默认在 Furuta Yuka 上预览。预览实例隐藏人物卡的两块原发网格，启用原上衣、长裤和鞋，并将当前发件挂在 `N_hair_Root` 下。登记行的 `Weights=1/2` 按骨名分别接身体或脸部骨架。其他发件保留自身骨架。预览保留原材质初始化，以四骨蒙皮静态绘制。长发默认聚焦头部，可拉远查看或用人形图标切回完整发件。

带模特的头发预览首次打开及按 `F` 复位时，由模特头部的位置和尺寸决定相机取景。原先头发包围盒参与计算，导致更换发型时脸部的位置和大小发生变化。正面默认构图按 2B 参考图拉近，发件宽度约占画面的一半，发顶距上缘约占画面高度的 11%。较高的发型可能超出画面上缘，可滚轮拉远查看。单件模式继续以发件本身为取景基准。

D3D11 实测的七款发件覆盖四类头发及本体发件，相机坐标和取景中心完全一致。切换回模特、相机复位和同 Player 切换均通过。2B 单件、T020、Studio 与地图截图和修改前逐字节一致。开发 Player 已更新，GPU 回归见 `apps/artifacts/unity-embedded-1795145673172/`，Electron 首帧见 `apps/artifacts/unity-preview-ui-1795145757281/initial.jpg`。

头发模特与服装模特共用随相机转动的主光、补光以及脸部和肤色灯。Darkruler 2B 后发前后灯光对照与八款实际发件的 GPU 回归覆盖四类头发、本体头发、模特开关、相机复位及同 Player 切换服装、Studio 道具和地图。回归结果在 `apps/artifacts/unity-embedded-1795142272586/`，其中 T020、2BdlcTop、Studio、地图和 2B 单件截图与调灯前逐字节一致。隔离 Electron 用更新后的开发 Player 验证了 2B 自动首帧、人形按钮、背景切换和页面停用后恢复，截图见 `apps/artifacts/unity-preview-ui-1795142331900/initial.jpg`。开发 Player 使用现有 Windows Player 编译配置更新程序集和模特资源。完整 Unity Editor 构建遇到本机授权错误，安装版仍需重新构建。

### 大力 DALI 24B 后发隐形修复（2026-11-21）

`大力DALI-DL分享24B`（3448）的主包 `tf2.unity3d` 和外部贴图包 `tft.unity3d` 中，DXT5 贴图 `1` 和 `normal` 均各有一层实际数据，序列化时声明为零层。旧预览能加载 23,490 个三角面，但 Unity 6 D3D11 创建贴图视图失败，只显示模特。后发、前发、侧发、扩展发现在与服装共用贴图预检，检查 MainAB 和外部 TexAB 的预览副本。DALI 首次修复四份贴图，重开命中两个缓存，原 `Shader Forge/hair_07` 绘制双发髻与刘海。首次报告中的 D3D11 贴图错误消失。同一 Player 复验 DALI、2B、Pickle 三类发件以及 Asslie 上衣，49 项后端测试通过。 [修复前截图](../artifacts/unity-embedded-1795244610824/3448.png) · [复验报告](../artifacts/unity-embedded-1795244793546/3448-initial.report.json)

`[nikki] 1452`（27216）的主包 `nikki145.unity3d` 为 63.29 MiB，UnityFS 块表声明展开 268.31 MiB，超过原有 256 MiB 上限。将展开上限调至 320 MiB 后，隔离 HTTP 接口首次完成预检，第二次命中缓存。D3D11 和 Electron 实测后发与头饰出图。模组登记的 `nikki145_tex.unity3d` 缺失，预览继续使用主包已有材质。 [D3D11 截图](../artifacts/unity-embedded-1795261071733/27216.png) · [Electron 截图](../artifacts/unity-preview-ui-1795261095839/capture.png)

## 女性姿势模组 3D 预览（2026-11-20）

在物品浏览选择「女姿势」，右侧详情面板即自动显示穿衣 Furuta Yuka 的全身姿势，模组物品的预览下方依次是来源模组信息和删除入口。可用现有的旋转、缩放、平移、复位和背景切换。当前显示动画状态起点的静帧，部分姿势可见长发与衣物穿插。

后端从对应的 `Kind=501` 登记行取得 `MainAB`、`MainData` 与 `Clip`，沿用同包优先和游戏 `abdata` 回退规则。Player 按 `MainData` 加载 AnimatorController，优先采样 `Clip` 指定的状态，再匹配控制器内唯一的同名动画片段。空白或 `0` 使用控制器默认状态，适用于 `[STN] TPoseInMaker` 的 `tpose`。使用 `p_cf_anim` 下的原路径绑定，并将同一帧四骨蒙皮烘焙到模特和衣物。Studio 的 IK、动态骨骼和衣物物理属于游戏内求解。

`Assets/StreamingAssets/furuta-yuka.pose` 包含现有预览模特专用的蒙皮数据。可用 `tools/unity6-preview/scripts/build_pose_skin.py` 从 `furuta-yuka.bytes` 和同拓扑、同站姿的 HS2Next `*.weights` 导出重新生成。生成时校验所有正权重骨骼能映射到模特 Transform，最多四骨并归一化权重。开发 Player 使用现有 Windows Player 编译配置更新程序集和资源。新发行构建会随 StreamingAssets 部署。

通过隔离 HTTP 后端和 D3D11 Player 验证了 T-pose、两个 Mannequin 状态，以及 DMC、3dh9527 两套模组的四个动作。另测了 Player 复用、相机复位、四骨权重、512 PNG、返回 T-pose，并确认用作对照的服装、头发、道具和地图截图逐字节相同。回归产物见 `apps/artifacts/unity-embedded-1795150881737/`。Electron 自动加载与交互见 `apps/artifacts/unity-preview-ui-1795150828214/`。

本机已索引的 165 条女姿势全部通过隔离 HTTP + Unity 批量回归，包含 DMC 和 3dh9527 用动画片段名 `adv_f_-1_Idle` 登记的两行。结果见 `apps/artifacts/unity-embedded-1795151067057/summary.json`。

女姿势用水平正交镜头，打开及按 `F` 复位时朝向根据髋部和胸部计算。按该方向测量可见网格的投影，以当前视口限制缩放，受限方向目标占用 94%。拖动可水平环绕，滚轮和拖动平移沿用原操作。开发 Player 实测七个姿势，方形、横向和窄竖向画面均保留完整轮廓，T-pose 在 512×512 截图中的高度由约 66% 提升至 94%。服装、头发、道具和地图对照截图逐字节一致。回归见 `apps/artifacts/unity-embedded-1795152500730/`。

姿势采样完成后，Player 将 Hair 46 挂到已摆姿势的头部骨骼，再将实际蒙皮发丝纳入正交取景。五个姿势、服装和头发单件切换的 GPU 回归见 `apps/artifacts/unity-embedded-1795173281139/`，只含一个姿势的隔离 HTTP 回归见 `apps/artifacts/unity-embedded-1795173349371/`。

## 服装预览补光（2026-11-19）

长裙在贴图修复后仍偏白，禁用服装合成也不能消除。隔离 Player 保持原材质、相机、环境光不变，降低两盏随相机移动的直射光时，裙身从近白恢复为能看清细节的灰色；关掉直射光也没有恢复缩略图中的紫色。长裙、普通服装、NightclubSlipDress 与 Kermo 的全强度、55%、70% 对照见 `apps/artifacts/jss-preview-light-compare/comparison.jpg`。

当时对检测到 `AIChara.CmpClothes` 的 prefab 使用原补光强度的 70%。同一个 Built-in Player 切换十次通过（`apps/artifacts/unity-embedded-1795057053158/`），长裙复验见 `apps/artifacts/unity-embedded-1795057156496/`。目前的补光规则以文首的共用灯光说明为准。

2026-11-21 给服装试穿增加了一盏强度为 0.30 的中性补光，随相机转动，只照服装渲染层。T013（18313）的 512×512 正面截图中，布料取样的平均亮度提高约 6 个等级，脸、头发和皮肤取样一致。浅色 Baiken top（2075）也保留了亮部细节，两件衣服的单件截图前后逐字节一致。正面和侧面对照见 `apps/artifacts/preview-clothing-fill-20261121/`，D3D11 复用回归见 `apps/artifacts/unity-embedded-1795269051709/`。

## 部分服装自动预览首帧空白（2026-11-19）

`2BhsBBot@LSZCqq887387353`（物品 `16074`，`ls/2bhsB.unity3d` / `2bhs_botB`）加载时已有 10,800 个三角面，但 Unity 返回的首张 JPEG 只有背景；在相机位置不变时再次绘制即可见，复位重新测量蒙皮又会将取景中心移开。对照同包短裤 `16076` 首帧正常。这不是 Electron 漏刷新，也不是模型缺失或必须替换 Shader。

嵌入模式仅对含活动蒙皮的 prefab 保留加载状态到下一个 Unity 帧，让蒙皮更新后再回复首张图。初始取景继续使用实例准备时测得的边界，复位直接复用，不再重烘焙动态蒙皮。未增加固定毫秒延时或重复绘制；Built-in、原材质、补光及资源预检缓存不变。

在 `apps/` 下运行 `electron scripts/smoke_unity_preview_ui.cjs --item 16074` 可复验。新增检查在任何预览区交互前解码首张 JPEG 并判断非背景像素；旧 Player 为 `0/200704`，修复版手动与自动加载均通过（`apps/artifacts/unity-preview-ui-1795058042217/`）。同一 Player 切换九次，覆盖目标裙子、同包短裤、普通服装、旧缩放回归样本、头发、Studio 道具及地图（`apps/artifacts/unity-embedded-1795057826061/`）。用 Unity Windows Player 编译配置更新开发程序集，未重新打包发行版。

## 服装只用原材质与原底图（2026-11-19）

`B005_base`（物品 `18205`）的材质本来绑定蓝灰色 `B005_base_diffuse1`，CSV 的 `mc_1` 是染色区域遮罩。旧 Player 根据遮罩和默认颜色生成新贴图并覆盖材质；在 Shader、灯光和相机完全相同的隔离 A/B 中，合成版为红色，跳过合成版为蓝灰色（`apps/artifacts/unity-b005-color-ab/`）。该款启用三个染色通道，第二组默认色为红色，继续沿用原贴图。

## 服装默认多通道染色与花纹（2026-11-19）

模组按物品 CSV、原版服装按索引中的 ChaListData 来源定位主贴图和颜色遮罩。`create_clothes` 根据 `CmpClothes.useColorN` 和 `useColorA` 合成最多三路默认色。每个活动 Renderer 的第一材质槽须实际引用列表指向的主贴图，底图与遮罩须是同尺寸的独立纹理。颜色遮罩作为合成输入，最终写回实例 `_MainTex`。单通道无花纹路径沿用中性底色，多通道和默认花纹路径处理 prefab 的有效 `defMainColor04`。合成贴图长边最多 2048。

默认花纹取启用通道的 `defPtnIndex`，通过原版 Kind 348 的 `MainTexAB` 和 `MainTex` 定位贴图。后端缓存解析后的列表记录，Player 按需从游戏目录只读打开有匹配 ID 的包，并应用通道花纹色、UV 缩放、布局和旋转。花纹 ID 存在歧义、资源缺失或材质配对失败时保留 prefab 贴图。切换物品时释放实例材质、合成纹理和花纹包。当前合成覆盖主贴图，光泽和法线沿用 prefab 材质。

Built-in / D3D11 的 512×512 PNG 对照记录在 `apps/artifacts/clothes-color-preview/multi-pattern-check/comparisons/`。

- 原版短裤 `builtin:619` 逐路把默认色重置为白色，相对完整染色分别改变 31,271、1,758、62 个像素（最大 RGB 通道差至少 4）。三路在取景中均有独立变化，第三路的可见面积较小。原版开衫 `builtin:300` 完成双通道合成，紫裙 `43947` 的 PNG 与单通道版本逐字节一致，重复打开命中贴图预检缓存。
- 独立样例士兵上衣 `builtin:979` 加载原版迷彩花纹 `14`。同一相机、灯光和颜色下关闭花纹后，26,551 个像素达到同一变化阈值。移除花纹映射后的 PNG 与未合成的 prefab 像素一致。复用 Player 切换到其他物品并返回后，花纹图与首次加载逐字节一致。
- 可在 `apps/` 执行 `node scripts/smoke_unity_preview.cjs --samples --items builtin:979,builtin:619,builtin:300,43947 --reuse` 走常规预览入口。本次使用 Unity 6000.6.9f1 的同版本 Player 编译配置更新开发版托管程序集。对照覆盖预览器内部的材质行为，完整游戏画面对照属于另一验证范围。

在 `apps/` 下可用 `electron scripts/smoke_unity_preview_ui.cjs --item 18205 --expect-blue-denim` 复验首次显示与 KeepAlive 自动加载的蓝灰色像素（`apps/artifacts/unity-preview-ui-1795058620586/`）。同 Player 切换服装、头发、Studio 道具和地图通过。隔离 HTTP 后端复验 `18205` 与 `6918`，后者首次仍修复 22 张贴图，再次命中预检缓存（`apps/artifacts/unity-embedded-1795058836789/`）。开发 Player 用 Unity Windows Player 编译配置更新程序集，未重打包安装版。

## 地图场景加载与室内视角（2026-11-18）

用户的 `(Mas75) Cozy Room 1` 点击预览时显示 `LoadAllAssetsAsync<GameObject>` 原生异常。原因是该约 196 MiB 的 Unity3D 是 streamed scene AssetBundle，必须读取 `GetAllScenePaths()` 并通过 `SceneManager.LoadSceneAsync(..., Additive)` 加载，不能调用 prefab 资源读取接口。已在同一 Player 中按 `isStreamedSceneAssetBundle` 分支，普通物品仍走 prefab 路径。

场景按完整路径/场景文件名匹配 MainData；仅含一个场景时允许 MAPMOD 显示名称回退，多场景且匹配不唯一时明确报错。加载后保留实际场景对象、世界变换、静态批次和 lightmap 索引，统一套用现有 HS2Next 材质映射；禁用场景自带相机、灯光、音频及游戏 MonoBehaviour，由预览相机和灯光绘制。引用材质的兼容桥跳过 SceneBundle，避免再次调用仅适用于普通资源包的 `LoadAsset`。切换或失败时先等待场景卸载，再卸载自己的 bundle。启用内置 Audio 模块以接收场景音频组件，并在预览中关闭音频。

地图预览支持旋转、平移、缩放与截图。嵌入模式复位取景使用独立的方形基准比例，避免后台窗口尺寸干扰取景。Player 的 `inside` 动作按可见几何包围盒中心与约 42% 高度取景，可通过协议回归脚本验证。嵌入界面底部只在有材质提示时显示该提示。

诊断新增 `contentType`、`scenePath`、`sceneRootCount` 和简短 `errorMessage`。完整堆栈保留在报告/日志，应用画面只显示简短错误，并限制错误段落高度，避免错误文字撑满预览区。renderer / pipe 的有限动作新增 `inside`，只接受地图场景。

本次用该真实地图验证：`Assets/(Mas75) Cozy Room 1/scene/(Mas75) Cozy Room 1.unity`、1 个场景根、986910 三角形，使用 `HS2Next/Standard` 与 `HS2Next/Standard(Two Sided)`。原始提取后无需修改资源即可加载，外部全景和室内截图均已人工查看。地图 GPU/交互/截图/清理记录在 `apps/artifacts/unity-embedded-1794985721573/`；Electron 实际组件的室内按钮、错误短提示、错误恢复、KeepAlive 返回/切换/取消通过，截图在 `apps/artifacts/unity-preview-ui-1794985716568/embedded.png`。服装、头发和普通 Studio 三类回归仍通过，记录为 `apps/artifacts/unity-embedded-1794985784255/`。

已生成独立目录包 `apps/release/unity6-map-preview/win-unpacked/Star_Manager.exe`。包内冻结后端加包内 Player 的地图/室内/截图验证通过，记录为 `apps/artifacts/unity-embedded-1794985823703/`，ASAR 会话模块与源文件一致。未安装或发布，未迁移用户 runtime；仅验证这一张真实 SceneBundle，尚未覆盖所有地图、Terrain、水面/镜面/天气、游戏脚本、游戏原始光照与动态特效。

复验命令：`node scripts/smoke_unity_preview.cjs --maps`；隔离页面 `electron scripts/smoke_unity_preview_ui.cjs --maps`。验证最新目录包时，将 `STAR_MANAGER_PREVIEW_PACKAGE` 设为 `release/unity6-map-preview/win-unpacked`，再执行 `node scripts/smoke_unity_preview.cjs --packaged --maps`。

## 服装正面视角与随相机补光（2026-11-18）

服装初始背对用户的原因是通用轨道相机默认 `yaw=25`，位于模型负 Z 一侧，而 HS2 服装通常朝向正 Z。曾试用 `yaw=205` 的正面斜视角；根据用户随后要求，服装改为 `yaw=180`、`pitch=0`，正对正面。`FrameModel()` 在加载及复位/F 时恢复这一方向、中心及距离。判断依据为实际接收到的 `AIChara.CmpClothes`，不猜测文件名；当时头发也沿用 `25/12`，现已修正。报告增加 `cameraYaw/Pitch`、`cameraPosition/Target`，用于检查真正的观察位置。

相机转到正面后，原主光仍朝向固定世界方向，正面主要只有较弱补光，导致用户截图中的 T020 吊带偏暗。主光和补光现挂在预览相机下，局部方向分别为 `(35,-35,0)` / `(15,35,0)`，强度保持 `1.05` / `0.65`；旋转相机时持续从观察侧照亮模型。环境光、材质色和 Shader 映射未调整。加载地图时仍关闭地图自带灯光，使用这组预览灯，因此不代表原游戏光照还原。

Unity 6000.6.9f1 实际构建成功，`npm run build` 通过（原有 Lottie eval / 大 chunk 提示仍在）。真实 GPU 验证包括：

- 用户截图的 `T020_base`（物品 18320，10813 三角形，`HS2Next/Compatible/GDC/Clothes True Cutoff`）：调整前 `apps/artifacts/unity-embedded-1794986809795/18320.png`，调整后 `apps/artifacts/unity-embedded-1794986903372/18320.png`。相同正面相机、白背景及共同前景像素的平均 RGB 加权亮度由 104.75 升至 161.80（0–255；50628 像素），已人工查看布纹与蝴蝶图案。旋转、平移、缩放、复位、512 PNG、尺寸变化及清理通过。
- 服装 `moon_top`、头发 `moon_hair`、Studio `PS4 PRO` 三类回归：`apps/artifacts/unity-embedded-1794986902792/`。服装初始相机在正 Z，yaw 180、pitch 0，横向和高度与目标对齐；旋转/平移/缩放后复位恢复原方向。地图全景与室内回归：`apps/artifacts/unity-embedded-1794986903860/`。
- 最新目录包仍位于 `apps/release/unity6-map-preview/win-unpacked/Star_Manager.exe`，已包含本次正面与灯光修复。包内冻结后端和 Player 的三类验证为 `apps/artifacts/unity-embedded-1794987003961/`，地图验证为 `apps/artifacts/unity-embedded-1794987006389/`。使用隔离测试数据库，未复制用户 runtime，未安装或发布。

这轮灯光验证中，`[hooh] Casual Hoodie 01`（物品 22099）的旋转前后像素完全相同，记录为 `apps/artifacts/unity-embedded-1794986965515/22099-initial.report.json`。该空白后来确认为取景缩放问题，修复见下节。服装偏白、头发较暗及没有游戏同参数截图对照的既有边界仍适用。

### 头发正面视角（2026-11-19）

Darkruler 的 2B 后发（物品 4011，`p_c_hair_b_2B_00`）原先从负 Z 侧看到了后脑。单件预览改为正面平视，普通道具和地图使用 `25/12`。旧截图 `apps/artifacts/unity-embedded-1795054759962/4011.png`，改正面后的截图及回归报告见 `apps/artifacts/unity-embedded-1795055097361/`。默认模特模式见上文的 Furuta Yuka 头发模特。

开发运行可切换到其他物品再切回，重启预览会话以加载新 Player；已打开的旧 Player 不会自动替换。目录包用户需运行上面的更新目录包。复验指定真实服装：`node scripts/smoke_unity_preview.cjs --samples --item 18320`。

## 蒙皮网格取景缩放修复（2026-11-18）

`[AiLegend] Tifa's Shirt`（20581）与 `[hooh] Casual Hoodie 01`（22099）都能载入网格，但非单位缩放使取景包围盒偏离实际几何。`ModelInspection` 烘焙当前姿态时显式使用 `BakeMesh(..., useScale: true)` 补偿缩放，再转换到世界坐标；加载和复位共享同一计算。未修改 zipmod、材质回退、贴图预检及缓存。Tifa 原包仍缺少 CSV 指定的主贴图和染色遮罩，因此能显示模型但保留默认材质提醒。

在 `apps/` 下分别以 `node scripts/smoke_unity_preview.cjs --source-backend --item 20581` 和 `--item 22099` 验证首帧、旋转、缩放、复位及截图，记录为 `apps/artifacts/unity-embedded-1794998038151/` 和 `apps/artifacts/unity-embedded-1794998041281/`。普通服装、头发、Studio、地图与 43947 的预检/缓存也已通过。Unity Editor 缺少有效许可证，未完成整包重建；使用原 Windows Player 编译配置重新编译预览程序集，在隔离副本通过 D3D11 回归后更新开发 Player，已有发布包未改动。

## Kermo 材质的 URP 适配（2026-11-18）

以下为旧管线试验记录，其中的适配源码、Player 路径及 URP 断言已不再维护。

`Sakuraba_23-12-s01` 上衣（物品 14424）原先的 24 个材质全部回退 URP/Lit，涉及 6 个 Kermo Shader，透明叠层被通用 alpha test 裁断，流光部分出现黑色区域。新增自有 `StarManager/Kermo/Preview` 和 `KermoMaterials`，在既有 HS2Next 映射前精确匹配支持的名称：

- `Kermo/PBR/Cutoff`、`Kermo/PBR/Alpha Fade`；
- `Kermo/Diamond/cutoff`、`Kermo/Diamond/Alpha`；
- `Kermo/Anisotropy2.0/Anisotropic PBR Fade`、`... Fade ZWrite Off`、`... Fade SecondaryUV`；
- `Kermo/Special/flowlight_01`。

后续为幻海星穹套装补充 `Kermo/Anisotropy2.0/Anisotropic Alpha Fade PBR limited sparkle fixed` 及其 ` ZWrite On`、`Kermo/Special/flowlight_01_culloff`、`Kermo/Special/Spherical simulation uvcontrol unlit`，当前共 12 个 Kermo 名称。`Particles/Additive Intensify` 单独映射到 `StarManager/Particles/Additive Intensify`，报告模式为 `particle-urp-adapted`。

适配读取原材质和序列化关键字，保留 render queue、贴图与各自 ST，并使用 UV0/1/2、主/次色贴图、主/细节法线、Rough(R)/Metal(G)/AO(B) 贴图。Kermo 的 `_Roughness` / `_Roughness1` 在原 Shader 属性描述中分别是 Smoothness / Metallic，按这些语义映射。透明的混合和深度写入来自实际 Shader Pass：PBR Alpha 为 SrcAlpha/OneMinusSrcAlpha、ZWrite Off；Anisotropic 为 One/OneMinusSrcAlpha，只有普通 Fade 写深度；Cutoff 保持裁剪及写深度。不会误用材质中遗留的 `_SrcBlend=1`、`_DstBlend=0`、`_ZWrite=1`。`_CullMode`、实际 cutoff 阈值、背面法线开关继续保留；flowlight 强制双面且不写深度。

钻石重用原 `_RefractCube` 做近似色散，保留各向异性方向/强度、Rim、三层发光及静态闪点。预览时刻固定为 0，旋转/复位不会推进流光。噪声扰动、完整薄膜干涉、磨损、布料撕裂和原 Shader 精确 BRDF 尚未还原；此处是独立 URP 重建，未和游戏同参数画面做逐像素对照。其他名称的 Kermo Shader 仍走明确的通用回退，例如额外样本 14435 的 `Anisotropic PBR Cutoff` 和 `flowlight 02 fixed`。材质报告使用 `kermo-urp-adapted`，附加已应用的混合/深度/剔除/UV 和纹理名称；原材质与 zipmod 保持只读。

CSV 同时将 MainTex 和 ColorMask 设为 0 时，兼容桥直接保留 prefab 材质，不再将“明确关闭染色合成”误报为“缺失合成贴图”；真正请求但缺失的贴图仍提示。145 个 HS2Next Shader 和映射源码未改动，自有 Shader 进入构建强制保留集合，首轮为 147 个 Shader / 335 个变体；幻海星穹扩展后的集合见下文。

本机 Unity 许可证激活后已完成完整 Windows x64 / URP 17.6 / D3D11 Player 构建；既有 8 项语义检查与新增 Kermo 8 个家族的混合、深度、剔除、阈值、贴图别名、UV、关键字、源材质保留检查全部通过。构建仍有上游 AIT main Light / Skin 的既有 pow 告警，自有 Kermo Shader 无编译告警。开发默认 Player 位于 `apps/build/unity6-preview-urp/`；已有安装包未重打包。

在 `apps/` 下运行 `node scripts/smoke_unity_preview.cjs --source-backend --item 14424 --expect-kermo`，对 24 个实际材质检查混合/深度/裁剪、队列、UV1/2、折射贴图、无原生错误、近似材质前后像素差异及切回字节一致，再验证相机操作、复位、截图和会话清理。隔离构建结果在 `apps/artifacts/unity-embedded-1795007310622/`，已查看初始 JPEG 和最终 PNG，透明裙摆连续显示。配套手套/鞋子（14421 / 14423）、额外礼服（14435，明确保留上述两个未覆盖 Shader）、Tifa / Hooh（20581 / 22099）通过，普通服装→头发→Studio→地图→服装的复用回归为 `apps/artifacts/unity-embedded-1795007797550/`，NightclubSlipDress 预检/缓存为 `apps/artifacts/unity-embedded-1795007804764/`。另有 16 项后端资源准备测试、4 项 Electron 协议测试和基础 Player fixture GPU 检查通过。

### 幻海星穹 24_10_s03（2026-11-18）

用户指定 `[sakuraba]幻海星穹24_10_s03.zipmod`，GUID `[sakuraba]24-10-s03`，资源 `chara/sakuraba/sakuraba_24-10-s03.unity3d`。包内 160 个材质分属 6 个 Kermo Shader 和 1 个加法粒子 Shader；原 PBR/Diamond 已覆盖，上衣 37 个材质中另外 8 个此前回退 URP/Lit。REA 只读 ZIP 清单与 SHA-256 为 `6bb21207afa65ed50e1b7ba4d57479e6d9044a6f7b5ec3f99ad1eb249e9a09ea`，清单没有完整性矛盾；Shader 属性、Pass 状态及用系统 D3DDisassemble 解码的原 DXBC 另存 `apps/artifacts/kermo-24-10-s03/`，属于本机分析产物，不分发模组资源。

- 两个 limited sparkle 变体均为 One/OneMinusSrcAlpha，普通版 ZWrite Off，后缀版 ZWrite On；源材质中遗留的 `_ZWrite=1` 和 `_DstBlend=0` 不改变这些规则。保留多组 UV、EmissionMap alpha、EmissionMask alpha 闪点遮罩、NoiseTex、多色闪点、视角限幅参数和薄膜 RGB IOR。钻石的同名 `_IOR` 是标量，必须避免将它读为向量；专项检查覆盖这一区别。
- `flowlight_01_culloff` 固定 Cull Off、ZWrite Off、SrcAlpha/OneMinusSrcAlpha、RGB 写入，保留三层发光和独立 UV，alpha 由发光 RGB 总和与基础透明度产生。透明流光不会因 `_Color.a=0` 整体丢失。
- 球面无光照材质读取大小写不同的 `_Maincolor`、`_NormalTex`、`_EmissionTex`、两种反射立方贴图和强度；按 UV0 方向及 ControlUVSet 的 U/V 半径添加相机方向顶点偏移，保留 EffectBlend 与 BillboardSizeXYZ，反射法线采用相机坐标。该模组使用 UV2 控制半径、副色 UV1。
- 加法粒子保留纹理、顶点颜色、Glow（含 alpha）、SrcAlpha/One、Cull Off、ZWrite Off；启用 Unity 内置 particlesystem 模块，仅对这类已适配粒子以固定种子模拟 1 秒并暂停，使切换后备材质和复位能返回同一画面。配饰及 Studio 道具复用 HS2Next 未改动的 `AIChara.CmpAccessory`、`Studio.ItemComponent` 接收组件，保留 Assembly-CSharp 身份并记录来源哈希；仅接收序列化字段，不执行游戏配饰或 Studio 逻辑。

当前构建集合为 148 个 Shader / 336 个变体，构建校验既有 8 项语义、12 类 Kermo 和加法粒子材质。闪点分布、各向异性 BRDF、薄膜色彩和球面反射仍为 URP 重建近似；流光与粒子为静态预览，未进行游戏同参数画面对照，原始 zipmod 保持只读。整套回归命令：

```powershell
node scripts/smoke_unity_preview.cjs --source-backend --items 14470,14467,14468,14469,14464,14465,14466,14463,14471,14472 --expect-kermo
```

该命令只在隔离数据库复制选定的物品记录，依次检查上衣、两件下装、手套、三个头饰、背饰及两个 Studio 道具。每个实际材质必须为专用适配，检查源队列、透明/深度/剔除、球面副 UV 与 UV2 半径控制、限幅闪点、原生消息、相机操作、截图、后备切换的像素差异和切回一致，以及会话清理。

最终默认 Player 的整套回归位于 `apps/artifacts/unity-embedded-1795010985977/`，10 项全部通过，覆盖去重后的全部 160 个材质和 7 种 Shader；原生消息及材质警告为空，Studio 2 的 1 个粒子系统已固定。已查看十项深色背景截图拼图 `contact-sheet.jpg`，亦保留各项初始 JPEG、白底和深色底 PNG。上一件 Kermo 上衣 14424 回归位于 `apps/artifacts/unity-embedded-1795011106830/`；普通服装→头发→Studio→地图→服装的 Player 复用、缓存及返回像素一致回归位于 `apps/artifacts/unity-embedded-1795011110178/`，另有 4 项 Electron 协议测试通过。完整构建通过，自有两个 Shader 无编译告警，上游 AIT 的既有 pow 告警保留；最终核对源 zipmod 的 SHA-256 与分析前一致。开发默认 Player 已更新，已有安装包未重新打包。

## 背景与问题

Star Manager 当前预览通过 Python/UnityPy 将 MainAB/MainData 转为 GLB，再交给 Three.js。标准材质转换无法完整保留 HS2 专用 Shader。本次新增独立 Unity 6 最小工程，先验证原始旧资源的引擎加载能力，再决定后续嵌入方式。

2026-11-18 曾试验 URP；2026-11-19 试用后将应用统一为 Built-in。此后下文的 URP 实验仅保留历史记录。

HS2 使用 Unity 2018.4.11。Unity 6 可以加载部分旧 AssetBundle，但跨大版本、依赖和游戏脚本/Shader 的兼容性需要实际 Player 验证；替换渲染器不能自动补齐这些运行时逻辑。

## 当前实现

入口为 [`apps/tools/unity6-preview/README.md`](../tools/unity6-preview/README.md)。工程使用 Windows x64、Built-in、D3D11、Mono，提供文件选择、先加载显式依赖再加载主包、GameObject/MainData 选择、鼠标查看、资源原 Shader/Standard 近似材质、512×512 截图、JSON 诊断和错误阶段记录。初版验证记录保留在下节。

- Runtime：`Assets/StarManagerPreview/Runtime/`。
- Editor 配置、Player 构建和本机测试包生成：`Assets/StarManagerPreview/Editor/PreviewBuild.cs`。
- 命令行构建：`build.ps1`；实际 Player 回归入口：`smoke.ps1`。
- zipmod 定向只读提取、JSON 请求和可选 Player 启动：`scripts/prepare_preview.py`。
- 输出：`apps/build/unity6-preview-builtin/`；独立会话：`apps/build/unity6-preview-sessions/`。均为可重建输出，不修改 SQLite、zipmod 或游戏目录。

Electron 与物品工具的集成见文首；工作台 FBX 预览仍独立使用 Three.js。

## 验证结果

初版完成 10 项只读提取/路径/请求测试、8 项 C# 输入/输出路径保护检查、Runtime 对本机 HS2 Unity API 公共子集的离线 C# 编译，以及 `npm run build`。用户随后安装 Unity 6，本机已用 **6000.6.9f1** 实际编译 Editor/Runtime，构建 Windows x64 / Built-in / D3D11 / Mono Player 和测试包，工程版本同步到实际编辑器。

Player 位于 `apps/build/unity6-preview/StarManager.Unity6Preview.exe`，必须保留同目录 Data/Mono/UnityPlayer 文件。真实 GPU 为 NVIDIA GeForce RTX 5060 Laptop GPU，报告确认 `Direct3D11`、`is64Bit=true`、`renderPipeline=Built-in`。自生成立方体/球体通过 780 三角形及 512×512 PNG 验证，已查看实际截图。

本机 `moon_top`、`moon_hair`、`PS4 PRO / PS4` 三个真实样例均成功原生加载；原材质及 Standard 后备材质共六组完成截图并退出 0，输入 bundle SHA-256 前后相同。服装 4 个 Renderer（含 2 个空 Mesh 渲染器）/3164 三角形，头发 1/3352，Studio 1/4576。包内 Unity 版本为 2018.2.21f1（前两项）和 2018.2.14f1（Studio）。请求及历史只读准备报告位于 `apps/build/unity6-preview-sessions/renderable-samples-20261117/`，历史报告的 `rendered=false` 描述准备时点，实际运行结果单独保存在 `apps/build/unity6-preview-samples-*/summary.json`。

服装截图首次取景很小，根因是两个空 Mesh 渲染器仍携带约 23×17×8 的大包围盒。取景改为只计算活动、启用、具有 Mesh 的渲染器；蒙皮按 `BakeMesh` 当前顶点计算世界包围盒，并把 center/size 与实际可绘制 Renderer 数写入报告。测试 prefab 增加同类空渲染器，`smoke.ps1` 断言其不污染取景范围。支持 Unity 6.6 的无排序 `FindObjectsByType`，避免该编辑器的弃用编译警告。

服装/头发报告保留 DynamicBone、`AIChara.CmpClothes`、`AIChara.CmpHair` 缺失警告，Player 日志另有 2019.1 前 SerializedFile 的弃用提示。两份原材质画面偏白，Studio 可见深色机身；加载、`isSupported=true` 和截图成功均不能证明 HS2 专有材质参数/合成或与游戏画面一致。仍未接入 Electron 预览区。

最终构建日志为 `apps/build/unity6-preview-build.log`，本轮无 C# 编译告警。基础回归及实际截图：`apps/build/unity6-preview-smoke-7cd94c7fb6074840959903b4315b7bdc/`；三类样例六组回归：`apps/build/unity6-preview-samples-57dd00c824a0436fb73d5fc9be5a741a/`。服装有效取景范围已缩至约 4.09×5.71×2.96，已查看修复后原材质与后备材质截图。10 项 Python 测试、4 个 PowerShell 脚本语法检查和主应用 `npm run build` 通过，原有 Lottie eval / chunk 体积提示保留。

## XRM 参考检查（2026-11-17）

用户提供参考程序 `D:/desktop_app/XRM5/XrmUnityPreview.exe`。检查目的是借鉴原生资源预览的进程与加载边界，并核实它是否能作为 Unity 6 兼容性的证据。只读检查范围为该 EXE、同目录 UnityPlayer/GameAssembly、Unity 数据文件和 IL2CPP 元数据；没有启动参考程序，没有修改其文件或复制其二进制到项目。

| 项目 | 静态证据与结论 |
| --- | --- |
| 引擎版本 | `globalgamemanagers` 的 SerializedFile 版本为 **2018.4.11f1**，与 HS2 使用的引擎版本一致 |
| 架构与后端 | EXE 是 x64 原生 PE，没有 CLI 目录；PDB 标识为 `WindowsPlayer_Master_il2cpp_x64.pdb`，同时存在 `GameAssembly.dll` 和版本 24 的 `global-metadata.dat`，支持 IL2CPP 构建判定 |
| 管线 | `GraphicsSettings.m_CustomRenderPipeline` 的 FileID/PathID 都为 0，支持 Built-in 判定 |
| 图形与色彩线索 | `m_ShaderDefinesPerShaderCompiler.shaderPlatform=4` 是 D3D11 编译平台线索；`PlayerSettings.m_ActiveColorSpace=0` 为 Gamma。没有运行时图形 API 观测 |
| 入口参数线索 | IL2CPP 字符串表包含 `-zipmod`、`-entry`、`-shot`、`-pipe` |
| 进程通信线索 | `PreviewBoot` 元数据含 `StartPipe`、`CmdLoop`、`RplLoop`；字符串含 `.cmd`、`.rpl`、`XrmPipeCmd`、`XrmPipeRpl`、`ready`、`pong`、`loaded ` |
| 功能线索 | 字符串含 `load`、`focus`、`isolate`、`reset`、`grid`、`wire`、`tex`、`spin`、`shot`、`hwnd`、`quit`；元数据另含 `FrameCamera`、`ReadZipmod`、`LoadOne`、`ReleaseAll` |
| 加载策略线索 | 元数据含 `LoadFromMemory` 与 `LoadFromFile`，日志字符串描述内存加载和临时文件回退、依赖预算、实例化与取景阶段耗时 |

名称和字符串只能说明静态协议与实现线索。没有重建 `GameAssembly.dll` 中的方法体，也没有验证参数语义、JSON 字段、消息帧格式、命令调用链、嵌入方式或实际画面。此前本地 XRM viewer 将 zipmod 作为首个位置参数启动的做法，仍不是已验证的参考程序调用协议。

当前最小版采用独立 Player、定向提取、依赖先载入、原生 prefab 实例化、轨道相机、截图和诊断报告的分工；通过 Python 标准库提取到会话目录，再由 Unity `LoadFromFileAsync` 加载，便于记录失败阶段并控制内存。命名管道持续换模型、节点隔离、网格、线框和 HWND 宿主接入留待后续需要时实现。保留用户指定的 Unity 6 / Built-in / D3D11 目标及 Mono 最小构建，不引入参考程序的运行库。

检查同时补齐了输入文件保护：会话目录不得包含输入主包、依赖或源 zipmod，避免 Player 日志或提取副本在 C# 校验前覆盖输入；Player 启动请求解析失败时退出 2，避免宿主一直等待。工程清单只声明实际需要的内置模块，Legacy Input Manager 由 Editor 配置启用。

本机报告为 `apps/build/unity6-preview-reference/reference-inspection.json`，记录六个输入文件的 SHA-256 前后相同、Unity 配置、元数据名称、字符串索引和文件偏移。参考 EXE SHA-256：`5ebe12a4106a627c5786103ab5fc4c6a78d30247eff997e2910433c3f5f12243`。REA 会话证据：PE/CLI 分类 `ev_ce862f8c4d2013da7c51a5fa6830aa915139ffcd6aeb52965497795800552c48`；原生清单 `ev_0bc84fdff820548f222a8c4a58c3d15fadf0ec55a16283aa95b51d63561cd0a0`；Unity 入口字符串 `ev_49c6c630474a71443d6751870a1c7c5f554e9d93322b0e67ca5506ab29d9570f`。报告是本机静态摘要，不是原始源码或运行时验收。

## HS2Next 源码参考（2026-11-18）

用户提供本地源码 `插件/HS2Next/`。本轮只读核对的提交为 `d6db3c0b06dbe2ef904a0714ad1f215b876a21a3`，工作树无修改。以下结论来自文档、配置和实现对照，没有构建或运行 HS2Next，也没有将其兼容层移入当前 Player。其 Shader 测量误差和覆盖率属于项目自己的验证记录，不是 Star Manager 本轮实测结果。

### 工程与复用边界

- `ProjectSettings/ProjectVersion.txt` 为 **6000.6.5f1**；`Packages/manifest.json` 使用 **URP 17.6.0**。`ARCHITECTURE.md` 说明采用 Mono、Linear。它确实是 Unity 6 的独立重实现。
- README 声明发布版要求 D3D12；Windows 配置的图形 API 序列包含 D3D12、D3D11。这不能代替 D3D11 实机兼容验证。URP 与图形 API 是不同维度，使用 URP 本身不等于必须使用 D3D12。
- 初版预览器按用户当时指定的 **Unity 6 / Windows x64 / Built-in / D3D11** 构建。HS2Next 的绘制 Shader 使用 `UniversalPipeline` 标签并引用 URP ShaderLibrary，不能直接放进 Built-in 就获得相同效果。此处记录 Built-in 接入评估；用户随后要求最大复用现有 Shader，后续主线改选 URP，见后文决策。现有 Built-in Player 保留作对照。
- `LICENSE` 为 CC0 1.0；`THIRD_PARTY.md` 区分自身代码和第三方依赖。`CLEANROOM.md` 说明兼容字段来自资源 TypeTree、行为和 Shader 通过测量重建；本轮未复制游戏程序集、游戏资源或参考项目代码。

### 关键实现与当前缺口

源码链接以下均指用户提供的本地参考仓库。

| 层次 | HS2Next 实现与源码 | 对当前预览器的意义 |
| --- | --- | --- |
| 旧脚本反序列化 | [`gen_compat_stubs.py`](../../插件/HS2Next/Tools/gen_compat_stubs.py) 从 TypeTree 生成接收组件；[`CmpClothes`](../../插件/HS2Next/Assets/Compat/AssemblyCSharp/AIChara_CmpClothes.cs)、[`CmpHair`](../../插件/HS2Next/Assets/Compat/AssemblyCSharp/AIChara_CmpHair.cs) 保留渲染器分组、默认颜色、UV 和骨骼引用 | 不必执行原游戏 DLL 即可获取这些数据。但只补空类不能恢复材质或物理行为 |
| 程序集身份 | [`ARCHITECTURE.md`](../../插件/HS2Next/ARCHITECTURE.md) 将对应接收组件放进 `Assembly-CSharp`、`Assembly-CSharp-firstpass` 或原名 asmdef | Unity 资源引用包含程序集身份。当前 Runtime 为 `StarManager.Unity6Preview` asmdef，不能把接收类直接放进该程序集；也不能让它直接引用默认 `Assembly-CSharp`，需要兼容桥或调整程序集布局 |
| 服装贴图合成 | [`ClothesColorsUnit`](../../插件/HS2Next/Assets/HS2Next/Runtime/Chara/Edit/Units/ClothesUnits.cs) 读取 CSV 的 `MainTex/02/03`、`ColorMaskTex/02Tex/03Tex`，结合组件的 `rendNormal01/02/03`、`uvScalePattern`、服装颜色/花纹参数；[`TexCreator`](../../插件/HS2Next/Assets/HS2Next/Runtime/Chara/TexCreator.cs) 从 `chara/mm_base.unity3d` 复制 `create_clothes`、`create_clothes detail` 材质，用 Blit 生成带 mip 的 RT，再写回 `_MainTex`、`_DetailMainTex` | 单独实例化 prefab 未执行此流程，Shader 即使 supported 也可能只有默认贴图。保留 Built-in 时优先实测用户游戏中的原始合成材质；不能假定它跨版本运行必然正确 |
| 头发 Shader 与贴图 | [`HairMaterials.cs`](../../插件/HS2Next/Assets/HS2Next/Runtime/Chara/Edit/HairMaterials.cs) 读取 `chara/hair_shader_mat.unity3d`；显示类型选择 `hair_dithering` / `hair_cutout`，对应 CSV `TexAB` 中的 `TexD` / `TexC`，再写颜色、高光、金属度和平滑度 | 仅使用包内原始材质不一定就是游戏最终显示状态。当前 `moon_hair` 的 `mdgq/cloth-alpha-glitter` 没有在 ShaderMap 中找到显式同名映射，但不能据此判定 HS2Next 的完整头发加载流程不能处理它 |
| Shader 映射 | [`ShaderMap.cs`](../../插件/HS2Next/Assets/HS2Next/Runtime/Rendering/ShaderMap.cs) 包含 `Fitted`、`CopyAccepts`、`CopyRoutes`，按名称及属性布局区分同名不同版本；先复制材质，保留队列/有效关键字，再切换到拟合 Shader，未覆盖者回退 URP/Lit | 可借鉴映射和诊断策略。应保留原始模式与显式近似模式，不按 Shader 名称一刀切，也不把 Standard 后备模式标作 HS2 还原 |
| 动态骨骼 | [`DynamicBones/README.md`](../../插件/HS2Next/Assets/HS2Next/Runtime/Motion/DynamicBones/README.md) 明确接收组件只存数据，由独立 Chain / Stage 实现求解、碰撞和更新顺序 | 消除 DynamicBone 缺失告警与实现动态骨骼是两件事。静态物品预览可以先接收数据而不启用运动；角色动画需要单独验证 |
| 完整人物组装 | [`Chara/README.md`](../../插件/HS2Next/Assets/HS2Next/Runtime/Chara/README.md) 的骨架、身体、头部、服装/头发/饰品、遮罩、合成、形体与 Motion 分阶段构建 | 人物卡预览需要超出单 prefab 的资源上下文，不能仅增加几个 Shader 获得完整人物还原 |

### Built-in 下的接入顺序

当前请求只有 bundle、asset 和显式依赖，缺少列表行、游戏目录、颜色/花纹参数。完整服装合成不能仅凭当前请求可靠推断。后续实现以以下可验证边界拆分：

1. 按真实样例 TypeTree 引入最小接收组件及程序集桥，报告实际接收到的类型、渲染器分组和字段；先验证 `moon_top` / `moon_hair` 的反序列化，不导入整套 Compat 或游戏 DLL。
2. 在请求中提供明确的 HS2 物品上下文（列表行及所需资源路径，之后再接人物/服装卡参数）。准备端沿用只读精确提取，依赖在使用前加载。
3. 先验证服装默认参数的两张合成图和头发显示模式/贴图绑定。所有材质和 RT 都属于预览实例，切换模型时释放；缺纹理、缺组件和合成失败分别报告，避免把默认白图当作成功。
4. 原 Built-in 绘制 Shader 仍不兼容的具体家族，再参考 HS2Next 的输入语义和测量用例写 Built-in 替代实现。以同物品、同颜色/花纹、同相机和灯光的游戏截图作对照；单纯无报错或 PNG 非空不足以验收。
5. 人物卡组装、蒙皮重绑定和动态骨骼在静态材质验证之后独立接入。HS2Next 的 BepInEx 不兼容声明、Shader 近似和未覆盖项也必须保留在评估中，不能把该参考当作所有 HS2 插件均可运行的证据。

因此此前的“游戏脚本/材质还原限制”应理解为当前最小预览器尚未实现这些兼容流程，另有跨版本和未覆盖 Shader 的验证边界；不是已经证明 Unity 6 无法重现 HS2 材质。本轮只完成源码评估和接入设计，现有 Player 的能力与六组验证结果保持前述状态。

## 最大复用 Shader 的方案选择（2026-11-18）

### 结论与依据

用户最新目标为“利用现有条件，选择可以最大复用 shader 的方案”。将用户提供的 HS2Next 源码纳入现有条件后，选择 **Unity 6（当前本机 6000.6.9f1）/ Windows x64 / URP 17.6.0 / D3D11 / Mono** 作为后续实现主线。该目标调整了此前仅优先尝试原版 Shader 的 Built-in 选择；不是已经完成管线迁移。

本机只读统计 `插件/HS2Next/Assets/HS2Next/Shaders/` 为 **145 个 `.shader` 文件（145 个 Shader 声明）、22 个 `.hlsl` 文件**。这是源码数量，不是 145 类全部通过验证的 HS2 材质；部分是共用、隐藏或辅助 Shader。其现成 AIT、头发、Standard、Hanmen 等实现连同 `ShaderMap`、关键字与变体保留机制，比把这些 URP Shader 重新移植为 Built-in 更适合直接复用。

| 方案 | 可优先复用的内容 | 需要补齐的主要工作 |
| --- | --- | --- |
| Unity 6 + Built-in + D3D11 | 旧 bundle 中实际仍兼容的原始绘制 Shader、原始合成材质；当前最小 Player | 材质上下文与合成；不兼容的绘制家族需另写 Built-in 替代实现，HS2Next 的 URP 绘制代码不能直接使用 |
| **Unity 6 + URP + D3D11（选定）** | **HS2Next 的适配 Shader 源码、映射、材质字段语义、资源和合成处理流程** | 裁剪为预览器所需模块，配置 URP 灯光/深度/阴影，保留所需 Shader 变体，并在本机验证 D3D11 |

选择依据是复用现成实现、减少重复适配，不是已证明 URP 能比 Built-in 运行更多原始 Shader。HS2Next 的绘制 Shader 属于替代实现；原包中的 Built-in 绘制 Shader 不会因此自动成为 URP Shader。未知或未覆盖的模组 Shader 仍可能只能近似显示。

### 具体复用策略

1. **绘制使用现成 URP 适配。** 优先沿用 HS2Next 的属性名、类型、默认值和材质映射；保留同名 Shader 不同属性布局的识别、队列和关键字处理，不把所有材质统一改成 URP/Lit。
2. **合成与绘制分开。** 参考 `TexCreator`，优先尝试用户安装中的 `create_clothes` / `create_clothes detail` 等原始合成材质，以离屏 Blit 生成贴图，再供 URP 绘制使用。原始合成 Shader 能否在新 Player 工作须逐项验证；这不是声称任意 Built-in 场景 Shader 可在 URP 正常绘制。
3. **同时复用必要的加载流程。** 接收组件、CSV 指定的底图与遮罩、默认颜色/花纹、头发显示类型都属于材质效果的输入。仅复制 Shader 文件不足以解决当前偏白预览。
4. **保持 Windows x64 / D3D11 / Mono。** `PlayerBuild.cs` 明确支持按图形 API 选择构建，项目配置含 D3D11；此为选择 D3D11 的源码依据。当前已实测的是 Built-in / D3D11，尚未验证裁剪后的 URP / D3D11 Player。只有实际编译和 GPU 截图才能确认新组合可用。
5. **最小范围接入与验收。** 先覆盖现有服装、头发、Studio 三份样例及必要共享 HLSL、接收组件、资源加载和 Shader 变体，再扩展人物。参考 `Editor/PlayerBuild.cs` 的 ShaderVariantCollection 构建方式，避免空场景裁剪掉运行时才使用的 Shader；灯光、深度、阴影、透明与抖动相关依赖需随所用 Shader 一起验证。

现有 Built-in 最小工程与历史截图保留为兼容性对照；新路线验收需区分“原生加载成功”“合成输入完整”“使用拟合替代或近似后备”与“画面对照通过”。本次只落实方案决策与文档，未修改 Player 源码、Packages 或图形设置，也未把 HS2Next 的验证结论当作当前预览器的测试结果。

## URP 迁移实现与验收（2026-11-18）

历史试验，以下配置和验证命令不是当前实现。

### 实现

用户要求执行前述方案迁移后，当前最小工程已改用 **Unity 6000.6.9f1 / URP 17.6.0 / Windows x64 / D3D11 / Mono / Linear**。`build.ps1` 默认输出改为 `apps/build/unity6-preview-urp/`，原 Built-in 输出目录未覆盖。

- `Assets/ThirdParty/HS2Next/` 导入 145 个 Shader、22 个 HLSL、`ShaderMap.cs` 和 `MaterialCopies.cs`；记录 CC0 许可证、来源提交、原始哈希和 NOTICE。Shader/HLSL 和 MaterialCopies 与上游逐字节一致。`ShaderMap` 保留名称及属性布局路由、关键字和队列处理，只裁剪整应用的 fog/mosaic 控制器及 layer 依赖；预览 fog 关闭、rendering layer 使用 1。资源、游戏 DLL、字体及上游完整应用未复制，参考仓库未修改。
- `PreviewPipeline.cs` 创建可重建的 URP Asset 和 Renderer，启用 depth/opaque 纹理与逐像素额外光；生成 Resources ShaderVariantCollection，实际为 **146 个 Shader / 333 个变体**（导入的 145 个加 URP/Lit）。构建检查所有 145 个导入 Shader 均在 packed assets 中，防止空场景把运行时材质 Shader 裁掉。
- `PreviewMaterials.cs` 给实例复制材质，再使用 HS2Next 映射；未知家族回退 URP/Lit。原包材质不写回。手动开关改为强制 URP/Lit；历史 `--fallback-materials` / `useFallbackMaterials` 字段继续接受，其含义变为此显式近似模式。
- `Assets/Compat/HS2Next/` 的 `CmpClothes`、`CmpHair`、`CmpAccessory`、`Studio.ItemComponent`、`DynamicBone` 接收类保持原 `Assembly-CSharp` 身份；`PreviewCompatBridge` 通过回调连接 Runtime asmdef，并用 link.xml 保留接收类。只接收字段，不运行游戏代码或物理求解。
- 请求新增可选 `hs2` 对象，准备脚本支持 `--hs2-context`。服装在显式资源上下文下，用 `create_clothes`、`create_clothes detail` 原合成材质执行离屏 Blit，写入实例 `_MainTex`、`_DetailMainTex`；使用默认基础颜色、光泽和金属度。默认花纹尚未执行，非零花纹索引会警告。头发根据指定 `hairShaderMaterial` 切换显示 Shader，设置贴图及颜色/高光/金属度/平滑度，再走 URP 映射。
- JSON 报告增加 `sourceMaterials`（原包状态）、`renderedShader` / `renderedSupported` / 每材质模式、`activeShaders`、兼容组件列表、合成组数、头发初始化状态及材质警告。`fallbackMaterials=false` 仅表示未强制全部近似，不能据此认定每条材质都有拟合映射。
- 截图改为 URP `SingleCameraRequest` / `RenderPipeline.SubmitRenderRequest`；切换模型释放实例、映射/后备材质、合成材质和 RT，再卸载当前预览器持有的 bundle。

### 真实样例发现与处理

第一次 URP 回归正确加载几何和接收组件，但服装合成和头发初始化未执行，严格检查将其判失败。UnityPy 只读检查确认：`moon_top` CSV 的 `MainTex=Avatar_Kiana_C4_Material_Cloth` 实际是 Material，而不是 Texture2D；`moon_hair` CSV 的 `TexD/TexC=hair_t` 在包内不存在。两者的原 prefab 材质均绑定了实际纹理。

因此新增明确的 `hs2.allowPrefabTextureFallback`（默认 false）：只有显式启用，服装才能取该 Material 的 `_MainTex`，头发才能在指定纹理不存在时使用 prefab 已绑定的 `_MainTex`。每次使用均写入警告。这是对该样例的替代取图策略，不声称与游戏原加载逻辑完全相同。最新样例请求位于 `apps/build/unity6-preview-sessions/urp-samples-20261118-135543/`，含原游戏 `mm_base.unity3d` / `hair_shader_mat.unity3d` 的显式只读依赖；没有将游戏资源打入 Player。

### 最终验证

- Unity 6 实际构建成功，最终日志 `apps/build/unity6-preview-build.log` 无 C# 编译告警；UPM 成功解析 URP 17.6.0，Player 构建报告约 100.1 MiB。初次构建遇到许可证退出 198，用户激活后已成功重试。
- 构建前 **8 项材质语义断言**通过：Standard 路由、纹理/颜色、队列/关键字、URP Lit 贴图及 UV、cutout、源材质隔离；构建后 145 个导入 Shader 入包检查通过。
- 基础 GPU 回归 `apps/build/unity6-preview-smoke-c511724dd00241689d0feb98b753866d/`：URP / Direct3D11 / x64、`HS2Next/Standard`、780 三角形、512×512 PNG、空 Mesh 渲染器不污染包围盒均通过。
- 最终三类资源 **六组全部通过**，报告在 `apps/build/unity6-preview-samples-2ed66a5c7e6549a5a651c6ec4f4611c3/summary.json`；自动映射模式的服装使用 `HS2Next/AIT Clothes True`、完成 1 组颜色/光泽合成；头发使用 `HS2Next/Shader Forge/hair_07` 且初始化 true；Studio 使用 `HS2Next/Standard`。三类强制近似模式使用 URP/Lit。三份主包与两份原游戏依赖 SHA-256 前后相同。
- 服装/头发报告确实接收到 DynamicBone 与对应 `AIChara.Cmp*`，已无这些类型的缺失脚本警告；Player 日志仍有 2019.1 前 SerializedFile 的弃用提示。
- 12 项 Python 测试、8 项请求路径保护检查、PowerShell 脚本语法及主应用 `npm run build` 通过；Vite 原有 Lottie eval / chunk 大小提示保留。`validate-source.ps1` 迁移后只检查 Request 路径，不再声称用旧 HS2 API 编译 URP Runtime。

已查看 GPU 截图：服装拟合材质仍偏白，头发较暗，Studio 可见深色机身；强制 URP/Lit 的服装可见蓝色边线和深色短裤。这些结果确认管线、资源加载、合成和 Shader 映射通路，**没有同参数游戏截图对照，不能作为完整还原验收**。所有 145 个 Shader 入包也不代表水面、场景深度特效、mosaic 或地图灯光等整应用效果已接通。

## 适用边界

支持 prefab 静态预览、服装默认基础色/光泽合成及头发显式材质初始化；不执行完整人物组装、人物卡参数还原、默认花纹/图层、动态骨骼求解或场景包加载。尚未接入 Electron 的 `ModelPreview.vue`。报告 `shader.isSupported`、合成执行和截图成功均不等于与游戏画面一致；未知 Shader、缺失依赖、受保护资源与原生崩溃仍需结合诊断判断。
