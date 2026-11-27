# AGENTS.md

## Project Layout

This repository now contains one desktop application:

```text
apps/
|-- electron/   # Electron main process and preload
|-- src/        # Vue renderer
|-- backend/    # Local Python HTTP backend and business logic
|-- scripts/    # Developer helper scripts
|-- dist/       # Vite build output
|-- package.json
|-- package-lock.json
`-- vite.config.js
```

The former `apps/pyside6` application line has been removed intentionally. Do not add new PySide6 application files unless the project is deliberately reintroducing that app.

The root directory is for repository-level files only. Keep application source, runtime files, and dependency files under `apps/`.

## Project Documentation

- `apps/docs/auto-updates.md`: GitHub Releases + NSIS/electron-updater 的构建发布、用户授权的新版发布约定与自动版本推断、稳定版检查/显式下载重启、EXE 同级 runtime（安装版也使用；不自动迁移旧 AppData 数据）、手动旧版导入、任务/HTTP/worker 维护门禁及验证边界。修改自动更新、安装器、发行元数据或数据迁移时先查阅。

- `apps/docs/t091-cardigan-chest-button-weights.md`: T091 短开衫的内外层灰块、四骨修复、缺失 Boneframe 和 SB3Utility 验证；保留扣子及门襟、其余衣片从 meshes0 转移，下方尖角的对称权重修正，以及整条胸前门襟的局部四骨平滑、扣子附着核心锁定和 109 姿势复验。处理该开衫、四骨胸前扣子变形、门襟平滑、权重转移、开衩尖角或内层露出时查阅。
- HS2 服装蒙皮的硬限制：每顶点最多 4 个骨骼权重（用户于 2026-10-31 明确确认）。此后处理该游戏的 FBX/服装时，交付前必须按四骨权重验证，不能仅检查 Blender 中的完整多骨权重。
- HS2 FBX 导入还必须验证所有正权重骨名能映射目标资源的真实 Transform；禁止把原本零权重的 `_end`、模型容器等辅助列填入稀疏拟合候选。不能仅凭 Blender 往返通过交付；T091 的六个缺失 Boneframe 故障和 SB3Utility 隔离导入/保存复验见上述专题文档。

- `apps/docs/favorhide-thumbnail-badges.md`: HS2 FavorHide 1.2.7 配套服装/四类头发扩展、原插件范围补丁与收藏/隐藏/筛选/侧栏复用、常驻收藏星标/悬停操作入口、原 DLL 身份、池化绑定/空数据清除、状态同步、构建交付和实机验证边界。修改该扩展或排查收藏/隐藏错标时先查阅。
- `apps/docs/frontend-ui/localization.md`: English/Chinese interface switching, persisted language, Vue display translation boundaries, shared catalog, Electron dialogs, translation checks, and raw diagnostic/documentation limits. Consult when changing language settings or interface translations.

When gathering project context or learning how the app works, check the project documents under `apps/docs/` first. Useful entry points:

- `apps/docs/README.md`: canonical documentation index, task-oriented reading paths, and documentation maintenance rules. Start here when you do not yet know which document applies.
- `apps/docs/frontend-ui/README.md`: frontend UI sub-index covering the app shell, all pages, visual rules, and UI change paths; consult its item-list blank-render record before changing memoized virtual item keys or renderer regression checks.
- `apps/docs/mod_manage/README.md`: mod/resource sub-index covering database design, card parsing, change detection, and diagnostics.
- `apps/docs/project-introduction.md`: 面向用户的产品定位、页面导览、首次使用流程、数据边界和当前限制。需要介绍项目或核对页面行为时先查阅。
- `apps/docs/page-overview-from-screenshots.md`: 根据用户提供的页面截图，按截图顺序整理各页面的粗略介绍。需要快速向用户介绍界面时查阅。
- `apps/docs/project-overview.md`: current project map, product scope, runtime architecture, directory responsibilities, backend/frontend modules, data model, main workflows, commands, and development rules. Start here when you need to understand the whole repo.
- `apps/docs/runtime-architecture.html` / `apps/docs/runtime-architecture.json`: Archify-rendered high-level runtime architecture, primary request path, external dependencies, trust boundaries, and source-evidence pin. Consult when explaining or reviewing the desktop runtime topology.
- `apps/README.md`: maintained Electron/Vue/Python app overview, commands, backend boundary, and current backend endpoint summary.
- `apps/docs/backend-interface.md`: frontend/backend interface contract, Electron preload bridge, direct HTTP routes, task protocol, task types, the single-object-vs-batch mutation rule, and renderer-scoped item-list request cancellation propagated to SQLite.
- `apps/docs/runtime-cache-registry.md`: 当前应用的后端/前端/HTTP/进程内缓存、SQLite 索引、临时与派生运行时文件、开发缓存边界和清理规则；缩略图详细 profiling 每次建库覆写固定 JSONL。修改缓存路径、失效条件或清理行为时先查阅。
- `apps/docs/trash-recycle-bin.md`: 人物卡与 zipmod 的 runtime/trash 回收站目录、删除、恢复、单条/批量永久删除确认、确认弹窗文字对比度、测试残留隔离和索引恢复边界。修改删除或恢复流程时先查阅。
- `apps/docs/frontend-ui/frontend-ui-architecture.md`: high-level frontend UI architecture, implementation baseline, and product assumptions.
- `apps/docs/frontend-ui/main-layout.md`: application shell, global navigation, page-specific top bar visibility including the card-management exception, the 8px top spacing for the ordinary item-browser workspace, workspace regions, backend context, weighted database-task progress, and global rebuild-database behavior; page-switch clipping investigation, keyed element-rooted page caching, virtual-list activation/deactivation, viewport-driven item request cancellation, idle prefetch, and Electron regression boundaries. Consult when changing navigation caching, workspace height, virtual-list lifecycle, or item read scheduling.
- The main layout document also records the MOD / ITEM SVG browser-mode buttons (accessible names `mods` / `items`) in the left-side mod navigation row, including supplied-path preservation with canvas/background trimming, shared 121px centered action columns with the card navigation row, direct entry from other pages, pressed-state accessibility, and narrow-window layout verification.
- The main layout document records single-line ellipsis and full-text hover titles for mod-detail related-item names and category/path labels, plus isolated Electron rendering checks at 240/312/420px widths. Consult before changing related-card text overflow or status-column spacing.
- The main layout document records continuous mod-table selection backgrounds painted on the row, with transparent cells and no per-cell backdrop blur; GUID text must use a clipped block so overflow cannot extend the scroll range beyond the painted table. Consult before changing single/bulk selection, GUID overflow, or horizontal scrolling; run `npm run test:mod-selection` for its 18 scroll-position/width/selection checks.
- The main layout document records independent renderer-session `modTab` / `itemTab` state preserved across MOD / ITEM switching and page re-entry. Consult before changing browser mode transitions or detail-tab resets; `npm run test:navigation` covers returning to associations, diagnostics and item tools.
- The main layout document records Shift range selection for mod rows and checkboxes in current loaded display order, the renderer-only anchor lifecycle, and checked-endpoint DOM synchronization. Consult before changing selection events, list reloads or sorting; validate with `npm run test:renderer` and `npm run test:mod-selection`.
- The main layout document records mutual exclusion for the seven mod-browser bulk actions, retaining the shared busy state through background completion and refresh, and releasing it on submission or refresh failures. Consult before changing bulk task submission or button disabling; `npm run test:renderer` covers the task lifecycle and actual toolbar template.
- Consult the main layout document's compact-only item-browser record before changing item views: the table/compact switch is removed, legacy view preferences are ignored, and navigation/cancellation regressions exercise the compact grid. Earlier table-view records describe historical behavior.
- The main layout document also records the assembly-mode toggle at the right end of the item detail header, including its persistent position while assembly mode is enabled and verified enter/exit behavior; the previous position below All Kind is historical.
- The main layout document records the intermittent blank item list after mod deletion: global database summary counts must never overwrite the active filtered item-query total. Consult its 2026-11-14 race reproduction and `npm run test:item-deletion` boundary before changing status checks, deletion refresh, or sparse item pagination.
- The main layout document records equal-height assembly topbar context/status panels using grid stretch alignment; preserve the right status panel's height as the visual reference and consult the recorded mock/real-game verification boundary when changing their sizing.
- The main layout document records the assembly panel's waiting-for-connection cat Lottie in `src/assets/assembly-disconnected-loading.json`, its square canvas and shared looping SVG renderer; consult it when replacing this animation without changing the generic loading animation.
- The main layout document records shared 72px topbar tracks and 8px workspace top spacing for ordinary item and assembly modes; keep the item-list and detail-panel geometry unchanged when toggling assembly mode, with renderer resize completion awaited before regression measurements.
- The main layout document records equal outer margins in the ordinary item category topbar: 15 equal-width tracks with an 8px gap, All in the first track and the category region spanning 14; preserve symmetric 18px horizontal padding and matching first/last control widths.
- The main layout document records that item browsing hides all five mod summary badges while mod browsing retains them; preserve this mode-specific visibility boundary when changing the shared browser header.
- The main layout document records balanced mod-summary spacing between the browser top and the following filter controls, using a 12px summary top margin; consult its responsive measurements before changing summary/header vertical spacing.
- The item-browser workspace header is omitted when it contains no controls; keep its filter toolbar directly below the category topbar and do not change the mod-browser header.
- The main layout document records uniform item-filter typography: application font, 12px, weight 400 across search, author, source, status and dependency controls, including placeholders.
- The main layout document records the item-filter toolbar's 9px top padding (increased by 5px), 4px bottom padding, 45px single-row height and 32px inner-grid minimum height, preserving 32px controls, 6px horizontal gaps and existing narrow-container wrapping.
- The main layout document also records item-filter alignment to thumbnail edges: 11px left padding and 11px plus measured scrollbar occupancy on the right, with resize observation rebound on activation and disconnected on deactivation/unmount.
- Item-filter controls share a 6px gap across the inner grid and outer toolbar; the dependency dropdown has no automatic left margin. Consult the main layout spacing record when changing this row.
- `apps/docs/frontend-ui/zipmod-library-layout.md`: mod management UI, the mod-browser tabs lowered by 8px from the top edge, a transparent wallpaper-visible table header separated from the independently scrolling body so row text cannot enter the header region, header summary badges right-aligned with their outer borders removed, the mod-browser bottom separator removed and the gap to the filter toolbar set to 8px, compact mod-browser and item-browser filter controls, compact item-browser workspace top spacing, compact item-browser header without bottom whitespace or bottom separator and with zero vertical padding in narrow containers, lowered item-browser tabs and assembly control, transparent glass assembly-mode topbar and child controls, removal of the duplicate character-editor subtitle and topbar glass highlight borders, borderless and compact bulk-operation icon buttons and outer action container with preserved state feedback, normalized icon side spacing, removal of impact-scope copy from the duplicate-cleanup confirmation and simplification of its confirm button, removal of impact-scope copy from the bulk-delete confirmation and simplification of its confirm button, fixed-width 200px mod-name column with ellipsis overflow, compact 72px version/item-count columns, compact 12px mod-list text with 42px rows, compact borderless status tags in mod/item tables, light-blur glass-styled mod/item list, table-view hiding of the builtin-source badge, preview frames, detail drawer, the "详情 / 关联 / 诊断" mod-detail tabs, multi-select action controls, batch author update performance results, batch-delete confirmation, Manifest author autocomplete editing, enhanced header blur and column-boundary highlight removal, unified backgrounds for the All Kind and item-view controls, the equal-size text-only item view switch below the All Kind control, Kind filter icons and mapping, pagination, scroll-position preservation, thumbnails, the merged filename file-location interaction, and right-click equip-action visibility rules for unsupported Kind categories; clearing the author filter and invalidating stale requests when navigating from mod associations to the item browser, plus the conditional SVG clear button for item search text and consecutive cross-mod navigation state isolation.
- `apps/docs/frontend-ui/character-cards-layout.md`: character-card browser layout, the resource SVG icons for character/clothes/scene card type buttons, the website character/scene switch and BepisDB scene browsing, the current-directory/recursive-library switch, the transparent-glass refresh button, clothes-card browser behavior, removal of the clothes-card and scene-card browser container, directory-count, and selected-directory-row highlight borders, shared card sizing rules, sidebar tree/detail tab interaction, the glass-styled controls within the character-card detail and related tabs, the icon-free tool cards in the detail tools tab, the scene-card detail tools tab with embedded character-card extraction, and the recoverable single-card delete tool.
- The character-card layout document also records the one-request lightweight full-library loading boundary and its validation.
- It also records independent remote-mod download/index progress per task and GUID, the `file_progress` task snapshot contract, waiting/indexed/failed states, and batch summary/control boundaries. Consult before changing completion progress or task cleanup.
- It also records that switching back to the current-directory scope restores the character-card tree sidebar by default.
- It also records renderer-local library tag filtering, avoiding repeated full-library requests, and the first-load/cold-preview performance boundary.
- It also records reopening the complete tag catalog immediately after clearing the selected tag or deleting the search text to empty.
- It also records the library-only all/female/male path filter for mixed-gender character-card browsing.
- It also records right-aligning both character-card toolbar rows under the narrow-window media query.
- It also records the follow-up container-query correction that aligns those rows using the browser panel's actual width when the desktop body minimum width hides the viewport breakpoint.
- `apps/docs/frontend-ui/character-card-favorite-effects.md`: current configurable favorite-card themes, card/title styling, overflowing-name scrolling, and removal of legacy effect settings. Consult when changing character-card favorite visuals.
- The ordinary item-browser Kind filter top bar is 72px tall and keeps only All Kind/category controls; the item view is compact-only. The header summary shows total indexed storage of non-stale zipmods from `zipmod_total_bytes` after the error count and before the item count. See the main layout document for the current view boundary.
- The zipmod library layout document also records author-filter identity: real `未知作者` is a literal author name, while `未填写作者` uses the independent `author_missing` condition in mod/item browsing and filtered bulk error-item deletion. Consult when changing author dropdowns or query conditions.
- The zipmod library layout document also records the seven bulk-action icons' SVG path normalization, shared rounded outlines and stroke weight, removal of individual horizontal scaling, and isolated visual verification. Consult when changing mod-browser bulk toolbar icons.
- The frontend UI index records that private mod rows use only a small lock icon before the name; text stays black, there is no side stripe, and a fixed-width icon slot keeps public names aligned. Consult when changing mod visibility styling.
- `apps/docs/frontend-ui/overview-layout.md`: overview dashboard structure, default game `mods/` directory selection and recursive `.zipmod` ZIP_STORED conversion, suggested actions, one-click zipmod author folders under `mods/StandardEditionAuthor/`, and removal of the organize-all confirmation detail list. Consult when changing overview tools or their confirmation dialogs.
- `apps/docs/frontend-ui/runtime-log-layout.md`: 日志页已移除；主实例每次启动覆盖 `runtime/star-manager.log`，统一记录主进程、renderer、任务和自有 Python 后端输出，保留 Electron 首屏里程碑、非阻塞首屏显示及隔离启动 profiling。修改日志、启动调度或插件安装并发前查阅。
- `apps/docs/frontend-ui/start-layout.md`: start page, settings-customizable central cover with default fallback, persisted HS2 directory validation, backend-ready recovery, setup/game-launch workflows, and directory shortcuts.
- The start-layout document also records startup plugin matching by scan area and exact DLL filename across arbitrary subdirectories, disabled suffixes, physical duplicate conflicts, actual-path toggling, and lightweight scan timings. Consult before changing the six startup plugin switches or `/plugins/status` inventory semantics.
- `apps/docs/frontend-ui/workbench-layout.md`: workbench project lifecycle, CSV item model, Unity3D template selection, MainData preprocessing, resource write-back, zipmod packaging into `mods/Package/<author>/`, retained Sims 4 Package-to-FBX capability, and current limits. Consult when changing workbench tools, project files, CSV behavior, Unity3D resources, or Sims 4 extraction UI.
- `apps/docs/frontend-ui/plugins-layout.md`: BepInEx plugin scan scope, metadata display, cache behavior, `.dl_` single-plugin enable/disable, and high-contrast confirmation dialog. Consult when changing plugin inventory, plugin diagnostics, or enable/disable confirmation UI.
- `apps/docs/frontend-ui/settings-layout.md`: manager settings, the unified Personalization section for default/imported UI fonts, wallpaper and Start-page covers; default-only font choices without system-font enumeration, explicit Apply Font commit, TTF/OTF/WOFF/WOFF2 private-copy import, legacy selection preservation, persistence and failure recovery; custom Start-page cover selection/preview/reset and missing-file fallback, achievement preferences, export directories, Blender integration, the bundled default MP4 wallpaper, local MP4 wallpaper audio control, and MP4 Range streaming/retry troubleshooting. Consult when changing settings, UI fonts, startup behavior, Start-page covers, or wallpaper playback.
- `apps/docs/frontend-ui/ui-style.md`: visual style, shared custom-dialog and backdrop rules, interaction rules, and the minimal-text constraint for UI copy.
- `apps/docs/packaging-windows.md`: Windows Electron/Python packaging flow, plugin Release-output staging, output paths, verification commands, bundled Star Manager DLL version checks/replacement, and packaging warnings. Consult when building or troubleshooting distributable exe output.
- `apps/docs/electron-process-lifecycle.md`: Electron single-instance behavior, Windows backend process-tree cleanup, exit waiting, and lifecycle boundaries. Consult when changing app startup, backend launch, or shutdown behavior.
- `apps/docs/hs2-startup-flow.md`: HoneySelect 2 主进程的真实 BepInEx/Sideloader 启动日志、REA 静态启动链、zipmod 加载计数、异常优先级和实时采样边界。Consult when investigating HS2 startup order, plugin loading, Doorstop injection, or Sideloader startup cost.
- `apps/docs/electron-process-lifecycle.md`: Electron single-instance behavior, Windows backend process-tree cleanup, exit waiting, and lifecycle boundaries. Consult when changing app startup, backend launch, or shutdown behavior.
- `apps/docs/mod_manage/character_card_parsing.md`: AIS character-card PNG payload layout, MessagePack block table, UniversalAutoResolver dependency records, item-level mapping notes, and character-card database parsing performance/one-read reuse. Consult when updating card parsing, dependency extraction, card detail diagnostics, or database build performance.
- `apps/docs/mod_manage/character_card_duplicate_cleanup.md`: character-card clothing dependency normalization, duplicate score formula, threshold analysis, and recycle-bin cleanup boundary. Consult when changing duplicate-card analysis or cleanup.
- `apps/docs/mod_manage/clothes_card_sample_analysis.md`: one verified AIS_Clothes sample report covering the clothes-card envelope, Coordinate part layout, UniversalAutoResolver dependencies, KKEx plugins, and parsing limits. Consult when validating clothes-card parsing or designing the clothes-card browser.
- `apps/docs/mod_manage/scene_card_parsing.md`: StudioNEOV2 scene-card payload layout, scene-level UniversalAutoResolver map/item/pattern dependencies, local/remote zipmod and item matching (including Studio-domain items for scene dependencies), remote completion, and the detail-page related-tab display. Consult when changing scene-card parsing, scene dependency presentation, or remote completion.
- `apps/docs/mod_manage/builtin_resource_index.md`: game-original `ChaListData` and MapInfo H-point map scanning, `builtin_items`, thumbnail extraction, and Coordinate matching. Consult when changing original-resource indexing, H-point maps, or original clothes-card associations.
- `apps/docs/mod_manage/mod_database_design.md`: SQLite mod database schema, indexing flow, build rules, builder-v2 indexed uncensor/shader/normal mod classifications and duplicate-cache preservation, current mod database API, and post-build public/private visibility matching against the existing remote GUID index (including migration and unavailable-index handling). Consult when changing database builds, mod types, or mod visibility.
- `apps/docs/mod_manage/mod_database_build_benchmark.md`: 100 个数据库真实 zipmod 的建库性能基准，ZIP 读取/解压、UnityPy 缩略图处理的时间占比、验证产物和优化边界；调查建库性能或压缩包/缩略图优化时先查阅。
- `apps/docs/mod_manage/offline_converter_performance.md`: HS2 离线转换器的源码阶段计时字段、冻结 Reader 发布边界和验证要求；调查离线转换耗时或阶段优化时先查阅。
- `apps/docs/mod_manage/builtin_resource_build_benchmark.md`: 实际 HS2 目录的原版资源索引建库计时，拆分 ChaListData、MapInfo/HPoint、缩略图阶段并记录优化建议；调查本体原版资源建库性能时先查阅。
- `apps/docs/mod_manage/item_thumbnail_rebuild_benchmark.md`: 30 个数据库物品的原图导出与隔离写回计时、归档重写和全模组重扫耗时、验证及优化边界；评估单物品或批量缩略图重建性能时查阅。
- `apps/docs/mod_manage/bulk_unity3d_repack_benchmark.md`: 10 个真实模组副本的批量 LZMA 重压缩基准、小字典/快速档对照、128 KiB 字典与有界块并行接入、完整任务耗时/内存验证、P0 可靠性协议、GitHub 编码候选及 AOCL 单线程配合外层并行的隔离 A/B 实测；评估或修改批量重压缩任务时先查阅。
- `apps/docs/mod_manage/mod_database_change_detection.md`: current implemented database change detection, database/builder content versions and mandatory full rebuild on mismatch (including unversioned databases and failed builds), incremental rebuild behavior, added/removed/modified zipmod handling, duplicate GUID handling, character-card dependency relinking, and throttled character-card task progress messages; external-import targeted indexing, scoped Unity3D provider cleanup, affected-card-only refresh, and isolated benchmark boundaries. Consult when updating imports, builder versions, rebuild detection, database association logic, automatic startup rebuild behavior, or task progress reporting.
- `apps/docs/mod_manage/standard_mod_structure_record.md`: standard zipmod archive layout, manifest/CSV relationships, recursive Studio registration tables including author-tool/Japanese headers, Unity3D references, thumbnail sources, and external `.zip` normalization. Consult when changing scanners, imports, or write-back behavior.
- `apps/docs/mod_manage/hooh_ammunition_go_zipmod_analysis.md`: verified `[Hooh] ammunition_go.zipmod` Studio sample, `ItemCategory`/`ItemList` fields, AssetBundle prefab mapping, validation evidence, and the current scanner boundary. Consult when analyzing or adding support for general Studio custom-item zipmods.
- `apps/docs/mod_manage/pose_zipmod_conversion.md`: Studio female `.dat` pose conversion to a `Kind=501` zipmod, Animator/AnimationClip template, bone-path mapping, validation results, and limitations. Consult when converting or troubleshooting Studio pose zipmods.
- `apps/docs/mod_manage/kk_animations_formaker_completion.md`: relationship between the full KK Animations archive and its ForMaker `Kind=501` registration patch, complete registration output, and gender-label boundary. Consult when extending or troubleshooting KK Animations ForMaker registration.
- `apps/docs/mod_manage/cth_kaidongsiwa_aabb_repair.md`: verified `[cth]kaidongsiwa.zipmod` Unity3D `SkinnedMeshRenderer` AABB defect, 旁置修复产物、静态验证结果和未修改对象边界。Consult when reviewing this repair or similar renderer bounds issues.
- `apps/docs/mod_manage/unity3d_lz4_repack_xu_mac_hcxz.md`: `[xu]_[Mac]hcxz.zipmod` 的 UnityFS 未压缩判定、LZ4 重打包、payload 字节校验和大小对比，以及 xu/Alice/LS 的变长及叠加重复尾部诊断、应用单项/批量 LZMA 的受限兼容、拒绝边界与真实副本验证。Consult when converting UnityFS compression, diagnosing declared-size mismatch, or changing duplicate-tail compatibility.
- `apps/docs/mod_manage/mod_exception_catalog.md`: current mod exception types, trigger conditions, UI titles, and repair actions; missing-author warnings use the raw trimmed author value and `author_missing`, so non-empty `未知作者` / `位置作者` values do not trigger warnings. Consult when updating diagnostics or adding new repair flows.
- `apps/docs/assetstudio-helper.md`: C# AssetStudio helper location, JSON process boundary, initial commands, and integration rules. Consult when changing Unity resource browsing/export or helper packaging.
- `apps/docs/unity6-native-preview.md`: Unity 6 预览器及 Electron 集成。Windows x64 / Built-in / D3D11，使用原 Shader、服装默认合成、头发初始化与贴图预检。女性服装与四类头发使用 Furuta Yuka 并共用模特灯光，头发模式隐藏原发并启用模特原服装。记录地图室内视角、正面复位、Player 会话清理和 GPU 验证边界。Player 在 `apps/build/unity6-preview-builtin`。修改原生预览器时先查阅。
- 同一文档记录 Sakuraba ycyz 因非 4 倍数尺寸的 BC7 贴图触发原生崩溃的修复，包括逐层 RGBA32 转换、预检大小上限、主包报错及外部贴图包跳过。修改服装贴图容错时先查阅。
- 同一文档记录 DALI 24B 后发因 DXT5 零 mip 而隐形的修复，覆盖四类头发的 MainAB 与外部 TexAB 贴图预检。修改头发预览的纹理准备时先查阅。
- `apps/docs/sb3utility-script.md`: SB3UtilityScript command-line grammar, Unity3D/Animator/MonoBehaviour script APIs, MainData modification, save verification, and GUI-script compatibility. Consult when calling SB3UtilityScript, modifying Unity3D resources through its DLLs, or diagnosing script execution failures.
- `apps/docs/sims4-fbx-gray-black-artifact-repair.md`: Sims 4 FBX 灰黑光照块的切线/法线诊断、MikkTSpace 修复与验证边界。
- `apps/docs/t057-clothing-skin-weight-adjustment.md`: T057 服装 FBX 的 Blender 5.2 双骨架统一、Spine01/_s 权重修正、人体表面权重转移、接缝同步与微小静止间隙；首轮 52 组验证及 V2 胸腹权重连续化、136 个姿势/缩放样本、85 帧检查时间线、最多 16 骨影响和残余交叠/目标导入兼容边界。排查服装穿模、缩放不同步或接缝开裂时查阅，外部产物不代表应用功能变更。
- `apps/docs/card-metadata-plugin.md`: companion HS2 BepInEx/HS2API plugin, registered ExtendedSave data contract, build/install steps, and character-card metadata persistence rules. Consult when changing favorites or other persistent card metadata.
- `apps/docs/game-item-probe.md`: HS2 BepInEx runtime item probe, `ChaListControl`/UniversalAutoResolver mapping, local IDs, endpoints, complete-directory scan timing logs, and right-click outfit integration boundary; verified native item-thumbnail loading, Sideloader bundle/PNG caches, interception candidates, outer ZIP decoder methods, Unity native U3D loading boundaries, scrolling row buffers, UI pools, thumbnail-bundle manifest dependencies, and clothes-click synchronous prefab loading, skin binding, masks and material texture composition. Consult when changing game-side item identification, outfit synchronization, tracing list scrolling, equip resources or U3D decompression, or planning reuse of Star Manager thumbnail caches in the game.
- `apps/docs/game-card-loading.md`: selective character-card loading through the existing BepInEx probe, native `ChaFile` copy boundaries, endpoint contract, and verification limits. Consult when changing the character-card browser's game-loading tool.
- `apps/tools/star-manager-thumbnail-cache/README.md`: independent HS2 thumbnail accelerator 0.3.2, read-only SQLite/PNG/JPEG reuse, WIC worker decode/resize, GDI+ crash repair, Update/binding/redecode statistics, visible-result scheduling, capacity-driven LRU, native fallback cooldown and bounded bundle-byte reuse, target Mono validation, UAR matching, memory budget, and Star Manager auto-install/database-path config sync. Consult when changing the game thumbnail-cache plugin or its database/cache boundary; root cause, verification and runtime limits also live in `apps/docs/game-item-probe.md`.
- `apps/docs/character-card-read-probe.md`: independent character-card read auditing probe, Harmony method ownership, bone/material/texture snapshots, build instructions, and verification limits. Consult when investigating how the game reads character cards or which plugins participate.
- `apps/docs/character-card-directory-cache.md`: HS2 人物卡目录缓存插件的 `AddList` 替换边界、SQLite/预览字段、严格签名回退、构建安装和实机验证限制；修改游戏内人物卡目录加速插件时先查阅。
- `apps/docs/unity3d-decryption-notes.md`: UnityFS/Sakuraba resource repair findings, NB fixed-529-byte prefix protection, BepInEx second-layer protection characteristics, the 57-byte wen SerializedFile wrapper with embedded resource-stream profiles (including `wenchenyinger`), the B002 base streamed-texture inline repair case, validation checklist, batch output rules, and isolation requirements. Consult when diagnosing or restoring encrypted Unity3D assets.
- `apps/docs/mod_manage/ls-pt-protected-unity3d.md`: LS `PT0000480846` custom Unity3D wrapper diagnosis, same-author comparison evidence, and the current boundary where runtime unpacking or an exact unprotected original is required. Consult when an LS resource begins with `PT0000480846` and cannot be opened as UnityFS.
- `apps/skills/mod-unity3d-decryption/SKILL.md`: reusable project skill for classifying, recovering, and validating protected Unity3D mod assets with the project scripts and verified profiles. Consult when performing or automating mod decryption/recovery work.
- `apps/tools/assetstudio-helper/README.md`: AssetStudio helper commands, JSON output boundary, and supported operations. Consult when changing or invoking the helper.
- `apps/tools/xrm-offline-browser/README.md`: standalone loopback-only XRM5 cache viewer, read-only SQLite access, local mod/item search, bounded zipmod thumbnail reads, and Unity preview launch boundary. Consult when changing this local viewer or its XRM5 cache/preview integration.
- `apps/tools/star-manager-card-metadata-plugin/README.md`: card metadata plugin validation, build, installation, and runtime contract. Consult when changing or packaging the companion plugin.

When adding a new project document, update this `Project Documentation` section in the same change. Add the document path, a short content summary, and when an agent should consult it.

## Release Publishing Preference

用户于 2026-11-06 明确约定：当用户说“打包应用并发布新版 release”或同义请求时，这是完成构建并正式发布当前应用的授权，应持续执行到 GitHub 最新正式 Release 发布成功，不停在本地打包、草稿或等待例行发布确认。

- 发布目标为 `lunaburg/Star_Manager`，使用当前工作区构建，执行必要验证后上传同次构建的 NSIS 安装包、`.blockmap` 和 `latest.yml`，标记为 Latest，不标记为 prerelease。
- 用户未指定版本时，自行核对 GitHub 已发布版本及本地 `apps/package.json` / `package-lock.json`。本地已有高于全部已发布版本的正式版本号时沿用；否则基于两者较高的正式版本默认递增 patch，明显的新功能或不兼容变更再按 SemVer 判断 minor/major。同步两个依赖清单中的应用版本，标签沿用 `V<version>`。例如当前已发布 `V0.1.0`，普通修复的下一版默认 `V0.1.1`。
- 用户明确指定版本或要求同版本重新上传时，按其要求；常规“新版”请求不覆盖旧版本。正式附件中不添加 `.bak` / `archived-initial-` 等备份文件。
- 始终保留安装目录子文件夹规则和用户 runtime 数据保护；发布后验证版本、Latest 状态及三个正式附件的校验值，返回发行页和安装包链接。
- 此约定授权发布构建产物，不自动授权提交/推送工作区全部源码。源码未提交时在发行说明中如实说明源码归档与本地构建的边界；遇到缺失登录凭据等真实阻塞再请求所需协助。

## Electron App

The mod-browser header includes a Windows Explorer-style anchored sort dropdown with configurable fields and ascending/descending direction; sorting is applied by the paged `/mods/zipmods` query. The button sits at the far left of the header while summary badges remain right-aligned, and its header stacking context must stay above the filter toolbar and table so the expanded menu is not covered. See `apps/docs/backend-interface.md`, `apps/docs/frontend-ui/README.md`, and the left-aligned sort-control record in `apps/docs/frontend-ui/main-layout.md` for the current options, layout and contract.

Location:

```text
apps
```

Important files:

- `package.json`, `package-lock.json`: Node dependency and script definitions.
- `node_modules/`: local installed Node dependencies. Keep this directory with the app when moving/copying it locally.
- `.npm-cache/`: local npm cache from this workspace.
- `electron/main.cjs`: Electron main process and Python backend launcher.
- `electron/preload.cjs`: renderer bridge.
- `src/`: Vue renderer.
- `backend/app/server.py`: local HTTP backend entry.
- `backend/app/bridge.py`: task bridge.
- `backend/star_manager/`: Electron-owned Python business package.

Mod database backend modules:

- `backend/star_manager/services/mod_database.py`: compatibility facade and database build orchestration.
- `backend/star_manager/services/mod_database_core.py`: shared constants, dataclasses, SQLite schema, migrations, and metadata helpers.
- `backend/star_manager/services/mod_database_queries.py`: database status, list/filter queries, GUID lookup, and zipmod export.
- `backend/star_manager/services/mod_database_assets.py`: zipmod scanning, manifest/CSV parsing, Unity3D/thumbnail handling, and repair/delete write-back helpers.

Common commands:

```powershell
cd apps
npm run check:python
npm run dev
npm run build
npm run electron
```

Python backend development:

```powershell
cd apps
npm run python:dev
```

By default, the Electron main process starts the backend with `PYTHON_EXECUTABLE` if set. Otherwise it tries the local `mm_env` conda environment path first, then falls back to:

```powershell
conda run -n mm_env python backend/app/server.py
```

To force a specific Python interpreter:

```powershell
cd apps
$env:PYTHON_EXECUTABLE="D:\path\to\python.exe"
npm run dev
```

## Backend Boundary

Electron calls `backend/app/server.py`, which imports local modules from `backend/star_manager/`.

Because `apps/pyside6` has been removed, the Electron app must not depend on any deleted PySide6 paths such as `apps/pyside6/script/app`. Shared or migrated behavior belongs inside `apps/backend/star_manager/`.

Frontend/backend mutation rule: single file or single object operations use direct HTTP API routes; batch operations use `/tasks` and report progress through the task bridge. Do not add new bulk direct-HTTP mutation endpoints.

## Windows Encoding Safety

This repository contains UTF-8 source files with Chinese UI text. On Windows, do not edit source files using PowerShell text pipelines such as:

- `Get-Content ... | Set-Content ...`
- `Set-Content` without explicit UTF-8 no-BOM handling
- `Out-File`
- PowerShell line filtering that rewrites whole files

These commands can corrupt non-ASCII text through the active console code page.

For source edits, use `apply_patch` only. If a mechanical rewrite is unavoidable, use a UTF-8-safe script that explicitly reads and writes `encoding="utf-8"` and first explains why `apply_patch` is insufficient. Never use PowerShell to rewrite whole `.vue`, `.js`, `.ts`, `.css`, `.py`, `.md`, `.json`, or `.html` files containing non-ASCII text.

When deleting or moving blocks in source files, prefer `apply_patch` with exact context. Do not perform line-number based rewrites through shell commands.

Before finishing any frontend/source edit on Windows, run:

```powershell
npm run build
```

If mojibake such as `????`, `锟`, `�`, or broken Chinese appears in edited UI text, stop and repair it before reporting completion.

## Maintenance Notes

- Unity 服装初始/复位使用正面 `yaw=180,pitch=0`，依据实际 `AIChara.CmpClothes`；通用初始 25/12 会从服装背面观察。预览 Key/Fill 挂在相机下，随轨道旋转照亮观察面；修改相机/灯光时查看 `apps/docs/unity6-native-preview.md` 的“服装正面视角与随相机补光”，验证 T020、三类样例及地图，额外 item 22099 的空白仍是未定位兼容边界。

- Unity 地图预览见 `apps/docs/unity6-native-preview.md` 的“地图场景加载与室内视角”：streamed SceneBundle 不能调用 LoadAllAssets/LoadAsset，需 Additive 场景加载；保留静态批次、等待场景卸载后释放 bundle，游戏相机/灯光/音频/脚本关闭。Cozy Room 1（986910 三角形）、室内按钮和错误恢复已验证，最新目录包为 apps/release/unity6-map-preview/win-unpacked；不代表所有地图脚本、Terrain 与游戏光照已支持。

- Unity 6 物品预览已接入 Electron：`apps/docs/unity6-native-preview.md` 的“Star Manager 内使用”记录后台 D3D11 命名管道、Vue 离屏画面、会话/页面清理和打包边界。物品默认 Unity，工作台显式 URL/loader 继续 Three.js；修改时验证真实 GPU 与 KeepAlive 停用/取消，不把原先独立 Player 验证当作页面集成验证。

- `Copy` is the safe default zipmod extraction mode.
- `Cut`/move modifies the game directory and should be treated as risky.
- Keep Electron, Vue, Python backend, dependency, and build files inside `apps/`.
- Do not add application source files directly to the repository root.
- 每次解决关键问题后，必须在 `apps/docs/` 中记录问题背景、根因、解决方案、验证结果和适用边界；如果已有专题文档，应更新对应文档，否则新增文档，并同步更新 `apps/docs/README.md`、相关专题索引和本文件的项目文档清单。
