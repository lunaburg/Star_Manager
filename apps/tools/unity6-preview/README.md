# Unity 6 最小原生预览器

独立 Unity 工程，用于预览 HS2 Unity 2018.4 资源。当前构建为 **Windows x64 / Built-in / D3D11 / Mono**，编辑器版本为 **6000.6.9f1**，输出至 `apps/build/unity6-preview-builtin/`。

**2026-11-17 已使用本机 Unity 6000.6.9f1 构建 Player，完成 RTX 5060 Laptop GPU 上的真实 D3D11 验证，以及服装、头发、Studio 三份旧资源的原材质/Standard 模式加载和截图。样例成功不代表全部 HS2 Shader 或游戏画面兼容。**

## 应用内使用

开发版和新打包版均使用 Built-in，不需要启动参数。重启开发版即可使用新 Player；已有安装包不自动替换。

保留资源原 Shader，`Sakuraba_23-12-s01` 的 Kermo 材质已用真实 D3D11 出图验证。使用 `Particles/Additive Intensify` 的粒子系统仍以固定种子模拟 1 秒并暂停，便于静态预览。见 [Built-in 验证](../../docs/unity6-native-preview.md#常驻-built-in2026-11-19)。

服装和头发默认正面平视，复位/F 恢复正面；主光和补光随相机旋转，避免衣服正面偏暗。T020 与 Darkruler 2B 的真实 GPU 对照见 [视角与灯光](../../docs/unity6-native-preview.md#服装正面视角与随相机补光2026-11-18)。

地图 SceneBundle 已支持 Additive 场景加载，地图控件可点“进入地图”查看室内，或点“查看全景”返回。Cozy Room 1 实测成功；更多地图及游戏脚本/光照仍待覆盖，见 [地图验证](../../docs/unity6-native-preview.md#地图场景加载与室内视角2026-11-18)。

Star Manager 物品浏览 → 选中物品 → 右侧“工具”。服装自动加载，可绑定的女性服装默认穿在 Furuta Yuka 身上，右上角背景按钮下方的人形图标切回原服装。后台 Unity 通过本地命名管道返回画面，在 Vue 内旋转、平移、缩放、放大、复位和截取 PNG。工作台 FBX 继续使用 Three.js。见 [服装模特](../../docs/unity6-native-preview.md#furuta-yuka-服装模特)。

## 功能

- Windows 文件选择器打开本地 `.unity3d` / AssetBundle，支持手动添加依赖包；依赖先于主包加载。
- 列出主包中的 GameObject，按 CSV `MainData`、对象名或完整 AssetBundle asset path 选择；自动选择时优先有 Renderer 的对象，显式名称不存在时报错。
- 鼠标左键旋转、右键/中键平移、滚轮缩放，`F` 或按钮重新取景。
- 保留资源原 Shader，可手动切换 Standard 近似材质和深浅背景。
- `CmpClothes`、`CmpHair`、`CmpAccessory`、`Studio.ItemComponent`、`DynamicBone` 数据接收；服装保留原绘制 Shader，可选 HS2 上下文支持单通道默认染色以及头发 Shader、贴图和颜色设置。接收 DynamicBone 数据不会启用物理求解。
- 512×512 PNG 截图、JSON 诊断报告，记录实际 Unity 版本、图形 API、64 位状态、管线、Renderer、三角形、原 Shader 与支持状态、最近原生告警。
- 启动参数和 JSON 请求，可独立运行；另支持 Star Manager 的后台命名管道与离屏画面集成。
- Python 标准库工具仅提取 zipmod 指定资源及显式指定的依赖，保留源归档和本地资源不变。

## 构建

安装 Unity 6 Windows Editor，并确保已激活相应许可证、能够构建 Windows Player。本工程使用 Mono，无需 IL2CPP 工具链。

在仓库根目录运行（编辑器路径换成本机实际路径）：

```powershell
.\apps\tools\unity6-preview\build.ps1 `
  -UnityEditorPath 'C:\Program Files\Unity\Hub\Editor\6000.6.9f1\Editor\Unity.exe' `
  -WithSmokeFixture
```

也可设置 `STAR_MANAGER_UNITY6_EDITOR`；默认检测 `%ProgramFiles%/Unity/Hub/Editor/6000.*/Editor/Unity.exe`。输出位于 `apps/build/unity6-preview-builtin/`，包括 `StarManager.Unity6Preview.exe`、其 Data/Mono 目录和 `build-info.json`；应保留完整输出目录。构建时编辑器须有有效许可证。

交互式编辑：Unity Hub 添加本目录，打开后执行 **Tools → Star Manager Preview → Configure Built-in + D3D11**，再打开自动生成的 `Assets/Generated/Preview.unity` 并 Play。构建保留 Standard 供近似材质使用；离屏绘制使用 `Camera.Render()`。

## 使用

打开空预览器：

```powershell
& .\apps\build\unity6-preview-builtin\StarManager.Unity6Preview.exe -force-d3d11
```

直接打开资源并指定 MainData：

```powershell
& .\apps\build\unity6-preview-builtin\StarManager.Unity6Preview.exe `
  -force-d3d11 --bundle 'D:\Samples\item.unity3d' --asset 'p_sample'
```

zipmod 本身不是 AssetBundle。先准备只读副本和请求，再交给 Player：

```powershell
python .\apps\tools\unity6-preview\scripts\prepare_preview.py `
  --zipmod 'D:\Samples\item.zipmod' `
  --bundle 'abdata/chara/example/item.unity3d' `
  --asset 'p_sample' `
  --dependency 'D:\Samples\shader-dependency.unity3d' `
  --capture `
  --player .\apps\build\unity6-preview-builtin\StarManager.Unity6Preview.exe
```

`--bundle` 在有 `--zipmod` 时必须是包内完整路径，包括 `abdata/`；否则是本地文件。可重复 `--dependency` 添加本地依赖，或重复 `--dependency-member` 添加同一个 zipmod 内的依赖。跨包依赖需先提取，再作为本地依赖提供。单个解压成员上限为 512 MiB，重名歧义、路径穿越及已有请求覆盖会被拒绝。会话目录不能包含输入文件，避免 Player 日志、报告、截图或提取副本覆盖源资源。工具不使用 UnityPy，也不转换资源内容。

默认每次创建 `apps/build/unity6-preview-sessions/<时间-随机值>/`，包含 `request.json`、提取副本，运行后还会有 `player.log`、`result.json` 和可选 `preview.png`。可用 `--output-dir` 指定新的目录；不加 `--player` 只生成请求。

## 请求协议

```json
{
  "schemaVersion": 1,
  "bundlePath": "D:/Samples/item.unity3d",
  "assetName": "p_sample",
  "dependencies": ["D:/Samples/shaders.unity3d"],
  "useFallbackMaterials": false,
  "screenshotPath": "D:/PreviewSession/preview.png",
  "reportPath": "D:/PreviewSession/result.json",
  "quitAfterCapture": false
}
```

通过 `--request <JSON路径>` 传入。JSON 相对路径以请求文件所在目录为基准，命令行路径以当前工作目录为基准；`--bundle`、`--asset`、`--dependency`、`--screenshot`、`--report`、`--fallback-materials`、`--quit-after-capture` 可覆盖或补充请求。`--quit-after-capture` 必须同时有 bundle 和 screenshot；截图完成退出 0，加载/截图失败退出 2。Player 启动请求无效时也退出 2，具体错误写入 Player 日志。

报告状态包括 `loading-dependency`、`loading-bundle`、`loading-assets`、`loaded`、`captured`、`error`。加载每阶段前写报告，便于异常退出后定位最后阶段；原生引擎崩溃仍应查看 Player 日志。`sourceMaterials` 保留包内原材质信息；`materials` 记录初始化后的输入 Shader、实际 `renderedShader`、`renderedSupported` 和模式。`activeShaders`、`materialMode` 记录强制后备开关下的实际状态。`compatibilityComponents`、`hairParametersApplied`、`materialWarnings` 记录 HS2 处理结果。`rendererCount` 包含空渲染器；`drawableRendererCount` 只计启用、活动且具有 Mesh 的渲染器。`modelBoundsCenter/Size` 按可绘制几何测量。`shader.isSupported` 为 true 不代表视觉效果正确。

## HS2 材质上下文

请求可增加 `hs2` 对象，准备脚本用 `--hs2-context <JSON文件>` 将对象原样写入请求。头发纹理和材质名称仅在主包及显式 dependencies 中查找；游戏的 `hair_shader_mat.unity3d` 需要自行列入依赖，不自动遍历游戏目录。服装可提供 `clothesCompositorPath`（游戏 `mm_base.unity3d` 的只读副本）和 `clothesTextures`（按渲染器组位置排列的 `mainTexture` / `maskTexture` 对）。缺省时服装保留原图。

```json
{
  "hairTexture": "hair_t",
  "hairShaderMaterial": "hair_dithering",
  "allowPrefabTextureFallback": false
}
```

头发使用 `hairTexture`、`hairShaderMaterial`（例如 `hair_dithering` 或 `hair_cutout`），以及可选 `hairColor`、`hairTopColor`、`hairUnderColor`、`hairSpecular`（`r/g/b/a` 对象）、`hairMetallic`、`hairSmoothness`。这些是预览输入，不是从人物卡读取的最终值。

`allowPrefabTextureFallback` 默认 false。显式 true 时，头发指定纹理不存在可以使用每个 prefab 材质绑定的 `_MainTex`，并记录警告。

材质复制助手位于 `Assets/ThirdParty/HS2Next/`，接收组件位于 `Assets/Compat/HS2Next/` 的默认 `Assembly-CSharp`。来源、CC0 许可和原始哈希见其 `NOTICE.md` / `upstream.json`。`scripts/import_hs2next.py` 只导入这些兼容文件和来源文档；不复制 Shader、游戏 DLL 或资源。

## 验证

已执行：

- 12 项 Python 测试：只读提取、输入/输出隔离、中文路径、重名歧义、大小限制、依赖检查及 HS2 上下文传递与类型校验。
- PowerShell 四个脚本语法检查。
- 8 项 C# 输入/输出路径检查：禁止截图或报告覆盖主包、依赖或彼此，并检查大小写和 `..` 路径别名；运行这些纯路径检查不会执行 Unity 引擎。
- Unity 6000.6.9f1 实际构建 Windows x64 Standalone Mono Player 和测试包；Player 验证 Built-in、Direct3D11、64 位、Standard 和 512×512 PNG。真实物品与 Electron 回归见应用文档。
- `validate-source.ps1` 仅运行请求路径保护检查，完整 Runtime 与 Shader 以真实 Unity 6 构建为准。
- 主应用 `npm run build` 通过（原有 Lottie eval 和大 chunk 提示保留）。

本机样例有服装 `moon_top`、头发 `moon_hair`、Studio `PS4 PRO / PS4`。样例和游戏资源仅在本机使用，不随源码分发。

构建包含自生成测试包的 Player，再运行：

```powershell
.\apps\tools\unity6-preview\smoke.ps1
.\apps\tools\unity6-preview\smoke-samples.ps1
```

`smoke.ps1` 启动隐藏的真实 D3D11 Player，验证 Built-in/x64、Standard、Renderer/三角形、512×512 PNG 和空渲染器取景。`smoke-samples.ps1 -SampleDirectory <准备的三类请求目录>` 分别运行原 Shader 与强制 Standard，共六组。每组检查报告、Shader、PNG 和源包哈希；头发请求有 HS2 上下文时还要求头发初始化确实执行。`summary.json` 的 `passed` 不表示与游戏画面一致。

源码检查可重复执行：

```powershell
python -m unittest discover -s apps/tools/unity6-preview/scripts -p 'test_*.py' -v
.\apps\tools\unity6-preview\validate-source.ps1 `
  -GameManagedDirectory 'E:\game\HoneySelect 2 DX - TSYMQ\HoneySelect2_Data\Managed'
```

## 兼容性边界

这是静态预览器，支持单个 prefab 与地图场景，不导入游戏程序集、不组装完整人物或执行动态骨骼。服装支持单通道默认染色，不复现多通道或花纹；头发仍支持显式参数。旧 Shader、受保护资源、缺失依赖和跨版本序列化仍可能不兼容，在独立工具中可尝试手动切到 Standard。原模型 Animator、内置 Camera 和 Light 在实例中禁用。

更换模型时销毁预览实例和临时材质，再释放主包和依赖；不调用全局 `AssetBundle.UnloadAllAssetBundles`。独立运行的会话文件可在 Player 关闭后删除；应用内临时会话自动清理。

## XRM 参考程序

已按用户提供的 `D:/desktop_app/XRM5/XrmUnityPreview.exe` 做只读静态检查。该程序使用 **Unity 2018.4.11f1 / Windows x64 / Built-in / IL2CPP**。元数据包含 zipmod 定向加载、命令/回执命名管道、聚焦、网格和截图线索；详细证据、协议线索与当前最小版的取舍见 [XRM 参考检查](../../docs/unity6-native-preview.md#xrm-参考检查2026-11-17)。这些静态结果不证明 Unity 6 的旧资源兼容性，也不代表本工程已经实现 XRM 管道协议。
