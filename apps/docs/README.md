# Star_Manager 文档索引

- [界面多语言 / Interface localization](frontend-ui/localization.md)：English / 简体中文切换、设置持久化、显示边界、词典维护与测试；修改界面语言或翻译时先查阅。

本文档是 `apps/docs/` 的统一入口。先按“快速入口”建立项目全貌，再根据任务进入对应专题。接口和任务列表以当前代码为准；文档中明确标注“后续”或“未接入”的内容不代表当前可用功能。

## 分级目录

`apps/docs/` 按以下层级组织。具体专题目录拥有自己的二级索引，专题文档不再需要记忆全部文件名：

1. [产品与项目总览](project-introduction.md) / [项目总览](project-overview.md)
2. [截图页面概览](page-overview-from-screenshots.md)：按截图顺序快速了解各个用户页面
3. [运行时架构图](runtime-architecture.html)（源规格：[runtime-architecture.json](runtime-architecture.json)）
4. [前端 UI 专题索引](frontend-ui/README.md)：应用外壳、页面布局和视觉规范；物品虚拟列表空白的 Vue memo/key 编译根因、可视区请求取消和空闲预取回归见该索引修复记录
5. [模组与资源专题索引](mod_manage/README.md)：数据库、角色卡解析、变更检测和异常诊断
6. [接口与运行时](backend-interface.md) / [缓存与运行时文件登记](runtime-cache-registry.md)
7. [集成、排障与发布](#集成和排障)：插件、AssetStudio、SB3UtilityScript、Unity3D 修复和 Windows 打包

推荐阅读路径：

```text
首次了解项目
  -> 项目介绍
  -> 项目总览
  -> 对应专题索引
  -> 具体实现文档

准备修改代码
  -> 项目总览
  -> 前后端接口 / 缓存登记
  -> 前端 UI 或模组与资源专题索引
  -> 相关页面、服务或排障文档
```

## 快速入口

服装 3D 预览默认正对正面，复位恢复该方向；主光与补光跟随相机，修复转到正面后偏暗。T020 衣服前后截图、真实 GPU 回归及更新目录包见 [服装视角与补光](unity6-native-preview.md#服装正面视角与随相机补光2026-11-18)。

地图工具中的 Unity SceneBundle 加载已修复，并新增“进入地图 / 查看全景”按钮；Cozy Room 1 的真实场景、室内画面与目录包验证见 [地图预览](unity6-native-preview.md#地图场景加载与室内视角2026-11-18)。

物品“工具”中的 3D 预览使用后台 Unity 6 / Built-in / D3D11，无需手填路径。女性服装和四类头发支持模特和单件查看。操作、材质和验证见 [Unity 6 应用内使用](unity6-native-preview.md#star-manager-内使用2026-11-18)及 [头发模特](unity6-native-preview.md#furuta-yuka-头发模特2026-11-20)。工作台 FBX 继续使用 Three.js。

Sakuraba 上衣使用原始 Kermo Shader 的验证见 [常驻 Built-in](unity6-native-preview.md#常驻-built-in2026-11-19)。旧管线试验保留为历史记录。

Unity 6 原生预览器的源码、构建、只读 zipmod 提取与验证边界，见 [Unity 6 原生预览器](unity6-native-preview.md)。保留 HS2Next 的最小兼容组件与材质复制逻辑，用于服装默认合成和头发初始化；不打包其 Shader。样例验证不等于与游戏画面完全一致。

服装预览在加载前转换宽高未按 4 对齐的 Windows BC7 贴图。Sakuraba ycyz 的崩溃复现、缓存更新与转换失败处理见 [BC7 预览修复](unity6-native-preview.md#sakuraba-ycyz-非对齐-bc7-预览修复2026-11-21)。

四类头发预览共用 MainAB / TexAB 贴图预检。DALI 24B 后发隐形的原因及验证见 [DALI 24B 后发修复](unity6-native-preview.md#大力-dali-24b-后发隐形修复2026-11-21)。

工作室物品缩略图建库提取与单物品详情“工具”中的 3D 截图补全，见[工作室缩略图](mod_manage/standard_mod_structure_record.md#单物品使用-3d-预览截图2026-11-17)；[总览工具入口已移除](frontend-ui/overview-layout.md#工作室物品缩略图补全2026-11-17)。

日志页面已移除，运行日志统一写入 `<runtime>/star-manager.log`，每次主实例启动覆盖旧文件；路径、来源与验证见[会话日志](frontend-ui/runtime-log-layout.md#日志页面移除与文件记录2026-11-14)。

启动流程的隔离 Electron 实测、插件 DLL 版本单次异步批量读取、独立初始化并发和服装卡零计数修正，见[启动流程优化](frontend-ui/runtime-log-layout.md#启动流程实测与优化2026-11-14)。

删除模组后返回物品列表偶发大量空白的原因、全库汇总与筛选分页计数边界及延迟回包回归见[物品列表空白修复](frontend-ui/main-layout.md#删除后返回物品列表偶发空白2026-11-14)。

导入外部模组改为按导入 GUID 和受影响资源定向索引，省去两次全库增量扫描与整个人物卡库枚举；版本/缓存边界、回归和隔离基准见[导入定向索引](mod_manage/mod_database_change_detection.md#外部模组导入定向索引2026-11-14)。

模组类型下拉筛选（普通/解码/着色器）、数据库组合条件及分页规则见[模组类型筛选](frontend-ui/main-layout.md#模组类型筛选2026-11-07)。

数据库内容版本与构建器版本不一致（含旧库无版本）时提示并强制全量重建，成功/失败与人物卡阶段的版本提交边界见[建库版本协议](mod_manage/mod_database_change_detection.md#数据库与构建器版本2026-11-07)。

构建器版本 2 将模组按 manifest 分为解码、着色器、普通三类并入库，详情读取数据库结果，见[模组类型入库](mod_manage/mod_database_design.md#模组类型入库2026-11-07构建器版本-2)和[详情展示](frontend-ui/main-layout.md#解码模组详情标记2026-11-07)。

模组补全多个文件显示相同百分比的根因、按 GUID 独立进度快照、批次汇总边界和回归见[补全独立进度修复](frontend-ui/character-cards-layout.md#模组补全独立进度修复2026-11-07)。

开始页启动插件因子目录变化误报“未安装”的修复、轻量文件清单索引、重复文件冲突和真实目录耗时见[启动插件检测](frontend-ui/start-layout.md#启动插件任意子目录检测修复2026-11-07)。

Windows NSIS 安装包、GitHub Releases 自动更新、安装目录下的 runtime 与手动旧版数据导入，见 [自动更新与发布](auto-updates.md)。当前 `package:win` 生成安装包，`package:dir` 保留目录包；历史打包记录中的 `dir` 默认目标已变更。不自动迁移旧 AppData 数据。

T091 短开衫的左右胸部权重、扣子与门襟、内外层灰黑块诊断和四骨修复见 [T091 胸部扣子蒙皮调整](t091-cardigan-chest-button-weights.md)；含层同步、法线传输、109 姿势检查、缺失 Boneframe 修正和 SB3Utility 验证，后续从 meshes0 转移权重、下方门襟尖角对称修正，以及锁定扣子附着核心的整条门襟局部四骨平滑。为外部模型产物，不是应用功能。

HS2 FavorHide 1.2.7 的服装/头发配套扩展（四类头发收藏、隐藏、筛选与侧栏；常驻金色收藏星标、悬停空心星星/隐藏操作），构建、安装、池化绑定与游戏验证边界见 [FavorHide 服装与头发扩展](favorhide-thumbnail-badges.md)。

模组浏览多选栏的七项任务互斥，提交后持续禁用全部任务按钮，完成处理后恢复；根因、异常恢复和回归见[主布局](frontend-ui/main-layout.md#模组浏览批量任务互斥2026-10-29)。

模组列表支持 Shift 区间选择，保留已有勾选并可从普通模式自动进入多选；见[主布局](frontend-ui/main-layout.md#模组列表-shift-区间选择2026-10-29)。

模组浏览的“关联 / 诊断”和物品浏览的“工具”页签在 MOD / ITEM 切换后保持，各自独立记忆；见[主布局](frontend-ui/main-layout.md#模组与物品浏览保留详情页签2026-10-29)。

模组列表选中背景改为整行连续浅色表面；长 GUID 被限制在列内，修复横向滚动后高亮提前结束。单选/多选及 18 组滚动回归见[主布局](frontend-ui/main-layout.md#模组列表选中行连续背景修复2026-10-29)。

模组详情“关联”卡片的长分类/路径文字已限制在文字列内并显示省略号，悬停可查看完整内容；见[主布局](frontend-ui/main-layout.md#模组详情关联卡片文字溢出修复2026-10-29)。

角色装配面板的等待连接动画已替换为用户提供的猫咪 Lottie；资源、尺寸与验证边界见[主布局](frontend-ui/main-layout.md#装配面板等待连接动画替换2026-10-28)。

物品类别顶栏的“全部”和其余类别使用等宽轨道，两端留白一致；见[主布局](frontend-ui/main-layout.md#物品类别栏左右留白一致2026-10-28)。

设置侧栏“设置”标题下的白色分隔线已移除，见[设置页布局](frontend-ui/settings-layout.md#移除设置侧栏标题分隔线2026-10-28)。

界面字体在“设置 → 个性化”仅提供默认 `Microsoft YaHei UI`，可另外导入 TTF/OTF/WOFF/WOFF2；点击“应用字体”才切换程序字体并保存。选项精简、旧配置保留及验证边界见[设置页布局](frontend-ui/settings-layout.md#可选字体仅保留默认字体2026-10-28)。

应用壁纸与开始页封面统一位于“设置 → 个性化”，可独立选择、预览和恢复默认；布局合并及验证边界见[设置页布局](frontend-ui/settings-layout.md#壁纸与封面合并为个性化2026-10-28)。

模组管理的 MOD / ITEM SVG 按钮位于左侧“模组”导航项右侧，与卡片类型按钮组居中对齐，分别进入模组浏览和物品浏览，无障碍名称保留 `mods` / `items`；迁移、图标替换与布局验证见[主布局](frontend-ui/main-layout.md#模组浏览模式切换移入侧栏2026-10-28)。

物品筛选行上方留白为 9px（追加 5px）、下方为 4px，控件仍高 32px、横向间隔仍为 6px；见[主布局](frontend-ui/main-layout.md#物品筛选行上下留白收紧2026-10-28)。

物品筛选行两侧与下方缩略图边缘对齐，右侧随实际滚动条占位调整；见[主布局](frontend-ui/main-layout.md#物品筛选行对齐缩略图边界2026-10-28)。

物品浏览当前仅保留紧凑缩略图网格，顶部“表格 / 紧凑”切换已移除，旧表格偏好不再生效；当前规则和验证见[主布局](frontend-ui/main-layout.md#物品浏览仅保留紧凑模式2026-10-28)。此前视图切换与表格样式描述属于历史记录。

物品浏览的“装配模式”入口位于右侧详情标题栏右上角，开关后仍保留在该处；位置、状态和验证见[主布局](frontend-ui/main-layout.md#装配模式按钮移入详情标题栏2026-10-28)。

装配模式顶部角色上下文与右侧状态容器保持等高，上下边缘对齐；根因、方案与验证边界见[主布局](frontend-ui/main-layout.md#装配模式顶部容器等高2026-10-28)。

普通物品与装配模式共用顶部占位和工作区间距，切换时物品列表及详情容器的位置、高度保持不变；见[主布局](frontend-ui/main-layout.md#装配模式切换保持列表和详情高度2026-10-28)。

物品浏览标题栏隐藏 zipmod、warnings、errors、占用空间和 items 统计标签，模组浏览保持原样；见[主布局](frontend-ui/main-layout.md#物品浏览隐藏模组统计标签2026-10-28)。

模组浏览五个统计标签上下留白一致，响应式布局测量见[主布局](frontend-ui/main-layout.md#模组统计标签上下留白一致2026-10-28)。

物品浏览不再渲染空工作区标题栏，筛选工具栏紧接顶部类别栏；见[主布局](frontend-ui/main-layout.md#移除物品浏览空标题栏2026-10-28)。

物品浏览筛选行统一使用应用字体、12px 和常规字重；见[主布局](frontend-ui/main-layout.md#物品筛选行字体统一2026-10-28)。

物品浏览五个筛选控件统一使用 6px 间距；见[主布局](frontend-ui/main-layout.md#物品筛选控件等间距2026-10-28)。

| 你想了解什么 | 先读 | 内容 |
| --- | --- | --- |
| 模组 Unity3D 解密与修复 | [项目内 skill](../skills/mod-unity3d-decryption/SKILL.md) | 按已验证 profile 诊断、恢复和验证受保护 Unity3D 资源 |
| 这个项目是什么、用户怎么开始用 | [项目介绍](project-introduction.md) | 产品定位、页面导览、首次使用流程、数据边界和当前限制 |
| 想按截图快速了解每个页面 | [截图页面概览](page-overview-from-screenshots.md) | 根据 9 张页面截图，按时间顺序说明页面外观、入口和粗略用途 |
| 项目整体结构和当前边界 | [项目总览](project-overview.md) | 产品范围、运行链路、目录职责、数据模型、工作流和开发规则 |
| 运行时组件、主路径和信任边界 | [运行时架构图](runtime-architecture.html) | Electron/Vue/Python/SQLite 主链路、HS2 与资源工具外部边界；源规格见 [runtime-architecture.json](runtime-architecture.json) |
| HS2 游戏实际启动链和日志 | [HS2 启动流程分析](hs2-startup-flow.md) | 真实 BepInEx/Sideloader 启动日志、REA 静态证据、zipmod 加载计数和异常优先级 |
| 前后端怎么通信 | [前后端接口](backend-interface.md) | Electron preload、HTTP 路由、任务协议、请求字段和单项/批量边界 |
| 前端页面怎么组织 | [前端 UI 专题索引](frontend-ui/README.md) | 页面索引、应用外壳、实现基线和视觉假设 |
| 应用缓存和运行时文件在哪里 | [缓存与运行时文件登记](runtime-cache-registry.md) | 后端缓存、SQLite 索引、前端缓存、回收站、临时与派生运行时文件、清理边界和开发缓存；详细缩略图 profiling 固定覆写最近一次记录 |
| 删除的卡片和模组在哪里 | [回收站](trash-recycle-bin.md) | runtime/trash 目录结构、恢复、单条/批量永久删除自定义确认、确认弹窗文字对比度、测试残留隔离和索引恢复行为 |
| 如何运行、构建和打包 | [Windows 打包指南](packaging-windows.md) | 开发命令、插件 Release 产物同步、PyInstaller、electron-builder、产物检查和运行时后端选择 |
| Electron 启动与后端退出 | [Electron 进程生命周期](electron-process-lifecycle.md) | 单实例锁、Windows 后端进程树清理、退出等待和异常退出边界 |
| Electron 启动与后端退出 | [Electron 进程生命周期](electron-process-lifecycle.md) | 单实例锁、Windows 后端进程树清理、退出等待和异常退出边界 |

## 按功能查找

### 前端页面

| 页面/主题 | 文档 | 当前实现重点 |
| --- | --- | --- |
| 前端架构 | [前端 UI 架构](frontend-ui/frontend-ui-architecture.md) | 页面清单、实现基线和整体产品假设 |
| 应用外壳 | [主布局](frontend-ui/main-layout.md) | 全局导航、页面缓存/完整高度与虚拟列表重新激活修复、顶部目录状态、按实测耗时加权的数据库任务进度、数据库重建和共享上下文 |
| 开始游戏 | [开始页布局](frontend-ui/start-layout.md) | 三个一级容器移除外部边框；HS2 目录选择、后端就绪竞态恢复、目录校验任务、三种启动入口、固定与自定义目录快捷入口、六个固定插件开关和两个特殊设置；读写 `UserData/setup.xml`、备份、启动框架检测、四个 Star Manager DLL 的版本检查与不一致替换，以及缩略图插件数据库路径配置同步 |
| 总览 | [总览页布局](frontend-ui/overview-layout.md) | 四个一级容器移除外部边框；资源摘要、实用工具（含默认从当前游戏 `mods/` 目录递归将 `.zipmod` 转为 ZIP_STORED、将 zipmod 整理到 `mods/StandardEditionAuthor/<作者>/`）、整理全部模组确认弹窗移除细则列表、最近任务、本地成就 |
| 卡片管理 | [角色卡库布局](frontend-ui/character-cards-layout.md) | 卡片管理页隐藏全局顶部栏并回收其布局高度；人物卡标题栏的“当前目录 / 人物卡库”切换可在直属目录与递归全库之间切换，人物卡库模式隐藏目录树并一次读取完整轻量列表，继续使用虚拟网格和详情侧栏；通过互斥 SVG 按钮切换人物卡、网站卡片、服装卡、场景卡子界面，其中四类卡片按钮使用资源目录图标；人物卡浏览器标题栏刷新按钮和普通卡名称铭牌使用透明玻璃样式，服装卡和场景卡浏览器容器、目录数据胶囊及目录选中行移除高光边框，收藏卡使用暖色不透明铭牌；外部导入的人物卡归档到 `female/imported`；人物卡、服装卡和场景卡浏览器均采用宽窗口最多五列、缩小窗口优先四列的响应式虚拟网格，服装卡不显示额外搜索工具栏并复用人物卡的底部名称条和“目录/详情”tab；场景卡复用服装卡的目录、分页、虚拟网格和详情链路，预览比例为 `320:180`，关联页支持远端模组候选查询和安全安装；三类卡片依赖统一支持物品级匹配、模组级降级、模组未安装可补全/不可补全，以及“模组存在，物品缺失”特殊状态；人物卡、服装卡和场景卡详情及关联页签控件统一为连续玻璃样式，工具页签四个工具卡移除图标并保留文字与操作按钮，底部增加可恢复的单卡删除工具，包含目录树、详情、依赖、标签、收藏、批量操作和导出 |
| 网站人物卡与场景卡 | [角色卡库布局](frontend-ui/character-cards-layout.md) | BepisDB `aishoujo` / `aiscenes` 切换、列表分页与缩略图懒加载、场景卡四列网格、悬浮信息、单卡原始 PNG 另存为及缓存边界 |
| 收藏视觉 | [人物卡收藏视觉状态](frontend-ui/character-card-favorite-effects.md) | 收藏主题、铭牌、边框、名字溢出和设置持久化 |
| 模组管理 | [Zipmod 库布局](frontend-ui/zipmod-library-layout.md) | 物品/模组浏览、模组列表吸顶表头使用半透明模糊遮罩以避免底层文字穿透重叠并保留页面背景透光感、标题栏数据汇总标签靠右对齐并移除外圈边框、移除模组浏览底部分隔线并将与筛选工具栏间距调整为 8px、模组浏览页签下移 8px、模组筛选工具栏控件统一缩小、物品浏览工作区顶部空白收紧为 8px、物品浏览搜索/作者/来源/状态/依赖控件统一缩小、物品浏览窄窗口标题栏移除底部空白、底部间隔线并继续压缩上下间距，三个标题栏控件下移、装配模式顶部栏及子控件使用透明玻璃样式并移除角色编辑器场景的重复说明文字和顶部玻璃控件高亮边框、模组批量操作图标按钮及外层容器移除高亮边框、缩小尺寸、统一图标左右留白并保留状态反馈、模组列表正文 12px 字号与 42px 行高、私有模组仅以锁图标区分（不改变文字颜色或增加侧线）、模组名称列固定宽度并对超长名称省略、版本与物品数列收窄、模组和物品列表状态标签尺寸收紧并移除边框、物品浏览 256 条分页与虚拟渲染、轻模糊玻璃化物品列表/预览图与详情面板、表格视图隐藏游戏本体来源徽标、多选操作栏与批量按钮玻璃化、批量修改作者性能优化记录、批量删除确认内容及影响范围文字和确认按钮简化、智能清理确认影响范围文字及确认按钮简化、Manifest 编辑作者联想控件、增强表头磨砂层及列边界亮线处理、Kind 分类玻璃控件过渡、全部 Kind 与视图切换统一背景、全部 Kind 下方的等尺寸无图标物品视图切换、筛选图标、分页、列表滚动位置保持、装配模式顶部角色选择器、诊断、模型预览、详情文件名定位、右键服饰/头发/面部/身体/饰品换装、对不支持换装 Kind 隐藏换装入口和安全维护；模组关联跳转物品浏览时清除作者筛选并取消旧请求 |
| 插件管理 | [插件管理布局](frontend-ui/plugins-layout.md) | BepInEx DLL 扫描、元数据、依赖、缓存、诊断和 `.dl_` 启停 |
| 工作台 | [工作台](frontend-ui/workbench-layout.md) | 模组工程、CSV 物品、Unity3D 模板选择、MainData 预处理、资源写入，以及将打包 zipmod 输出到 `mods/Package/<作者>/`；Sims 4 Package → FBX 自动逐 UV 重建并校验切线/副切线（需 Blender） |
| 运行日志与启动诊断 | [会话日志](frontend-ui/runtime-log-layout.md) | 无独立页面；`runtime/star-manager.log` 每次启动覆盖，统一记录主进程、renderer、任务消息及 Python 输出，保留首屏诊断 |
| 设置 | [设置页布局](frontend-ui/settings-layout.md) | 启动页面、启动检查、数据库建库线程数、应用壁纸（内置 MP4 默认视频、图片/MP4 自定义、声音开关、MP4 Range 分段读取与循环错误重试）、成就、导出目录、便携包和 Blender 路径 |
| 视觉规范 | [UI 风格规范](frontend-ui/ui-style.md) | 颜色、控件、卡片、自定义弹窗与遮罩、界面文字极简原则、风险状态和响应式原则 |

模组管理的多选工具栏包含批量重压缩未压缩 Unity3D；具体阈值、跳过规则和任务协议见 [Zipmod 库布局](frontend-ui/zipmod-library-layout.md) 与 [前端后端接口](backend-interface.md)。

多选工具栏的七个图标通过重绘 SVG 轮廓统一视觉大小与圆角线条，取消各图标独立横向拉伸；规则和预览验证见 [Zipmod 库布局](frontend-ui/zipmod-library-layout.md#多选工具栏图标轮廓统一2026-10-22)。

### 后端和数据

模组浏览顶栏提供资源管理器式排序下拉菜单，可选名称、修改日期、作者及更多字段，并单独切换递增/递减；排序在后端分页查询前应用。具体参数和值见[前后端接口](backend-interface.md)的 `/mods/zipmods`。

模组排序菜单的标题栏层级高于筛选栏和表格，且允许向下溢出，保证展开菜单内容不会被后续工作区覆盖；排序按钮位于标题栏最左侧，统计标签靠右，见[主布局](frontend-ui/main-layout.md#模组排序控件移到左侧2026-10-28)。

模组建库后会按 GUID 与已有云端索引比对并标记“公开 / 私有”，包括本地文件无变化的增量建库；索引不可用时保留旧值。模组详情保留该标记，列表的独立“公开性”列已移除；私有行只在名称左侧显示小锁图标，正文保持黑色。公开性数据规则见[模组数据库设计](mod_manage/mod_database_design.md)。

作者实际填写为 `未知作者` 或 `位置作者` 等非空值时不产生作者警告；接口通过 `author_missing` 区分真实空作者与显示兜底文字。修复背景和适用边界见[Zipmod 库布局](frontend-ui/zipmod-library-layout.md)的“非空作者误报修复”记录。

- 普通物品浏览顶部 Kind 分类筛选栏高度为 `72px`，保留“全部 Kind”和分类按钮，物品视图固定为紧凑模式；模组管理标题栏显示所有非 stale zipmod 的总占用空间，且总空间标签位于错误数量之后、物品数标签之前；`/mods/database` 通过 `zipmod_total_bytes` 提供该汇总值。物品浏览的模组关联连续跳转会隔离目标 `zipmod_id`、分页和过期请求，避免第二次跳转沿用第一次的状态。

- 物品浏览搜索栏在有搜索文字时显示 SVG“×”清除按钮；点击只清空名称/GUID 搜索并立即刷新，作者、来源、状态和依赖筛选保持不变。

人物卡库无标签浏览现在一次返回完整的轻量 SQLite 列表；普通目录仍按 96 张分页，详情和缩略图保持按需加载。切回当前目录时右侧侧栏会恢复为目录树。详见[角色卡库布局](frontend-ui/character-cards-layout.md)中的相关记录。

人物卡库标签切换复用已加载的全库行，不重新请求列表；工具栏还提供仅全库可见的性别下拉筛选。场景卡详情提供“详情 / 关联 / 工具”页签，人物卡提取入口位于工具页签。根因、回归验证与首次加载/冷预览边界也记录在上述布局文档。

窄窗口下人物卡工具栏的批量操作行与筛选行统一右对齐，宽窗口布局不变。

清除标签或键盘删空后会立即展开完整标签库，关闭和选中行为保持不变；验证记录见同一布局文档。

| 主题 | 文档 | 适用场景 |
| --- | --- | --- |
| 模组数据库 | [模组数据库设计](mod_manage/mod_database_design.md) | SQLite 表、字段、状态、Unity3D 压缩方式检测和未压缩依赖警告、扫描和查询边界 |
| 建库性能基准 | [模组数据库建库性能基准](mod_manage/mod_database_build_benchmark.md) / [原版资源索引建库性能基准](mod_manage/builtin_resource_build_benchmark.md) / [数据库变动检测](mod_manage/mod_database_change_detection.md) | 分别记录 zipmod 与游戏本体原版资源的建库耗时、阶段拆分和优化建议 |
| 离线转换器性能 | [离线转换器阶段计时](mod_manage/offline_converter_performance.md) | 记录 HS2 离线转换源码的阶段计时字段、冻结 Reader 边界和验证要求 |
| 单物品缩略图重建耗时 | [缩略图重建抽样基准](mod_manage/item_thumbnail_rebuild_benchmark.md) | 从现有物品缩略图导出并写回隔离副本，拆分归档重写与全模组重扫耗时，记录优化方案 |
| 批量 Unity3D 重压缩 | [隔离实测与优化方案](mod_manage/bulk_unity3d_repack_benchmark.md) | 10 个真实模组副本的 LZMA 阶段拆分、128 KiB 字典、有界块并行接入、完整任务耗时/内存验证、P0 可靠性协议、GitHub 编码候选和 AOCL 单线程＋外层并行隔离 A/B |
| 游戏原版资源索引 | [原版资源索引](mod_manage/builtin_resource_index.md) | 原版 `ChaListData` 列表、`builtin_items`、缩略图和 Coordinate 匹配 |
| 增量建库 | [数据库变动检测](mod_manage/mod_database_change_detection.md) | 新增/移除/修改、重复 GUID、stale 和角色卡依赖重连 |
| 角色卡二进制 | [角色卡解析说明](mod_manage/character_card_parsing.md) | PNG 尾部、MessagePack、UniversalAutoResolver、人物参数和坐标卡导出 |
| 人物卡重复清理 | [人物卡服装依赖重复清理](mod_manage/character_card_duplicate_cleanup.md) | 服装依赖归一化、重复度计算、阈值筛选和回收站清理边界 |
| 服装卡样本解析 | [服装卡样本解析报告](mod_manage/clothes_card_sample_analysis.md) | 用户提供的 AIS_Clothes 样本结构、Coordinate 部件、UAR 依赖和 KKEx 插件摘要 |
| Studio 场景卡解析 | [Studio 场景卡解析说明](mod_manage/scene_card_parsing.md) | StudioNEOV2 场景数据、地图/物品/图案依赖、本地数据库匹配（含 Studio 物品）、远端候选查询和详情关联展示 |
| 模组异常 | [模组异常分类](mod_manage/mod_exception_catalog.md) | 诊断类型、未压缩 Unity3D 警告、触发条件和当前修复入口 |
| 标准模组结构 | [标准模组结构记录](mod_manage/standard_mod_structure_record.md) | manifest、角色/Studio CSV（递归子目录、作者工具和日语原生表头兼容）、Unity3D 引用、缩略图来源和外部 `.zip` 归一化 |
| Studio 模组样本解析 | [Hooh ammunition_go.zipmod 结构解析](mod_manage/hooh_ammunition_go_zipmod_analysis.md) | Studio `ItemCategory` / `ItemList`、AssetBundle prefab 映射和当前扫描边界 |
| Studio 姿势转 zipmod | [Studio 女性姿势转换](mod_manage/pose_zipmod_conversion.md) | `.dat` 女性姿势、Kind=501 CSV、Animator/AnimationClip 模板、骨骼路径映射和验证边界 |
| KK Animations ForMaker 补全 | [KK Animations ForMaker 注册补全](mod_manage/kk_animations_formaker_completion.md) | 从完整动画包读取全部 Studio 动画并注册到 Kind=501 姿势列表 |
| 单个服饰 Unity3D 修复 | [`[cth]kaidongsiwa` AABB 修复](mod_manage/cth_kaidongsiwa_aabb_repair.md) | `SkinnedMeshRenderer` 包围盒修复、旁置 zipmod 和验证边界 |
| Unity3D LZ4 重打包样本 | [`[xu]_[Mac]hcxz` LZ4 重打包记录](mod_manage/unity3d_lz4_repack_xu_mac_hcxz.md) | UnityFS 外层 block compression 判定、LZ4 重打包、xu/Alice/LS 变长及叠加重复尾部的应用 LZMA 兼容、拒绝边界与真实副本验证 |

### 集成和排障

- [T057 服装蒙皮权重调整](t057-clothing-skin-weight-adjustment.md)：Blender 5.2 双骨架统一、身体表面权重转移、接缝同步、静止间隙微调及首轮 52 组验证；V2 胸腹权重连续化、136 个姿势/缩放样本、85 帧检查时间线和最多 16 骨影响的导入兼容边界。排查衣服缩放穿模或接缝开裂时查阅，产物为外部 FBX/Blend，不是新增应用功能。

| 主题 | 文档 | 适用场景 |
| --- | --- | --- |
| 人物卡元数据插件 | [Card metadata 插件](card-metadata-plugin.md) | `KKEx` 注册数据、游戏保存覆盖规则、编译和安装 |
| 游戏物品运行时探针 | [游戏物品运行时探针](game-item-probe.md) | `ChaListControl`、UniversalAutoResolver、localSlot、头发/面部/身体栏位与 zipmod/CSV 物品映射；完整目录扫描阶段耗时日志；缩略图插件自动安装及数据库路径同步；独立缩略图插件0.3.2的WIC后台解码、GDI+崩溃修复、Update/绑定耗时与重复解码统计、可见结果优先上传、容量LRU淘汰、原生回退冷却和bundle读取复用；目标Mono验证、RGBA上传、ZIP解压及Unity异步回退边界；循环列表、UI对象池与缩略图依赖；点击服装后的同步prefab、骨骼、遮罩及材质合成 |
| 人物卡读取到游戏 | [人物卡选择性读取](game-card-loading.md) | 角色制作器选择性读取，以及 H 场景完整读取后的角色控制器重绑定；H 场景整卡流程使用 120 秒专用超时 |
| 独立人物卡读取审计探针 | [独立人物卡读取审计探针](character-card-read-probe.md) | 监听原生卡片读取、Harmony 插件介入、角色骨骼、Renderer、材质和贴图元数据 |
| 人物卡目录缓存插件 | [人物卡目录缓存插件](character-card-directory-cache.md) | 用 SQLite 轻量字段和预生成预览替代目录阶段的完整 `LoadCharaFile`，严格签名校验后回退原生流程，点击卡片仍走原生加载 |
| HS2 启动流程 | [HS2 启动流程分析](hs2-startup-flow.md) | `HoneySelect2.exe`、Doorstop、BepInEx Preloader、Chainloader、Sideloader 的启动顺序和真实日志异常 |
| SB3UtilityScript | [SB3UtilityScript 调用说明](sb3utility-script.md) | Unity3D 脚本调用、MainData/GameObject 修改、保存验证和 GUI 脚本兼容性 |
| Sims 4 FBX 灰黑块 | [FBX 灰黑块修复记录](sims4-fbx-gray-black-artifact-repair.md) | FBX 源模型切线/法线诊断、MikkTSpace 修复和验证边界 |
| Unity3D 修复记录 | [Unity3D 解密与修复](unity3d-decryption-notes.md) / [LS PT 保护层诊断](mod_manage/ls-pt-protected-unity3d.md) | UnityFS 异常、NB 固定 529 字节前缀保护、二次保护、已知明文/无原件恢复、57 字节包裹与内嵌资源流、LS `PT0000480846` 封装、wen 目标 profile、B002 三张流式纹理内嵌及 `.resS` 移除、对象关系和游戏运行时验证 |
| AssetStudio helper | [AssetStudio helper](assetstudio-helper.md) | C# 子进程协议和未来 Unity 资源集成 |
| Windows 打包 | [Windows 打包指南](packaging-windows.md) | 发布目录、后端 exe、依赖检查和已知警告 |

## 按任务查找

| 任务 | 需要同时阅读 |
| --- | --- |
| 增加或修改 HTTP 路由/任务 | [前后端接口](backend-interface.md) + [项目总览](project-overview.md) |
| 修改物品浏览筛选图标、右键换装、面部/身体栏位或装配模式 | [Zipmod 库布局](frontend-ui/zipmod-library-layout.md) + [游戏物品运行时探针](game-item-probe.md) + [前后端接口](backend-interface.md) |
| 修改模组扫描、状态或增量重建 | [模组数据库设计](mod_manage/mod_database_design.md) + [数据库变动检测](mod_manage/mod_database_change_detection.md) |
| 将 Studio 女性姿势转换为 zipmod | [Studio 女性姿势转换](mod_manage/pose_zipmod_conversion.md) + [标准模组结构记录](mod_manage/standard_mod_structure_record.md) |
| 补全 KK Animations 的 ForMaker 注册 | [KK Animations ForMaker 注册补全](mod_manage/kk_animations_formaker_completion.md) + [标准模组结构记录](mod_manage/standard_mod_structure_record.md) |
| 修改角色卡解析、依赖或导出 | [角色卡解析说明](mod_manage/character_card_parsing.md) + [角色卡库布局](frontend-ui/character-cards-layout.md) |
| 增加人物卡到游戏的选择性读取或 H 场景读取 | [人物卡选择性读取](game-card-loading.md) + [角色卡库布局](frontend-ui/character-cards-layout.md) + [前后端接口](backend-interface.md) |
| 调查游戏如何读取人物卡或哪个插件介入 | [独立人物卡读取审计探针](character-card-read-probe.md) + [角色卡解析说明](mod_manage/character_card_parsing.md) |
| 解析服装卡样本或扩展服装卡浏览 | [服装卡样本解析报告](mod_manage/clothes_card_sample_analysis.md) + [角色卡解析说明](mod_manage/character_card_parsing.md) |
| 修改收藏、评分或标签 | [Card metadata 插件](card-metadata-plugin.md) + [人物卡收藏视觉状态](frontend-ui/character-card-favorite-effects.md) |
| 修改工作台工程、CSV、Unity3D 模板或资源写入 | [工作台](frontend-ui/workbench-layout.md) + [前后端接口](backend-interface.md) |
| 编写或排查 SB3UtilityScript | [SB3UtilityScript 调用说明](sb3utility-script.md) + [工作台](frontend-ui/workbench-layout.md) |
| 诊断或修复 Sims 4 FBX 灰黑块/黑三角 | [FBX 灰黑块修复记录](sims4-fbx-gray-black-artifact-repair.md) + [Unity3D 解密与修复](unity3d-decryption-notes.md) |
| 修改 Sims 4 / Unity3D 资源提取或修复流程 | [工作台](frontend-ui/workbench-layout.md) + [Unity3D 解密与修复](unity3d-decryption-notes.md) |
| 对照修复 Unity3D 服装/鞋类对象换色 | [Unity3D 解密与修复](unity3d-decryption-notes.md) + [工作台](frontend-ui/workbench-layout.md) |
| 将未压缩 UnityFS 重打包为 LZ4 | [`[xu]_[Mac]hcxz` LZ4 重打包记录](mod_manage/unity3d_lz4_repack_xu_mac_hcxz.md) + [标准模组结构记录](mod_manage/standard_mod_structure_record.md) |
| 修改页面结构或样式 | [前端 UI 专题索引](frontend-ui/README.md) + 对应页面文档 + [UI 风格规范](frontend-ui/ui-style.md) |
| 修改缓存路径、失效条件或清理逻辑 | [缓存与运行时文件登记](runtime-cache-registry.md) + 对应功能文档 |
| 修改删除、恢复或永久删除行为 | [回收站](trash-recycle-bin.md) + [前后端接口](backend-interface.md) |
| 生成 Windows 发行目录 | [Windows 打包指南](packaging-windows.md) |

## 文档维护规则

- 面向新用户的产品行为、页面职责和当前限制优先维护在[项目介绍](project-introduction.md)；面向开发者的架构、接口和数据细节维护在对应专题文档中。
- 新增文档时先更新本索引，再在根目录 `AGENTS.md` 的项目文档清单中补充入口。
- 文档描述“当前实现”时，应能在 `apps/backend/app/server.py`、`apps/backend/app/bridge.py`、`apps/src/` 或 `apps/electron/` 找到对应代码；规划内容单独标为“后续/未接入”。
- HTTP 路由、任务类型和 payload 的详细契约只维护在 [前后端接口](backend-interface.md)；其他专题只保留与页面或业务相关的摘要，避免出现多份互相矛盾的清单。
- `apps/backend/runtime/`、`apps/dist/`、`apps/build/`、`apps/release/` 和提取结果目录属于运行时或构建产物，不作为维护文档入口。

## 辅助 README

作者下拉中真实“未知作者”与空作者“未填写作者”的区分、问题根因及验证边界，见 [Zipmod 库布局](frontend-ui/zipmod-library-layout.md#作者筛选重名修复2026-10-20)；独立查询条件见[接口契约](backend-interface.md)。

人物卡浏览器目录树和列表加载的当前实现、分段耗时字段与性能边界见[角色卡库布局](frontend-ui/character-cards-layout.md)中的“人物卡目录树与列表加载现状”。

- [应用 README](../README.md)：从 `apps/` 目录运行项目时的快速说明。
- [Card metadata plugin README](../tools/star-manager-card-metadata-plugin/README.md)：插件验证、编译和安装命令。
- [AssetStudio helper README](../tools/assetstudio-helper/README.md)：C# helper 的命令行示例和 JSON 输出约定。
