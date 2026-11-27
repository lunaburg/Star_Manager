# 模组与资源文档索引

这里集中维护 zipmod、模组物品、角色卡依赖和 Unity3D 资源诊断相关的后端数据规则。页面布局请先看[前端 UI 专题索引](../frontend-ui/README.md)；HTTP 路由和任务 payload 只以[前后端接口](../backend-interface.md)为准。

- 上级索引：[文档总索引](../README.md)
- 开发总览：[项目总览](../project-overview.md)
- 缓存边界：[缓存与运行时文件登记](../runtime-cache-registry.md)
- 游戏缩略图缓存插件：[格式兼容、后台解码与0.3.0验证](../game-item-probe.md#2026-10-20缩略图缓存格式与后台解码修复-030)

## 阅读路径

工作室物品建库提取 PNG、离线图片包扫描 API、单物品 3D 截图写回、命名/冲突/缓存及隔离验证，见[工作室缩略图](standard_mod_structure_record.md#工作室缩略图提取与补全2026-11-17)和[3D 截图](standard_mod_structure_record.md#单物品使用-3d-预览截图2026-11-17)。

外部模组导入不再触发全库建库；只更新导入 GUID、受影响资源消费者和人物卡依赖，见[导入定向索引](mod_database_change_detection.md#外部模组导入定向索引2026-11-14)。

构建器版本 2 按 manifest 将模组分为解码、着色器、普通三类并持久化，含双类型、类型筛选分页与增量/重复缓存边界，见[模组类型入库](mod_database_design.md#模组类型入库2026-11-07构建器版本-2)。

数据库内容版本与构建器版本不一致时强制全量重建；版本号维护、旧库处理和失败重试见[建库版本协议](mod_database_change_detection.md#数据库与构建器版本2026-11-07)。

### 1. 先了解数据库和文件结构

| 文档 | 解决的问题 |
| --- | --- |
| [模组数据库设计](mod_database_design.md) | SQLite 表、字段、关系、Unity3D 压缩方式检测（含未压缩依赖警告）、状态和查询边界；物品浏览当前以 256 条批次增量加载 |
| [模组数据库建库性能基准](mod_database_build_benchmark.md) | 现有数据库 100 个 zipmod 的建库耗时、ZIP 读取/解压与 Unity3D 缩略图阶段拆分和优化建议 |
| [离线转换器阶段计时](offline_converter_performance.md) | HS2 离线转换器的源码阶段计时字段、冻结 Reader 发布边界和验证要求 |
| [原版资源索引建库性能基准](builtin_resource_build_benchmark.md) | 实际 HS2 目录的 ChaListData、MapInfo/HPoint 和原版缩略图建库耗时、阶段拆分和优化建议 |
| [单物品缩略图重建抽样基准](item_thumbnail_rebuild_benchmark.md) | 30 个数据库物品的原图导出与写回计时、归档重写/重扫拆分及优化建议 |
| [批量 Unity3D 重压缩实测](bulk_unity3d_repack_benchmark.md) | 10 个真实模组副本的阶段耗时、128 KiB 字典与有界块并行接入、完整任务耗时/内存验证、P0 可靠性协议、GitHub 编码候选和 AOCL 单线程＋外层并行隔离 A/B |
| [游戏原版资源索引](builtin_resource_index.md) | `characustom/*.unity3d` 中的 ChaListData、MapInfo H 点地图、原版物品表、缩略图和服装卡匹配 |
| [标准模组结构记录](standard_mod_structure_record.md) | `manifest.xml`、角色/Studio CSV（递归子目录、作者工具和日语原生表头兼容）、Unity3D 引用、缩略图来源和外部 `.zip` 归一化 |
| [Hooh ammunition_go.zipmod 结构解析](hooh_ammunition_go_zipmod_analysis.md) | 一个标准 Studio 自定义物品模组样本的目录、ItemCategory/ItemList、AssetBundle 对象和当前扫描边界 |
| [Studio 女性姿势转换](pose_zipmod_conversion.md) | Studio `.dat` 姿势到 `Kind=501` zipmod 的 CSV、Animator/AnimationClip、骨骼映射和验证边界 |
| [KK Animations ForMaker 注册补全](kk_animations_formaker_completion.md) | 完整 KK Animations 动画包与 ForMaker 姿势列表补丁的结构关系和全量注册结果 |
| [`[cth]kaidongsiwa` AABB 修复](cth_kaidongsiwa_aabb_repair.md) | 服饰 Unity3D `SkinnedMeshRenderer` 包围盒异常、旁置修复和静态验证结果 |
| [`[xu]_[Mac]hcxz` LZ4 重打包记录](unity3d_lz4_repack_xu_mac_hcxz.md) | UnityFS 未压缩判定、LZ4 重打包、xu/Alice/LS 变长及叠加重复尾部的应用 LZMA 兼容、拒绝边界与真实副本验证 |
| [LS `PT0000480846` Unity3D 保护层诊断](ls-pt-protected-unity3d.md) | LS 作者自定义 PT 封装的识别、同作者对照和当前恢复边界 |

### 2. 再了解变更和异常

| 文档 | 解决的问题 |
| --- | --- |
| [数据库变动检测](mod_database_change_detection.md) | 新增、移除、修改、重复 GUID、manifest/物品建库线程数、stale 和依赖重连 |
| [模组异常分类](mod_exception_catalog.md) | 异常类型（含未压缩 Unity3D 警告）、触发条件、UI 标题和当前修复入口（含批量重压缩） |

### 3. 需要处理角色卡时阅读解析细节

| 文档 | 解决的问题 |
| --- | --- |
| [角色卡解析说明](character_card_parsing.md) | PNG 尾部、MessagePack、UniversalAutoResolver、类别映射和依赖记录 |
| [人物卡服装依赖重复清理](character_card_duplicate_cleanup.md) | 服装依赖归一化、重复度公式、阈值分析和回收站清理边界 |
| [服装卡样本解析报告](clothes_card_sample_analysis.md) | AIS_Clothes 信封、Coordinate 部件、UAR 依赖和 KKEx 插件样本分析 |
| [Studio 场景卡解析说明](scene_card_parsing.md) | StudioNEOV2 场景数据、UAR 地图/物品/图案依赖、本地数据库匹配（含 Studio 物品）、远端补全和详情关联展示 |

## 按维护任务查找

| 维护任务 | 阅读顺序 |
| --- | --- |
| 修改全量/增量建库 | [模组数据库设计](mod_database_design.md) → [数据库变动检测](mod_database_change_detection.md) |
| 将 Studio 女性姿势转换为 zipmod | [Studio 女性姿势转换](pose_zipmod_conversion.md) → [标准模组结构记录](standard_mod_structure_record.md) |
| 补全 KK Animations 的 ForMaker 注册 | [KK Animations ForMaker 注册补全](kk_animations_formaker_completion.md) → [标准模组结构记录](standard_mod_structure_record.md) |
| 修改 zipmod 或 item 状态 | [标准模组结构记录](standard_mod_structure_record.md) → [模组数据库设计](mod_database_design.md) → [模组异常分类](mod_exception_catalog.md) |
| 解析 Studio 自定义物品模组 | [标准模组结构记录](standard_mod_structure_record.md) → [Hooh ammunition_go.zipmod 结构解析](hooh_ammunition_go_zipmod_analysis.md) |
| 修改重复 GUID 处理 | [模组数据库设计](mod_database_design.md) → [数据库变动检测](mod_database_change_detection.md) → [模组异常分类](mod_exception_catalog.md) |
| 修改角色卡依赖解析 | [角色卡解析说明](character_card_parsing.md) → [模组数据库设计](mod_database_design.md) |
| 修改人物卡重复分析或清理 | [人物卡服装依赖重复清理](character_card_duplicate_cleanup.md) → [角色卡解析说明](character_card_parsing.md) → [回收站](../trash-recycle-bin.md) |
| 修改角色卡页面关联展示 | [角色卡解析说明](character_card_parsing.md) → [前端 UI 专题索引](../frontend-ui/README.md) |
| 修改场景卡解析或关联展示 | [Studio 场景卡解析说明](scene_card_parsing.md) → [角色卡库布局](../frontend-ui/character-cards-layout.md) → [前端 UI 专题索引](../frontend-ui/README.md) |
| 修改原版物品扫描、H 点地图或服装卡原版关联 | [游戏原版资源索引](builtin_resource_index.md) → [服装卡样本解析报告](clothes_card_sample_analysis.md) → [角色卡库布局](../frontend-ui/character-cards-layout.md) |
| 修改缩略图或 Unity3D 修复 | [标准模组结构记录](standard_mod_structure_record.md) → [模组异常分类](mod_exception_catalog.md) → [Unity3D 解密与修复](../unity3d-decryption-notes.md)（含 NB 固定 529 字节前缀、未知加密方式按 GUID→作者查询未加密参考模组、57 字节包裹、内嵌资源流、`wenchenyinger` profile、B002 三张流式纹理内嵌和 `.resS` 移除） |
| 将未压缩 UnityFS 重打包为 LZ4 | [`[xu]_[Mac]hcxz` LZ4 重打包记录](unity3d_lz4_repack_xu_mac_hcxz.md) → [标准模组结构记录](standard_mod_structure_record.md) |
| 诊断 Sims 4 FBX 灰黑块或黑三角 | [FBX 灰黑块修复记录](../sims4-fbx-gray-black-artifact-repair.md) → [Unity3D 解密与修复](../unity3d-decryption-notes.md) |
| 修改 API 或批量任务 | [前后端接口](../backend-interface.md) → 本目录对应数据文档 |

## 数据关系速览

建库后按本地 manifest GUID 与已有云端有效索引比对，持久化“公开 / 私有”标记；无文件变动的增量建库也会刷新，云端索引故障保留原值。迁移、单模组边界与验证见[模组数据库设计](mod_database_design.md)中的“建库后的公开 / 私有标记”。

作者缺失以原始字段去除首尾空白后是否为空为准，非空的 `未知作者`、`位置作者` 不触发警告。列表接口的 `author_missing` 与诊断规则详见[模组数据库设计](mod_database_design.md)和[模组异常分类](mod_exception_catalog.md)。

```text
游戏目录 / zipmod / CSV / 角色卡 PNG
  -> 扫描与解析
  -> SQLite 本地索引
  -> 模组、物品、角色卡依赖和诊断
  -> 前端列表、详情、预览和维护任务
```

文件系统和原始资源仍是事实来源；SQLite、缩略图、卡片预览和模型预览属于可重建的运行时索引或缓存。修改缓存路径、失效条件或清理行为时，还要同步查看[缓存与运行时文件登记](../runtime-cache-registry.md)。

## 相关专题

- [T091 胸部扣子蒙皮调整](../t091-cardigan-chest-button-weights.md)：外部开衫的内外层、四骨、扣子与门襟、法线及缺失 Boneframe 修正；从 meshes0 转移权重、下方尖角对称修正和整条门襟局部平滑，含附着核心锁定、109 姿势、Blender 往返与 SB3Utility 隔离导入验证；不是应用功能。

- [缩略图缓存加速插件](../../tools/star-manager-thumbnail-cache/README.md)：角色制作器直接复用现有 SQLite/PNG、Sprite 内存缓存、加载调度；Star Manager 自动安装 DLL 并同步配置中的数据库路径，文档记录构建与验证边界。

- [前端 UI 专题索引](../frontend-ui/README.md)
- [前后端接口](../backend-interface.md)
- [Card metadata 插件](../card-metadata-plugin.md)
- [游戏物品运行时探针](../game-item-probe.md)：含原生物品缩略图加载链、Sideloader 资源缓存与 Star Manager PNG 缓存拦截建议，以及外层 ZIP 解压方法、U3D 的 Unity 原生入口与尚未定位的底层解码器边界；补充循环列表滚动补行距离、UI 行池和缩略图包的 manifest 依赖，以及点击服装后的同步 prefab 加载、骨骼绑定、遮罩和材质贴图合成。
- [独立人物卡读取审计探针](../character-card-read-probe.md)
- [人物卡目录缓存插件](../character-card-directory-cache.md)：目录阶段复用 `character_cards` 和 `preview_cache_path`，文件签名或调用条件不满足时回退原生 `AddList`，点击卡片仍由 HS2 原生加载。
- [SB3UtilityScript](../sb3utility-script.md)
- [Unity3D 解密与修复](../unity3d-decryption-notes.md)
- [项目内 Unity3D 解密 skill](../../skills/mod-unity3d-decryption/SKILL.md)
