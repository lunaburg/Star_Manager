# Frontend/backend interface

地图预览沿用同一物品准备接口；Player 自动识别 SceneBundle，报告增加 `contentType` / `scenePath` / `sceneRootCount` / `errorMessage`。`unityPreviewCommand` 的有限动作新增 `inside`，仅地图可用；完整错误保留诊断，画面显示简短错误。见 [地图加载与室内视角](unity6-native-preview.md#地图场景加载与室内视角2026-11-18)。

Unity 6 物品预览使用 `POST /mods/items/<id>/unity-preview`，只读索引、精确提取到 `model_previews/unity/<session>`。服装和四类头发在准备请求中自动预检 MainAB 和外部 TexAB 并复用缓存，响应 `{ok, requestPath, warnings, repairedTextures, texturePreflight: {checkedBundles, cacheHits}}` 中的修复计数包含缓存命中复用的贴图数。不需要 `repairTextures` 参数，也不等待首帧出错后再发请求。renderer 经 `prewarmUnityPreview()`、`openUnityPreview(clientId,itemId)`、`unityPreviewCommand(sessionId,command)`、`closeUnityPreview(clientId)` 使用受 Electron 管理的 Player。预热无需物品 ID，`load` 和 `clear` 由主进程内部发送。renderer 无法直接指定 EXE 或任意路径。命令和限制见 [Unity 6 集成](unity6-native-preview.md#star-manager-内使用2026-11-18)。现有 `/model-preview` GLB 接口保留给工作台/其他调用者。

## 应用更新维护协议（2026-11-06）

Electron preload 新增 `getAppUpdateState`、`checkAppUpdate`、`downloadAppUpdate`、`installAppUpdate`、`ignoreAppUpdate`、`onAppUpdateState(callback)`（返回取消订阅函数）、`getRuntimeData` 和 `importLegacyRuntime`。状态为 `disabled/idle/checking/not-available/available/downloading/downloaded/installing/error`，携带版本、进度和错误；另有 `releaseNotes`（字符串）、`ignored`（当前版本已忽略）、`prompt`（是否允许本次提示）、`promptId`（检查结果提示编号）。`ignoreAppUpdate()` 无参数，通过 `app-update:ignore` 持久化主进程当前发现的版本，返回 `{ok, state, error?}`；保存失败保留 available 状态与弹窗供重试。启动自动检查遵循忽略记录，显式 `checkAppUpdate()` 允许重新展示。具体契约及发布边界见 [自动更新](auto-updates.md)。

`POST /app/prepare-update` 原子检查在途 HTTP/待删除 worker 与非终态任务，成功后拒绝新操作；`POST /app/cancel-update` 解除维护状态。它们只用于主进程的更新/导入重启准备，不创建后台任务。安装器只在自有后端退出、端口释放后启动。

This document records how the Vue renderer, Electron shell, and Python backend connect.

## Layers

```text
Vue renderer
  -> window.desktopApi in electron/preload.cjs
  -> Electron IPC handlers in electron/main.cjs
  -> Python HTTP backend at http://127.0.0.1:8765
  -> backend/star_manager business services
```

The renderer should not call Node, Electron, or filesystem APIs directly. Use `window.desktopApi`.

## Electron preload API

Defined in `apps/electron/preload.cjs`.

- `selectDirectory(title)`: open a native directory picker.
- `onStartupLog(callback)`: subscribe to startup milestone log events forwarded from the Electron main process, including `ready-to-show`, `renderer-ready`, and `first-screen-shown`; events received before the renderer registers are buffered by preload and replayed; returns an unsubscribe function.
- `selectPackageFile(title)`: open a native file picker limited to Sims 4 `.package` files.
- `selectUnity3dFile(title)`: open a native file picker limited to `.unity3d` files for Workbench resource import.
- `selectUnity3dExportPath(title, defaultName)`: open a native save picker for one exported `.unity3d` file.
- `selectImageFile(title, defaultPath)`: open a native image picker, optionally rooted at a default path.
- `selectWallpaperFile(title, defaultPath)`: open an image/MP4 picker for the application wallpaper.
- `readWallpaperImage(filePath)`: read one validated local wallpaper image and return a data URL for the renderer.
- `selectImageForCrop(title)`: open a native image picker for character-card cover replacement.
- `selectBlenderExecutable(title)`: select a Windows `blender.exe` executable for persistent Workbench integration.
- `selectSb3UtilityExecutable(title)`: select a Windows `SB3Utility.exe` executable for the external tool.
- `promptText(title, message, defaultValue)`: open a native text prompt.
- `showItemInFolder(filePath)`: reveal a file in the system file manager.
- `openUnity3dInSb3Utility(filePath)`: validate one `.unity3d` file and launch it through the configured SB3Utility executable.
- `openDirectory(directoryPath)`: open an existing directory in the system file manager.
- `deleteSims4ResultDirectory(directoryPath)`: delete one validated Sims 4 Package→FBX export result directory after the renderer confirmation step.
- `createWorkbenchProject(payload)`: create one validated Workbench project and its manifest/CSV directory structure.
- `deleteWorkbenchProject(payload)`: delete one validated Workbench project after the renderer confirmation step.
- `scanWorkbenchProjects(payload)`: list projects below the configured Workbench workspace.
- `scanWorkbenchItems(payload)`: read the CSV-backed items of one validated Workbench project.
- `scanWorkbenchUnity3d(payload)`: scan one Workbench project for `.unity3d` files under `abdata/` and report the built-in template.
- `scanWorkbenchAssetFiles(payload)`: recursively scan one Workbench project for external texture files and `.fbx` models, returning project-relative paths and file sizes.
- `loadWorkbenchAssetPreview(payload)`: read one validated PNG, JPEG, WebP, or BMP texture under the Workbench project and return a data URL for the renderer preview.
- `loadWorkbenchThumbnail(payload)`: read one project-local Workbench item thumbnail as a data URL.
- `saveWorkbenchThumbnail(payload)`: write one validated Workbench item thumbnail beneath the project.
- `createWorkbenchItem(payload)`: append one validated item row to a Workbench CSV.
- `deleteWorkbenchItem(payload)`: remove one validated item row from a Workbench CSV.
- `validateWorkbenchMainResource(payload)`: validate one Workbench item's `MainAB`, `MainData`, `MainTex`, and `ColorMaskTex` against the Unity3D resource under the project `abdata/` directory.
- `previewWorkbenchItem(payload)`: resolve one Workbench item's project-relative `MainAB`, validate the project boundary, and generate a cached GLB preview for its `MainData` through the Python backend.
- `openWorkbenchMainResourceInSb3Utility(payload)`: resolve one Workbench item's project-relative `MainAB` under `abdata/`, validate the file, and launch it through the configured SB3Utility executable.
- `openWorkbenchAssetInSb3Utility(payload)`: validate one project-contained texture or `.fbx` asset and launch it through the configured SB3Utility executable.
- `updateWorkbenchItemResourceFields(payload)`: update only one Workbench CSV row's `MainData`, `MainTex`, or `ColorMaskTex` fields after validating the project and CSV boundaries.
- `importWorkbenchTexture(payload)`: validate an external image and a project-relative `MainAB`, resolve the current `MainData` GameObject/Animator component, then import it as a renamed `Texture2D` or replace the pixels of an existing named texture when `replaceExisting` is true. Existing-texture replacement rejects a missing target and reopens the temporary Unity3D to verify the texture before atomically replacing the project file.
- `exportWorkbenchProcessedTexture(payload)`: validate the current Workbench project and renderer-generated PNG data, open a native save dialog rooted at that project, verify the PNG signature and size limit, and write one user-selected output file for later SB3Utility import.
- `applyWorkbenchMainResource(payload)`: select an existing project resource, import an external Unity3D, copy the built-in template, or copy a database item Unity3D template; every newly copied resource receives a verified unique CAB before one Workbench CSV row is updated with `MainManifest`, `MainAB`, `MainData`, and `StateType`.
- `preprocessWorkbenchTemplate(payload)`: create a disposable Workbench Unity3D copy containing only the selected GameObject hierarchy before resource write-back.
- `packageWorkbenchMod(payload)`: package one validated Workbench project into `<game_dir>/mods/Package/<author>/[<author>]_<mod_name>.zipmod`; include only `manifest.xml`, Workbench CSV files, Unity3D files referenced by `MainAB`/Unity3D `ThumbAB`, and directly referenced thumbnail files, replacing older archives with the same manifest GUID. After the archive is written, Electron waits for `index_single_zipmod`, which indexes only that generated archive.
- `onWorkbenchPackageProgress(callback)`: subscribe to Workbench packaging progress events and receive an unsubscribe function.
- `launchGameExecutable(launchType, gameDir)`: launch `HoneySelect2.exe`, `StudioNEOV2.exe`, or `HoneySelect2VR.exe`.
- `openFbxInBlender(blenderPath, fbxPath)`: validate the configured Blender executable and one `.fbx` file, then launch Blender with a Python FBX import expression and the FBX directory as its working directory.
- `selectWorkbenchFbxFile(payload)`: open a `.fbx` picker rooted at the current Workbench project and return only a validated project-relative file.
- `selectFbxReferenceFile(payload)`: open a native `.fbx` picker for an external reference such as the HS2 `body.fbx` skeleton source.
- `transformWorkbenchFbx(payload)`: validate one project-contained `.fbx` and Blender, apply the imported rotation and scale to Mesh objects only while preserving Armature coordinate/unit transforms, detect Mesh local translation beyond the `1e-6` tolerance and bake that translation into the mesh data before resetting the Mesh transform, then export a unique `_transformed.fbx` or atomically replace the source. The response includes `alignmentIssueDetected`, `alignmentRepairApplied`, `translationIssueCount`, `translationRepairedCount`, and `translationRepairedMeshNames`. FBX export disables automatic leaf-bone creation. The fixed workflow does not accept custom angle or scale fields.
- `removeWorkbenchFbxSkin(payload)`: validate one project-contained `.fbx` and the configured Blender executable. When `backupOriginal` is true, copy the source to a unique `_backup.fbx` sibling and write a unique mesh-only output; when false, atomically replace the source after successful processing. This is a single-file local IPC operation, not a batch task or Python HTTP route.
- `bindWorkbenchHs2Skeleton(payload)`: validate one project-contained Mesh FBX, one external skeleton FBX, and Blender; optionally create a backup, then run the bundled non-skinned HS2 skeleton binding script and return output statistics.
- `transferWorkbenchFbxWeights(payload)`: validate one external skinned source FBX and one project-contained target FBX, optionally back up the target, then run the bundled common-bone-only weight transfer script. Existing target weights for non-common bones are preserved and mapping statistics are returned.
- `apps/build-resources/workbench-templates/blender_bind_hs2_skeleton.py`: standalone Blender script for adding the Armature from a reference `body.fbx` to an unskinned mesh as an object parent only; it deliberately creates no Armature Modifier or Vertex Groups.
- `loadSettings()`: load persisted app settings.
- `listSystemFonts()`: enumerate installed Windows font family names, returning `{ ok, fonts }` or `{ ok: false, error }`.
- `importInterfaceFont()`: open a single-file native picker for TTF/OTF/WOFF/WOFF2 (up to 50 MB), validate its extension/signature and retain a SHA-256-named copy under `%APPDATA%/star-manager/fonts/`; return `{ ok, font: { uiFontFamily, uiFontFile, uiFontLabel } }`, `{ ok: true, canceled: true }` or an error. Importing does not save the selected setting until renderer FontFace decoding succeeds.
- `readInterfaceFont(file)`: read only a validated hash-based imported-font identifier from the app font directory, returning `{ ok, dataUrl }` or an error; arbitrary paths are rejected.
- Font selection persists as `uiFontFamily` (defaults to `Microsoft YaHei UI`), `uiFontFile` (empty for system fonts) and `uiFontLabel` (imported filename). The synchronous `startupWallpaper` bootstrap also carries these fields; normal `loadSettings` restores them again. Font changes use the existing single-object `saveSettings` IPC; there is no new backend task or HTTP route.
- `saveSettings(settings)`: save persisted app settings, including `blenderExecutablePath`, `sb3utilityExecutablePath` and `startCoverPath` (trimmed local image path for the Start page cover; empty or absent uses the bundled default). The renderer selects the cover with `selectImageFile` and reads it through the existing `wallpaper://` file protocol.
- `loadGameSetup(gameDir)`: read the game's `UserData/setup.xml` through the Electron main process.
- `saveGameSetup(gameDir, setup)`: validate and atomically write the game's `UserData/setup.xml`, retaining its `.bak` backup and synchronizing supported Unity display registry values.
- `backendRequest(route, options)`: call the Python HTTP backend.
- `backendRequest('/mods/items?...', { requestId })` opts one item-list GET into cancellation. Use a nonempty string ID of at most 128 characters, unique within the renderer session. `cancelBackendRequest(requestId)` sends a fire-and-forget cancellation scoped to the calling renderer. It aborts fetch and retry waits and returns `{ ok: false, cancelled: true }` from the original request; cancellation is not a user-facing error. Other routes and mutations are not registered for this mechanism. Destroying the renderer clears its registered reads.
- `remoteCharacterPage(pageUrl)`: use a hidden Electron page to read BepisDB `aishoujo` or `aiscenes` cards when the fixed JSON API fails.
- `downloadRemoteCharacterCard({ id, name, cardType })`: open a native Save As dialog for one BepisDB `AI` or `AISCENE` card, fetch the fixed same-host full PNG by validated type and numeric ID, verify the PNG response, then stream it to the chosen path through a temporary file. The limit is 64 MB for `AI` and 512 MB for `AISCENE`. Returns `{ ok: true, canceled: true }` on cancel or `{ ok: true, path, bytes }` on success.
- `backendBaseUrl`: backend base URL, defaulting to `http://127.0.0.1:8765`.

## Recycle bin API

- `GET /trash`: list recoverable entries under `<runtime>/trash/`.
- `POST /trash/{cards|mods}/{entry_id}/restore`: move one entry back to its recorded source path. Restored mods are re-indexed through the single-zipmod indexing flow.
- `POST /trash/{cards|mods}/{entry_id}/delete`: permanently delete one entry from the runtime recycle bin.
- `POST /trash/empty`: permanently delete all valid recycle-bin entries.
- `GET /deletion-queue`: list persisted single-mod/item deletion requests waiting for a Windows file lock to clear. Entries contain operation, retry count, last error, and the validated target payload.
- `POST /deletion-queue/retry`: attempt all queued deletions once. Successful requests are moved into the normal mod trash flow or finish the item write-back; still-locked requests remain persisted.
- `POST /trash/{cards|mods}/{entry_id}/restore` and `POST /trash/{cards|mods}/{entry_id}/delete` return `stale: true` with `ok: false` when the entry's record or payload is already missing or damaged. The renderer must refresh its list and retain the error message; a normal restore collision does not set `stale`.

## Mutation routing rule

- Single file or single object operations use direct HTTP API routes.
- Batch operations use `/tasks` and report progress through the task bridge.
- The Workbench packaging completion path is an exception: it uses the task bridge for `index_single_zipmod` so the generated archive is indexed only after the file is finalized and its progress can be shown in the Workbench.
- Website character-card Save As is an Electron-owned single-file exception: the native picker keeps the chosen destination in the main process, and Electron downloads only a fixed same-host PNG URL derived from a validated card ID. The Python backend never receives an arbitrary destination path.
- Do not add new bulk direct-HTTP mutation endpoints. Add a task type in `apps/backend/app/bridge.py`.

Examples:

- Direct HTTP: preview/export one item model, repair one zipmod, update one zipmod author, update one character card, import one item thumbnail, or delete one item.
- Task: import external resources, export selected zipmods, organize selected zipmods, bulk repair Unity3D, bulk update zipmod authors, rebuild the mod database, generate one portable card package, or run character-card batch maintenance.

## HTTP API

Implemented in `apps/backend/app/server.py`.

All JSON responses include at least `ok` unless the route serves a file. Errors return `{"ok": false, "error": "..."}` with an appropriate HTTP status.

Read and file routes:

- `GET /remote/character-page?url=https://db.bepis.moe/aishoujo?page=7` or `?url=https://db.bepis.moe/aiscenes?page=7`
  - Reads BepisDB's fixed same-host JSON card search API for one AI/HS2 character or scene page. Returns validated card metadata, `page_count`, and fixed same-host remote `cover_url` values immediately; it does not wait for cover downloads. Character cards include personality and gender; scene cards include male, female, and object counts. Both include uploader/date, downloads, votes, and size. Only HTTPS `db.bepis.moe/aishoujo` and `db.bepis.moe/aiscenes` list URLs with a positive `page` parameter are accepted; redirects are not followed. Metadata manifests are reused for 15 minutes.
- `GET /remote/character-page/image?key=&file=`
  - Serves one cover from the earlier local-cover cache format for compatibility. The optimized list path does not create new local cover files.

If the JSON API request or response fails, the Electron renderer opens the validated character or scene page in a hidden, sandboxed BrowserWindow, waits for the rendered `data-metadata` card blocks after DOM readiness, reads the numeric pagination controls as `page_count`, and returns the same card fields with the website thumbnail URLs. This fallback does not wait for all page resources to finish loading.

- `GET /health`
  - Returns backend readiness, supported task types, supported API routes, and backend source path.
- `GET /tasks`
  - Returns all in-memory task states.
- `GET /tasks/:task_id`
  - Returns one task state.
- `POST /tasks/:task_id/control`
  - Body: `{ "action": "pause" | "resume" | "cancel" }`. Pauses or resumes a remote character-card mod download task; the current `.part` file and task progress are retained while paused. `cancel` requests cancellation and removes any incomplete `.part` file before the task reaches terminal status.

Task states retain a bounded recent message window (400 entries). When older entries are dropped, `messages_truncated` reports the omitted count so the renderer can explain why the task drawer does not show the entire historical log. This prevents large database/import tasks from retransmitting an ever-growing log on every polling request.
- `GET /mods/database?game_dir=`
  - Returns mod database status and summary counts. When `game_dir` is supplied, `builtin_item_count` is counted only for that selected game directory; without it, the builtin count remains `0` so records from another installation are not presented as current.
  - Includes `database_version` (stored content version, empty for an unversioned/incomplete build), `builder_version` (current builder, initially `"1"`), and `requires_full_rebuild` (versions differ). This does not update the stored version. A missing database also returns these fields with `exists = false`.
  - Zipmod summary counts include `zipmod_error_count` for red error rows and `zipmod_warning_count` for yellow warning rows. `zipmod_total_bytes` sums the indexed `file_size` of all non-stale zipmods for the title-bar storage summary. Duplicate GUIDs are still counted in `duplicate_guid_count` for diagnostics, but the top mod-library summary displays warning/error separately rather than a standalone duplicate count.
- `GET /mods/database/changes?game_dir=&auxiliary_mod_dir=`
  - Compares indexed records with zipmods under the game `mods` directory and each optional `auxiliary_mod_dir` value. Repeat the parameter for multiple directories. Character cards are compared under the selected game directory.
  - Returns whether a rebuild is needed, change counts, and whether an automatic incremental rebuild is recommended.
  - Version mismatch in an existing database takes precedence over file scanning: returns `needs_rebuild = true`, `recommended_action = "manual_full_rebuild"`, `required_build_mode = "full"`, `reason = "database_version_mismatch"`, the three version fields above and empty `changes`; skips file traversal. Missing versions count as mismatches. `build_mod_database` enforces full mode even if a client submits incremental, and forwards the effective full mode to the character-card phase. Successful full tasks commit `database_version` only after both phases finish; failure leaves it unset for a full retry. Task `data.mode` and `stats.mode` expose the effective mode; stats also include `requested_mode`, `previous_database_version`, `database_version`, `builder_version`, `rebuild_reason`. See the [version protocol](mod_manage/mod_database_change_detection.md#数据库与构建器版本2026-11-07).
- `GET /cards/database`
  - Returns character-card database status and summary counts.
- `GET /plugins?game_dir=&search=&category=&offset=&limit=`
  - Recursively scans `BepInEx/Plugins`, `BepInEx/patchers`, and `BepInEx/core` without loading or executing DLL files. It returns DLLs with a successfully parsed `BepInPlugin` attribute and non-empty plugin GUID; ordinary dependency assemblies without that GUID are excluded.
  - Returns assembly identity/version, BepInEx plugin GUID/name/version, functional description and its source/confidence/evidence, dependencies, process restrictions, incompatibilities, assembly references, file metadata, `enabled` state, diagnostics, and summary counts. Disabled plugins are discovered from the same scan area with the `.dl_` suffix (for example `Example.dl_`) and keep the same stable `id` as their enabled DLL. Historical `.dll.disabled` files remain readable, but new disable operations never create that suffix. Descriptions prefer `AssemblyDescription`, then correlate matching `config/*.cfg` settings with `Translation/**/*.txt` labels; known-plugin and name-based descriptions are marked separately.
  - `GET /plugins/status?game_dir=` recursively enumerates DLL filename states under Plugins, patchers and core without parsing metadata or accessing SQLite. Each physical file is returned with its actual `relative_path`, normalized logical `id`, category and enabled state; active/disabled siblings can share an `id` and are both preserved for conflict detection. The start page indexes the inventory by scan area and exact logical filename to support arbitrary subdirectories; multiple matches disable that switch and expose their paths. Toggles submit the discovered path. See the start-layout record dated 2026-11-07.
  - The plugin library contains only DLLs with a valid `BepInPlugin` GUID. The maximum page size is 1000.
  - Results are cached in the shared SQLite database. A fingerprint of plugin DLLs, config files, and translation files invalidates stale entries automatically. Pass `refresh=1` to force a complete rescan.
- `GET /mods/zipmods?offset=&limit=&author=&status=&usage=&mod_type=&guid=&zipmod_id=&sort_by=&sort_order=`
  - `mod_type` accepts empty (all), `normal`, `uncensor`, `shader`, or `studio`. It matches the indexed `mod_types` array before counting and paging. Values are trimmed and case-normalized, and unsupported values act as all types. It combines with author, status, usage, and GUID filters. Unclassified `[]` rows appear in all-types only. Filtering uses the database index.
  - `mod_types` contains `"normal"` (普通模组), `"uncensor"` (解码模组), `"shader"` (着色器模组), or `"studio"` (工作室模组). Manifest top-level `KK_UncensorSelector` identifies uncensor. `MaterialEditor` / `AI_MaterialEditor` / `HS2_MaterialEditor` identify shader. Uncensor and shader can coexist. Builder version `3` assigns `studio` to archives with exclusively valid Studio item or Studio map registrations. Earlier databases require a full rebuild. See [classification](mod_manage/mod_database_design.md#工作室模组2026-11-25构建器版本-3).
  - Each row includes `visibility`: `public` (an active valid GUID exists in the read-only remote catalog), `private` (no matching GUID), or empty (not compared). Full and incremental builds, including unchanged-file builds, refresh this field; single-mod indexing refreshes only its target. Missing/corrupt catalogs preserve previous values. Build stats include `remote_visibility` (`status: ok`, `public`, `private`, `updated`; or `status: unavailable`, `error`, `updated: 0`) and `stats.timings.remote_visibility_ms` for full/incremental builds. This uses the existing remote index snapshot and does not fetch or upload data.
  - Returns paged zipmod rows. `author` uses case-insensitive substring matching; `status` may be `normal`, `abnormal`, `warning`, `error`, `manifest_author`, `read_error`, `unity3d_missing`, `unity3d_in_game`, `unity3d_not_in_mod`, `unity3d_uncompressed`, `thumbnail`, `duplicate_zipmod`, or empty. `usage` may be `used`, `unused`, or empty, based on character-card dependencies.
  - `sort_by` accepts `guid` (default), `name`, `author`, `version`, `created_at` (first indexed time), `item_count`, `file_size`, or `scanned`. `sort_order` accepts `asc` (default) or `desc`. Each order uses the row ID to break ties before paging. Unknown fields fall back to `guid` and unknown directions to `asc`.
  - `author_missing=1` (or `true`) selects empty/whitespace-only authors and takes precedence over `author`. `author=未知作者` now matches the actual stored name instead of selecting missing authors. The mod/item dropdown labels this separate empty-author option `未填写作者`.
  - Each row includes `author_missing`, a boolean computed from the stored author after trimming whitespace. The renderer uses this flag for missing-author warnings because the display value `author` falls back to `未知作者` when empty. A stored non-empty value such as `未知作者` or `位置作者` does not itself cause a warning.
  - Each row retains compatibility summary fields `unity3d_compression` (single type or empty when dependencies differ) and the corresponding `unity3d_uncompressed_count`, `unity3d_lzma_count`, `unity3d_lz4_count`, `unity3d_other_count`, and `unity3d_unknown_count` values. The classification uses actual UnityFS data-block flags from block-info; the archive header's directory-info compression is not treated as the whole bundle's compression. `lzma` is reported separately; `other` currently includes UnityFS data flag 4 (LZHAM), flags 5–63 reserved/custom values, and legacy UnityRaw/UnityWeb formats whose compression flag layout cannot be parsed by the UnityFS reader. These describe Unity Bundle block compression inside referenced Unity3D files; they do not describe the outer ZIP member compression.
  - `guid` performs an exact case-insensitive manifest GUID lookup and is used by Workbench after packaging to locate the corresponding mod row.
  - `normal`: `scan_status = ok`, author is present, no duplicate GUID, no thumbnail issue items, no missing/error Unity3D, and no `in_game`/`not_in_mod` Unity3D references. A resource supplied by another zipmod is usable, but remains a warning because it is outside the current zipmod.
  - `warning`: empty author, external `MainAB`/non-public `TexAB` resources in game `abdata` or another zipmod (`unity3d_not_in_mod_count > 0`), uncompressed Unity3D dependencies (`unity3d_uncompressed_count > 0`) when `item_count > 0` and `file_size / item_count > 10 MiB`, duplicate GUID, or thumbnail issue items. A zero-item mod does not participate in the average-size check. `TexAB` and `MainAB` under `abdata/chara/00`–`60` are treated as shared game resources and do not create this warning.
  - `error`: missing manifest, missing required item `MainAB` Unity3D resource, any referenced `MainAB`/`TexAB`/`ThumbAB` Unity3D with `read_status = unreadable`, item Unity3D error, or `unity3d_missing_count > 0`. A missing `TexAB` alone is ignored.
  - `read_error`: the zipmod scan cannot read a manifest GUID, including missing `manifest.xml`, invalid manifest XML, missing/empty `<guid>`, or unreadable/bad zip files.
  - `thumbnail`: at least one parsed item has `thumbnail_status` empty or not `ready` / `ok`. Missing thumbnail-only resources are represented here; a present but unreadable `ThumbAB` Unity3D is a Unity3D error under the dependency read rule.
- `GET /mods/zipmods/authors`
  - Returns distinct zipmod authors.
- `GET /mods/zipmods/:id/unity3d-dependencies`
  - Returns the Unity3D files referenced by that zipmod's parsed items. Each row contains only the file name (`name`), compression (`none`, `lzma`, `lz4`, `other`, or `unknown`), and read state (`readable`, `unreadable`, or `missing`); a missing Unity3D file is `missing`, while a present but damaged, protected, or unrecognized file is `unreadable`. Paths are intentionally omitted from this display endpoint.
- `GET /mods/zipmods/:id/diagnostics`
  - Returns diagnostics for one zipmod. Missing and external Unity3D issues expose the referenced bundle path in `path` and the CSV fields that reference it in `reference_fields` (`MainAB`, `TexAB`, or both). `affected_count` counts affected items, including an item whose two fields reference the same bundle only once.
- `GET /mods/zipmods/:id/duplicate-analysis`
  - Re-parses the primary and duplicate zipmod files for one GUID and returns version, file size, modified time, item completeness, Unity3D status, thumbnail issues, and item-set differences to help decide which duplicate to keep.
- `GET /mods/zipmods/:id/manifest`
  - Returns editable `manifest.xml` fields for one zipmod.
  - `uncensor_entries` contains the current archive's `KK_UncensorSelector` registrations in manifest order. Each entry has `role` (`body`, `penis`, or `balls`), `guid` (original case), and `name` (`displayName`, or an empty string). Entries require a nonempty resource GUID and are separate from the item index.
  - The returned indexed `zipmod` object, also used by manifest/write-back responses, includes the same `mod_types` array. Reading this endpoint does not backfill classification into an old database.
- `GET /mods/items?offset=&limit=&zipmod_id=&search=&kind=&author=&status=&usage=&source=&game_dir=&include_total=&locate_source=&locate_guid=&locate_slot=&locate_local_slot=`
  - Also accepts `author_missing=1` (or `true`), with the same precedence and whitespace handling as zipmod queries; builtin items are excluded in this mode. Ordinary `author` values, including `未知作者`, use exact author matching. Filter-based bulk error-item deletion carries this independent flag through its task payload, keeping count and mutation targets consistent.
  - Returns paged item rows. The existing default `source=mod` returns only `mod_items`; `source=builtin` returns `builtin_items` for the supplied selected `game_dir`; `source=all` merges both sources with stable source metadata. `status` may be `ready`, `error`, `thumb`, or empty. `error` covers items with parse errors, missing required `MainAB` Unity3D files, or missing original-game resources; missing `TexAB` alone does not create item error status. `usage` may be `used`, `unused`, or empty, based on character-card dependencies; builtin rows are excluded from usage-filtered results because their card association is resolved on demand rather than stored as `mod_item_id`.
  - Map `kind` filters: `__map_game_filter__` matches `__game_map_scene__` and `__game_studio_map_scene__`; `__map_studio_filter__` matches `__map_scene__` and `__game_studio_map_scene__`. The existing `__map_filter__` continues to match all three variants for compatibility. Each filter respects `source`, so builtin maps appear only with `source=builtin` or `source=all` and a selected `game_dir`.
  - `include_total` defaults to `1`; when set to `0`, the response omits the full count (`total: null`) and fetches one extra row to report `has_more`, which is the preferred mode for incremental scrolling after the first page.
  - When `locate_source=mod`, `locate_guid` and `locate_slot` locate a mod item by `GUID + kind + CSV slot`; when `locate_source=builtin`, `locate_local_slot` locates a builtin item by `kind + localSlot`. The request keeps all regular filters and returns the page containing the exact match, plus `locate: { found, index, offset, source, id }`. It does not modify or persist any filter value. If the exact item is excluded by the current filters, `locate.found` is `false`.
  - Builtin rows include `source_type: "builtin"`, `source_label: "游戏本体"`, `game_dir`, `category_no`, `source_path`, original resource references, and the cached thumbnail URL. They never expose a zipmod GUID or zipmod ID. H-point maps use `category_no: "__game_map_scene__"`, `item_domain: "map"`, and additionally return `map_no`, `map_state`, `is_outdoors`, `h_point_count`, `h_point_list_status`, and `mapinfo_source`.
  - Item display status is derived in the renderer: `error` for parse errors or `unity3d_status` `missing/error`; `thumb` for parsed items whose main Unity3D resource is usable but whose `thumbnail_status` is not `ready` / `ok`; `ready` when both the item and thumbnail are usable.
  - Item `unity3d_status` checks the current zipmod first, then game `abdata`, then the indexed contents of other zipmods. Missing `TexAB` is tolerated. A resource outside the current zipmod uses `not_in_mod`; `unity3d_source` is `game_abdata` or `other_zipmod`. Public `abdata/chara/00`–`60` resources are treated as shared. Every CSV-referenced `MainAB`, `TexAB`, and `ThumbAB` is checked in `zipmod_unity3d_dependencies`; any present but unreadable dependency promotes the item to `unity3d_status = error`, regardless of whether it is also used as `MainAB`. Diagnostics list every affected unreadable Unity3D reference. Missing thumbnail-only resources remain thumbnail issues. Diagnostics for an `other_zipmod` provider expose `reference_count` and choose `copy_from_other_zipmod` when provider items still reference the file, otherwise `move_from_other_zipmod`; the repair route transfers the archive member and refreshes affected records.
  - The renderer uses the returned `total` to establish a sparse virtual item range. It loads the first and visible pages into indexed slots, displays lightweight placeholders for unresolved slots, and prefetches remaining pages in the background. This keeps the backend query paged while the grid/table scrollbar represents the complete filtered result; thumbnail bytes remain viewport-lazy.
  - Viewport changes cancel in-flight pages farther than one page outside the visible/overscan range. Foreground pages take priority; single-request prefetch starts after 500ms idle and stops when leaving the item browser. Closing the HTTP read connection propagates to a SQLite progress callback and per-row checks; cancelled requests do not return a response or keep retrying. There is no new mutation/cancel HTTP endpoint. Database initialization, lock waits and individual filesystem calls are not guaranteed to be immediately interruptible.
- `GET /mods/items/filters?game_dir=`
  - Returns item filter options across the indexed mod and builtin item sources. When `game_dir` is supplied, builtin Kind options and the `游戏本体` author option are limited to that selected game directory; without it, builtin options are aggregated across indexed game directories.
- `GET /mods/thumbnails?path=`
  - Serves a cached thumbnail file from the backend thumbnail cache.
- `GET /mods/zipmods/:id/cover`
  - Returns the first available cached thumbnail from the local ZIPMOD's indexed items ordered by item record ID. The response is revalidated using the existing file ETag. Returns 204 when the ZIPMOD has no available cached thumbnail.
- `GET /mods/items/:id/thumbnail`
  - Serves one item's thumbnail and lazily rebuilds the runtime cache from its source zipmod when the indexed cache path is empty or unavailable. Failed extraction updates the item's thumbnail status and returns an error.
- `GET /mods/models/:file.glb`
  - Serves a generated GLB from the runtime model-preview cache. Model files are generated on demand and are disposable runtime data.
- `POST /mods/items/:id/model-preview`
  - Generates a disposable GLB for a mod item ID or a builtin map ID in the form `builtin:<database_id>`. Builtin map previews read the indexed game's `main_ab` directly and do not modify the game directory.
- `GET /mods/mannequin/body.fbx`
  - Serves the bundled mannequin FBX used as the clothing preview reference model.
- `GET /library/cards/tree?game_dir=`
  - Returns the character-card folder tree. Timing data includes index loading, directory scan, total count, PNG candidates, marker checks, and `marker_directory_count`; when indexed file signatures differ, only affected directories use marker checks while unchanged directories keep indexed counts.
- `GET /library/cards/changes?game_dir=&path=`
  - Compares the direct AIS cards in the selected folder with the indexed file-size and nanosecond-modification-time signatures. Returns added, removed, and modified counts plus `added_paths`, `removed_paths`, and `modified_paths` relative to `UserData/chara`; it does not rebuild the card database.
- `GET /library/cards/duplicate-clothing?game_dir=&threshold=&min_dependency_count=&min_shared_count=&include_accessories=0|1`
  - Reads indexed character-card dependencies and returns exact or near duplicate groups using `0.7 × Jaccard + 0.3 × coverage`. The endpoint is read-only; cleanup uses the existing `bulk_delete_character_cards` task and recycle-bin flow.
- `GET /library/cards?game_dir=&path=&scope=&tag=&offset=&limit=`
  - Returns direct AIS card files under one card folder by default. The renderer requests the complete lightweight list for each scope by omitting `limit`. Callers may still set `offset` and `limit`. Both forms return `total`, `has_more`, and timing fields. `scope=library` recursively returns cards under `UserData/chara`, excluding `navi`, and an optional `tag` narrows the recursive result. For unfiltered recursive listings, the lightweight SQLite index is queried for all returned rows. Full card parsing belongs to the detail endpoint. Tag comparison is case-insensitive. When the card database contains a current row for a returned file, each card also includes item-level `dependency_count` / `missing_count` and unique unresolved-ModID `missing_mod_count`. Unindexed cards return `null` for these fields.
  - The renderer always fetches the library list without `tag`, then applies tag/favorite/dependency filters to the already loaded rows locally. The list endpoint's `tag` parameter remains available for other callers; it may examine the complete library before returning matching rows.
- `GET /library/cards/detail?game_dir=&path=`
  - Returns one character-card profile plus parsed dependency information, resolved against indexed zipmods and mod items when available.
- `GET /library/cards/missing-mods?game_dir=&path=`
  - Compares one AIS character card's unresolved GUID dependencies—including missing local zipmods and local zipmods whose specific item is not indexed—with the read-only remote index at `backend/runtime/remote/remote_zipmod_index.sqlite`.
  - Returns GUID groups split into `available`, `unavailable`, and `local_item_missing`. An `available` group has remote candidates and can be installed; an `unavailable` group has no valid remote manifest; `local_item_missing` means the local zipmod exists but its specific item is not indexed, so it is shown for diagnosis and cannot be installed through this endpoint.
- `GET /library/cards/image?game_dir=&path=`
  - Serves the visible PNG at its stored resolution through the `IEND` chunk for both grid and detail views. The legacy `original=1` parameter remains accepted.
- `GET /library/clothes/tree?game_dir=`
  - Returns the independent `UserData/coordinate` clothes-card tree. The first response uses fast PNG candidate counts while a backend background job validates all coordinate PNG envelopes; the frontend refreshes this tree while `indexing=true`, then the `count` values become exact `is_valid=1` clothes-card counts. The candidate phase is intentionally not marked in the tree UI. These files are never inserted into the character-card SQLite index. Clothes-card validity is stored separately in the disposable runtime SQLite index `clothes_card_index.sqlite`.
- `GET /library/clothes?game_dir=&path=&offset=&limit=`
  - Returns indexed-valid clothes cards in one coordinate folder. The renderer omits `limit` and automatically refreshes the list while `indexing=true`. Other callers may set `offset` (default `0`) and `limit` (maximum `240`). During indexing, `total=null`, `candidate_total` contains the PNG candidate count, and `has_more=true`. After indexing, `total` is the exact valid card count and `total_is_candidate=false`.
  - List rows include only files whose size, `mtime_ns`, and parser version match an index row with `is_valid=1`. Unknown or changed files are checked in a bounded current-page window using lightweight envelope validation; invalid PNGs are stored as `is_valid=0` and are never returned. Once the directory is stable, ordering and pagination are executed by the SQLite index instead of rebuilding the complete page in Python. Full card metadata parsing remains deferred to `/library/clothes/detail`.
- `GET /library/clothes/detail?game_dir=&path=`
  - Returns one clothes-card envelope summary, clothing/accessory part summaries, UAR records, and KKEx plugin identifiers.
- `GET /library/clothes/missing-mods?game_dir=&path=`
  - Resolves one AIS clothes card's unresolved GUID dependencies against the same read-only remote index used by character cards. The result uses the same `available`, `unavailable`, and `local_item_missing` group states and never offers a download for a local zipmod whose specific item is missing.
- `GET /library/clothes/image?game_dir=&path=`
  - Serves the existing clothes-card cover through the PNG `IEND` chunk. The image is served with HTTP immutable caching and an ETag.
- `GET /library/scene/tree?game_dir=`
  - Returns the `UserData/studio/scene` scene-card directory tree and direct PNG counts. The tree and files are kept separate from both the character-card database and the clothes-card index.
- `GET /library/scene?game_dir=&path=&offset=&limit=`
  - Returns metadata for verified scene cards. It reuses the directory tree's in-memory scene marker and cover boundary checks for unchanged files. The renderer omits `limit` to load the entire folder. The optional `limit` is capped at `240`.
- `GET /library/scene/detail?game_dir=&path=`
  - Returns one scene-card file's metadata after validating that the path remains inside `UserData/studio/scene`. On demand, parses the `StudioNEOV2` scene payload and scene-level `KKEx`/UniversalAutoResolver `mapInfoGUID`, `itemInfo`, and `patternInfo`, then resolves scene-map records against zipmods and scene-item/pattern records against indexed mod items. The response includes `scene_marker`, `plugin_ids`, `dependencies`, and `dependency_count`; embedded character-card data and unrelated scene object settings are not merged into this dependency list.
- `GET /library/scene/missing-mods?game_dir=&path=`
  - Compares one scene card's unresolved map/item/pattern GUID dependencies with the read-only remote index at `backend/runtime/remote/remote_zipmod_index.sqlite`. It returns GUID groups split into `available`, `unavailable`, and `local_item_missing`, including usage counts and scene dependency locations. A remote candidate means the manifest GUID is available; after installation, the scene detail endpoint rechecks the exact item/pattern `Slot` and `LocalSlot` against the local index. A local zipmod with a missing scene item remains `local_item_missing` and is not offered for download.
- `GET /library/scene/image?game_dir=&path=`
  - Reuses the scene marker and cover boundary checks for the current file signature and serves the existing cover through the PNG `IEND` chunk.

Direct mutation routes:

- `POST /plugins/toggle`
  - Body: `{ "game_dir": "D:\\HS2", "relative_path": "BepInEx/Plugins/Pack/Example.dll", "enabled": false }`
  - Enables or disables one plugin by renaming only its DLL: disabling replaces the `.dll` ending with `.dl_`, enabling restores `.dll`. Historical `.dll.disabled` and interim `.dll.dl_` files may be read and are migrated to `.dl_` when a disable operation is requested. The backend accepts only files inside a configured BepInEx plugin scan area, never overwrites an existing target, and returns the new `enabled` state and relative path. The game must be restarted for the change to take effect.
- `GET /game/special-settings?game_dir=`
  - Returns the start-page states for the BepInEx console and experimental Bleeding Edge Modpack mode.
- `POST /game/special-settings/toggle`
  - Body: `{ "game_dir": "D:\\HS2", "key": "console" | "experimental", "enabled": true }`.
  - `console` changes only `[Logging.Console] Enabled` in `BepInEx/config/BepInEx.cfg`. `experimental` creates/removes `BepInEx/LauncherEN/ilikebleeding.txt` and reversibly moves `Sideloader Modpack - Bleeding Edge` between `mods` and `mods.experimental`; existing destinations are never overwritten.
- `POST /tools/sims4/package-fbx`
  - Body: `{ "package_path": "E:\\Mods\\item.package", "target_dir": "D:\\Exports", "blender_executable_path": "D:\\Blender\\blender.exe" }`. `blender_executable_path` is optional; omitting it keeps static-FBX compatibility.
  - Reads one Sims 4 DBPF package, groups GEOM resources by instance ID, selects only the highest-vertex LOD0 resource in each group, and writes binary FBX 7.4 files into a new collision-safe output folder.
  - Scales source positions by `10.0` and declares the same Y-up, +Z-front, centimeter FBX convention used by the HS2 reference body. Blender consequently imports the mesh at the HS2 model's world scale and Z-up/-Y-front orientation.
  - Decodes every supported DXT5 RLE2 resource to an external PNG under `textures/`. Each FBX references the PNG whose resource index is nearest to its selected GEOM as the default diffuse swatch; all remaining swatches are retained for manual replacement.
  - Before FBX writing, combines matching diffuse-swatch alpha coverage and removes triangles whose primary UV is transparent in every matching swatch. Orphaned vertices, normals, and UV entries are compacted. Each export reports `removed_untextured_vertices`, `removed_untextured_triangles`, and `alpha_coverage_filter`; the response also includes `removed_untextured_triangle_count`.
  - Supports GEOM versions `0x05`, `0x0C`, `0x0D`, `0x0E`, and `0x0F`. It parses usage 4/5 vertex channels as four bone indices and four byte-normalized weights, accounts for the additional four-byte pre-TGI field in `0x0F`, reads the bone-hash palette, and compacts both channels together with vertices when alpha filtering removes faces.
  - When Blender is configured, launches it headlessly and imports only the bundled `ts4_reference_rig.fbx`. TS4 bone names are matched to GEOM hashes with lowercase FNV32 and used temporarily to bind the source weights. The `.blend` source and an HS2 skeleton template are not required at runtime.
  - The template starts in TS4 A-pose (measured shoulder-to-elbow drop about `44.9°`). Blender rotates both upper-arm chains and the evaluated mesh to the HS2 horizontal shoulder/elbow/wrist reference, then translates each complete arm chain horizontally toward the torso by `6%` of its upper-arm length. This preserves level arms without introducing an inward angle. It then removes the Armature, all vertex groups, and Armature modifiers before exporting only the mesh.
  - After pose/geometry processing, Blender rebuilds MikkTSpace tangent/binormal for every UV channel, including exports without source skin data. Valid source normals and all UV coordinates are retained; custom normals are rebuilt only if they produce invalid tangent vectors. Each binary FBX layer is checked for its UV name, corner count, mapping, finite components and nonzero length before atomic replacement; failures return an error. UV coordinates are not regenerated.
  - Response and manifest include `tangent_space_model_count`. Each export records `tangent_space_rebuilt`, `tangent_space_verified`, `tangent_space_normals_rebuilt`, and `tangent_uv_layers` (`name`, `degenerate_uv_faces`, `vector_count`, `invalid_count`). Without Blender, count is zero, flags are false, and the success message explicitly reports that tangent reconstruction was skipped.
  - Returns `texture_count`, `t_pose_model_count`, `rigged_model_count: 0`, textures with absolute paths and dimensions, plus exported model paths and each model's `default_texture`. T-pose exports report `t_pose_baked: true`, `skin_data_removed: true`, `skeleton_bones: 0`, `weighted_bones: 0`, the source bone/group counts removed during processing, source/target arm-drop angles, and the proportional/actual arm-chain inward offset.
  - The final FBX contains no skeleton, skin weights, blend shapes, or animation while retaining the existing HS2-aligned scale, position, axes, materials, UVs, and external PNG texture references. Without Blender it returns an unposed static FBX with `t_pose_baked: false`.
- `POST /workbench/unity3d/assets`
  - Body: `{ "path": "D:\\path\\to\\resource.unity3d" }`.
  - Reads one local Unity3D with UnityPy and returns likely `MainData` GameObject candidates (preferring renderable roots) when the GameObject has an `Animator` component. For older files where the native Animator component cannot be exposed, it falls back to renderer hierarchy roots only; it never returns every bone GameObject. `game_object_candidates` follows the same rule, while `game_object_names` remains the complete name list for validation and `texture_candidates` contains `Texture2D` names. This is a read-only inspection route used before the Electron-owned CSV/resource write.
- `POST /workbench/unity3d/duplicate`
  - Body: `{ "path": "D:\\path\\to\\resource.unity3d", "selected_path_id": 123, "selected_asset_file": "CAB-...", "selected_name": "source_obj", "new_name": "copy_obj" }`.
  - Creates a derived Unity3D with the selected GameObject subtree duplicated and its local Mesh, Material, Texture2D, Texture3D, and Cubemap references cloned and remapped. Shared bones and shaders remain shared. The response returns the derived path, the new object identity, candidate lists, and duplicated object/resource counts; Electron performs the final project write-back.
- `POST /workbench/unity3d/preprocess`
  - Body: `{ "path": "D:\\path\\to\\resource.unity3d", "operation": "keep_selected", "selected_path_id": 123, "selected_asset_file": "CAB-...", "selected_name": "source_obj" }`.
  - For `keep_selected`, removes every GameObject outside the selected object's hierarchy, including independent Animator roots, and returns a disposable derived Unity3D. Electron uses this route because `AnimatorEditor` can only edit the currently opened Animator and cannot remove sibling Animator roots.
- `POST /workbench/unity3d/model-preview`
  - Body: `{ "unity3d_path": "D:\\path\\to\\resource.unity3d", "main_data": "item_obj", "kind": "1" }`.
  - Generates a disposable cached GLB for the named `MainData`, embedding referenced material textures and returning the same URL/half-model/mannequin shape used by the mod-library preview. The Electron IPC caller resolves `unity3d_path` inside the validated Workbench project before calling this route. The cache key includes the source path, size, modification time, `MainData`, and `Kind`, so resource or texture replacement produces a fresh preview.
- `POST /workbench/unity3d/thumbnail`
  - Body: `{ "path": "D:\\path\\to\\resource.unity3d", "texture": "preview" }`.
  - Reads a project-local Unity3D thumbnail without modifying the project and returns a PNG data URL. The Electron IPC caller validates the source path inside the Workbench project's `abdata` directory before calling this route.
- The legacy `/workbench/unity3d/unique-cab` route is not exposed. `/workbench/unity3d/duplicate`, `/workbench/unity3d/preprocess` and `/workbench/unity3d/import-texture` are backend-owned UnityPy mutations; other Workbench Unity3D writes still go through Electron IPC and the configured `SB3UtilityScript.exe`.
- `GET /workbench/template-items`
  - Query: `offset`, `limit`, optional `search`, `author`, and `kind`. The normal `author` filter is case-insensitive and matches author-name fragments; `未知作者` continues to mean items whose author is empty.
  - Returns paginated non-map database items whose `MainAB` points to a Unity3D with database status `in_mod` or `not_in_mod`. The response includes the source item name, mod, Unity3D reference, source `MainData`, and thumbnail URL when available. This is a read-only picker source for the workbench template editor.
- `POST /mods/zipmods/:id/repair-unity3d`
  - Body: `{ "path": "optional unity3d reference path" }`
  - Repairs one zipmod by moving a repairable item `MainAB` or external non-public `TexAB` Unity3D file from the game directory into the zipmod. When the source is another zipmod, the endpoint copies the archive member if provider items still reference it, otherwise moves the member out of the provider archive. Missing `TexAB` and `TexAB` under shared `abdata/chara/00`–`60` do not enter this repair flow. Thumbnail-only `ThumbAB` issues are repaired through thumbnail import, not this endpoint.
  - When `path` is `__unity3d_uncompressed__`, the endpoint uses LZMA to rebuild every readable, currently referenced uncompressed UnityFS format 6 member in the zipmod, atomically rewrites the archive, and rescans its database record. The response includes `repacked`, `skipped`, `size_before`, `size_after`, `size_delta`, `size_saved`, and `size_change_percent`; unsupported or unreadable members are skipped, and an archive is left unchanged when no member can be repacked.
- `POST /library/cards/export-coordinate`
  - Body: `{ "game_dir": "D:\\HS2", "path": "female/card.png", "name": "optional name", "output_dir": "optional custom directory" }`.
  - Extracts the selected character card's current `Coordinate` and converts coordinate-scoped KKEx data. When `output_dir` is empty, it writes under `UserData/coordinate/female` or `male`; otherwise it writes directly to the configured existing directory.
  - This is a single-card direct mutation. Existing files are never overwritten; a numeric suffix is added on filename collisions.
- `POST /library/cards/set-navi`
  - Body: `{ "game_dir": "D:\\HS2", "path": "female/card.png", "slot": "navi | sitri" }`
  - Copies one validated character card to the selected navigation-card slot under `UserData/chara/navi`.
- `POST /library/cards/delete`
  - Body: `{ "game_dir": "D:\\HS2", "path": "female/card.png" }`.
  - Validates one AIS character card, moves the PNG into `runtime/trash/cards`, removes its character-card index row and disposable preview cache, and returns the trash entry ID. The source file is not permanently deleted; restoration and permanent deletion are handled by the trash routes.
- `POST /library/cards/move`
  - Body: `{ "game_dir": "D:\\HS2", "path": "female/Old/card.png", "target_directory": "female/New" }`.
  - Moves one validated AIS character card within its `female` or `male` directory branch and updates its indexed paths. Filename collisions return an error. Moving to the same folder returns `skipped: true`.
- `POST /mods/zipmods/:id/update-author`
  - Body: `{ "author": "Author name" }`
  - Updates one zipmod `manifest.xml` author.
- `POST /mods/zipmods/:id/manifest`
  - Body: `{ "fields": { "name": "...", "version": "...", "author": "..." } }`
  - Updates editable `manifest.xml` core fields. GUID is read-only.
- `POST /mods/zipmods/:id/cleanup-duplicates`
  - Body: optional `{ "duplicate_ids": [1, 2] }`
  - Cleans duplicate zipmod files for one primary zipmod GUID. When `duplicate_ids` is provided, cleanup is limited to those duplicate records.
- `POST /mods/zipmods/:id/promote-duplicate`
  - Body: `{ "duplicate_id": 1 }`
  - Deletes the current primary zipmod and promotes the selected duplicate file to the primary record when backend safety checks pass.
- `POST /mods/zipmods/:id/merge-duplicate`
  - Body: `{ "duplicate_id": 1 }`
  - Merges a selected duplicate into the current primary zipmod when backend comparison rules allow it.
- `POST /mods/zipmods/:id/delete`
  - Deletes one zipmod file and related database records. On a Windows sharing violation, returns `ok: true`, `queued: true`, and `pending_delete_id`; the source file and database record remain until the persisted deletion queue can move it into `runtime/trash/mods`.
  - Cloud uninstall uses the installed row's `local_zipmod_id` and supplies `expected_install: { game_dir, guid, version }`. The current indexed file must match the selected game directory, GUID and version. A queued uninstall also keeps the original file path.
- `POST /mods/items/:id/import-thumbnail`
  - Body: `{ "image_path": "D:\\path\\image.png" }` for an external PNG, or `{ "image_data": "data:image/png;base64,..." }` for a screenshot captured from the 3D preview. Screenshot payloads are validated as PNG, capped at 2 MB decoded size, and passed through a short-lived runtime file before using the same single-item import path.
  - Imports one thumbnail into the source zipmod and updates the item CSV fields.
  - Studio items use the current 3D preview screenshot (`image_data`, PNG data URL) from the single-item tool. Their dedicated branch writes `abdata/studio_thumbnails/<group:D8>-<category:D8>-<slot:D8>-<GUID hash:X8>.png`, preserves Studio CSV and all other item records/caches, and updates the source zipmod size/mtime plus the target thumbnail fields. Existing previews can be replaced. The response includes the unchanged item ID, full Studio metadata, and a fresh `thumbnail_url`; the renderer updates its row and detail in place. Stale sources, ambiguous IDs, malformed PNGs, and concurrent index changes are rejected.
- `POST /mods/items/:id/export-thumbnail`
  - Body: `{ "target_dir": "D:\\thumbs" }`
  - Exports the selected item's cached thumbnail PNG to a chosen directory.
- `POST /mods/items/:id/model-preview`
  - Reads the selected item's `MainAB` Unity3D resource with UnityPy, locates the GameObject named by CSV `MainData`, and converts only Renderer meshes below that object to a cached GLB. If `MainData` is empty or cannot be found, the converter explicitly falls back to the meshes in the complete MainAB; a matched MainData tree with no renderable mesh returns an error instead of showing unrelated objects. Standard color, base-color texture, normal texture, metallic, roughness, and basic transparency properties are mapped to glTF PBR; proprietary game shaders use this standard-material fallback. A textured proprietary material whose color alpha is zero is treated as texture-driven rather than fully invisible, while transparency present in the texture itself is preserved. This is a read-only, single-item operation; it does not modify the source zipmod.
- `POST /mods/items/:id/open-unity3d`
  - Prepares the selected item's `MainAB` Unity3D file for opening. If the file is inside the zipmod, the backend extracts a cache copy under the runtime directory; if it is only in the game `abdata`, the existing file is used. The renderer then passes the resulting path to Electron, which launches the configured SB3Utility executable with that path as its argument. This operation does not export or add skeleton/skin data.
- `POST /mods/items/:id/export-unity3d`
  - Body: `{ "target_path": "D:\\Exports\\item.unity3d" }`
  - Copies the selected item's `MainAB` Unity3D resource to the user-selected target file. Resources inside a zipmod are read from the archive; resources only in the game `abdata` are copied from the existing file. The source zipmod, CSV, game `abdata`, and database record are never modified. This is a single-object direct HTTP mutation with copy semantics, not a batch task.
- `POST /mods/items/:id/delete`
  - Deletes one item row from its source zipmod; if it was the final item, moves the now-empty zipmod into `runtime/trash/mods` before removing the zipmod database records. If zipmod rewriting or final-file moving encounters a Windows sharing violation, returns `ok: true`, `queued: true`, and `pending_delete_id`; the item remains indexed until a later retry completes the same operation.

## Game item probe bridge

The item browser uses the existing `StarManager.GameItemProbe` BepInEx plugin through a fixed backend proxy. The proxy only forwards these allow-listed loopback calls to `127.0.0.1:${STAR_MANAGER_GAME_ITEM_PROBE_PORT:-7880}`; it is not a general HTTP forwarder:

- `GET /game-item-probe/status`
  - Returns the plugin catalog status in `data`. When the plugin is not reachable, returns `ok: false` with `error_code: "probe_unavailable"`.
- `GET /game-item-probe/current`
  - Optional query: `game_dir=<selected HS2 directory>`; the renderer passes the current game directory so original-item thumbnails are resolved against the correct installation.
  - Returns the current character-maker identity and hair/clothing/face/body/accessory state in `data`; `data.characterName` is the name from `ChaFile.parameter.fullname`, while `data.characterFileName` remains the loaded character-card file name. Entries are exposed in `data.hairs`, `data.clothes`, `data.faces`, `data.bodies`, and `data.accessories`.
  - The backend enriches modded entries with `thumbnailUrl` when their resolver record uniquely matches one non-stale `mod_items` row by `GUID + CategoryNo + CSV slot`; native entries use `game_dir + CategoryNo + localSlot` to match `builtin_items`. Ambiguous mappings and missing thumbnail caches omit the image URL.
- `GET /game-item-probe/context`
  - Returns the current game context from the probe: `scene` is `editor`, `hscene`, or `none`; `editor` describes the current character-maker character; `hscene.females` and `hscene.males` list non-empty H-scene slots with `characterIndex`, `characterId`, `sex`, `characterName`, and `characterFileName`. Each character also contains a `current` object with the same `source`, identity, `coordinateName`, `hairs`, `clothes`, `faces`, `bodies`, and `accessories` fields as `/game-item-probe/current`. Counts are returned as `femaleCount`, `maleCount`, and `totalCount`. The backend enriches all nested current items with the same unique mod/builtin `thumbnailUrl` lookup used by `/game-item-probe/current`.
- `GET /game-item-probe/command?id=<command_id>`
  - Returns one queued command state in `data`; the plugin states are `queued`, `executing`, `succeeded`, `failed`, and `expired`.
- `POST /game-item-probe/apply`
  - Body for clothing: `{ "type": "clothes", "guid": "mod.guid", "categoryNo": 240, "slot": 1 }`. To target a character in an active H scene instead of the character maker, add `target: "hscene"`, `sex` (`0` male or `1` female), and `characterIndex` (the index in `HScene.GetMales()`/`GetFemales()`), for example `{ "type": "clothes", "target": "hscene", "sex": 1, "characterIndex": 0, "categoryNo": 240, "localSlot": 100008284 }`. `targetCharacterId` may be used instead of `characterIndex`; if both are supplied they must identify the same character. H-scene targets accept the same single-item `clothes`, `hair`, `face`, `body`, and `accessory` types as the editor target and call the corresponding native `ChaControl` update method without card/coordinate reload. `type: "card"` uses a separate full-card H-scene flow described below.
  - Body for hair: `{ "type": "hair", "guid": "mod.guid", "categoryNo": 300, "slot": 1, "hairSlotNo": 0 }`; the only valid mappings are `300→0` (HairBack), `301→1` (HairFront), `302→2` (HairSide), and `303→3` (HairOption).
  - Body for H-scene map replacement: `{ "type": "map", "target": "hscene", "mapNo": 30, "mainAB": "...", "mainData": "...", "manifest": "abdata", "itemId": "..." }`. For builtin maps, `mapNo` is the `Map Selector Lite`/`Manager.BaseMap` map key. For `Map_kPlug.csv` or author-scoped `Map_*.csv` rows, the first column is commonly the placeholder `0`; the probe resolves the runtime key from `mainAB/mainData` against `Manager.BaseMap.infoTable` and only uses `mapNo` as a fallback. The probe invokes `Manager.BaseMap.Change` on Unity's main thread, waits for `isMapLoading` to finish, then refreshes H-point data. This is a single current H-scene mutation and does not write the library or source zipmod.
  - Body for a face item: `{ "type": "face", "guid": "mod.face", "categoryNo": 317, "slot": 4, "facePartNo": 1 }`; face categories include `110`–`112`, `121`, `210`–`212`, `314`–`320`, `322`, and `323`. Only eye-specific categories `317` (pupil) and `318` (black pupil) require `facePartNo` (`0` left, `1` right).
  - Body for a body item: `{ "type": "body", "guid": "mod.body", "categoryNo": 313, "slot": 4, "bodyPartNo": 1 }`; male body categories are `8`, `131`–`133`, female body categories are `231`–`233`, `313`, `334`, and `335`. Only body-paint categories `8` and `313` require `bodyPartNo` (`0` paint layer 1, `1` paint layer 2); category `8` updates the male paint layout and `313` updates the female paint texture ID.
  - Body for an accessory: `{ "type": "accessory", "guid": "mod.guid", "categoryNo": 351, "slot": 1, "slotNo": 0 }`.
  - Native game items omit `guid` and use their indexed list ID as `localSlot`, for example `{ "type": "clothes", "categoryNo": 240, "localSlot": 1 }`; the plugin verifies that this `CategoryNo + localSlot` exists in the current `ChaListControl` before calling the game API. Native hair still requires the matching `hairSlotNo`, and native accessories still require `slotNo`.
  - The backend returns the plugin submission payload under `data`, for example `{ "accepted": true, "commandId": "...", "status": "queued" }`; the renderer polls the command route until it reaches a terminal state.

The renderer must only construct these payloads from a validated item row. For mod rows, `kind` is the `categoryNo` and `item_id` is the original CSV `slot`; neither is treated as a `localSlot`. For native rows, `item_id` is the indexed native list ID and is sent as `localSlot`. Hair rows require an explicit `hairSlotNo`, eye-specific face rows require an explicit `facePartNo`, and body-paint rows require an explicit `bodyPartNo`; the plugin rejects category/slot mismatches before resolving the item. The plugin resolves mod runtime local IDs and rejects ambiguous GUID/category/slot mappings. The normal item browser submits from its right-click action; assembly mode submits the same validated payload from a left click after a character slot has selected the matching `CategoryNo`. These are single runtime mutations, not tasks, batch endpoints, library writes, or character-card saves.

The probe port does not authenticate a game directory. The user must ensure that the HS2 process currently owning the probe port is the same installation selected in Star Manager; the backend cannot safely infer or enforce that association.

## Character card loading bridge

The character-card detail tool uses the existing `StarManager.GameItemProbe` plugin to load selected native card sections into the current HS2 character-maker character, or to fully replace a selected H-scene character. `POST /game-card-loader/load` is a single-card direct mutation route, not a batch task:

```json
{
  "game_dir": "D:\\Games\\HoneySelect 2 DX",
  "target": "editor",
  "path": "female/favorites/example.png",
  "face": true,
  "body": false,
  "hair": true,
  "parameter": false,
  "clothes": true,
  "accessory": false
}
```

For an H-scene target, the body must include the matching card sex and at least one stable character selector; the renderer sends both selectors when available and the plugin verifies they identify the same character:

```json
{
  "game_dir": "D:\\Games\\HoneySelect 2 DX",
  "target": "hscene",
  "sex": 1,
  "characterIndex": 0,
  "targetCharacterId": 12345,
  "path": "female/favorites/example.png",
  "face": true,
  "body": true,
  "hair": true,
  "parameter": true,
  "clothes": true,
  "accessory": true
}
```

The backend validates the selected game directory, the `female`/`male` card branch, the PNG and `AIS_Chara` marker, then forwards an allow-listed `type: "card"` request to the probe with `UserData/chara/...` path. Editor targets call `LoadFileLimited` with the selected sections and preserve unselected coordinate children. H-scene targets require all six sections and call `LoadCharaFile(..., noLoadPng=false, noLoadStatus=true)`, `ChangeNowCoordinate(false, true)`, and `Reload(false, false, false, false, true)` before rebinding the H-scene controllers and restoring the current animation state. The renderer polls the existing `/game-item-probe/command?id=...` route.

The route never forwards an arbitrary URL or path. It does not copy `status`, `gameinfo`, unknown plugin extensions, or game progress. Clothing and accessory are separate UI selections for editor reads; H-scene reads are intentionally full-card only. The card sex must match the selected editor/H-scene character, and the probe must be connected to the same game directory selected in Star Manager.

## Task API

Implemented in `apps/backend/app/bridge.py`; exposed by `POST /tasks`, `GET /tasks/:task_id`, and the remote-download control route `POST /tasks/:task_id/control`.

Submit shape:

```json
{
  "task_type": "build_mod_database",
  "payload": {}
}
```

Task state shape:

```json
{
  "id": "task id",
  "task_type": "build_mod_database",
  "status": "queued | running | paused | completed | failed | cancelled",
  "paused": false,
  "progress": 0,
  "title": "Task title",
  "messages": [],
  "error": "",
  "data": {},
  "phase": "preparing | download | install | completed | failed | cancelled",
  "phase_progress": 0,
  "download_speed_bps": 0,
  "downloaded_bytes": 0,
  "total_bytes": 0,
  "current_file": "",
  "phase_message": "",
  "file_progress": {},
  "cancel_requested": false,
  "created_at": 0,
  "updated_at": 0,
  "finished_at": 0
}
```

The renderer submits a task, then polls `GET /tasks/:task_id` until `status` is `completed`, `failed`, or `cancelled`. Remote character-card downloads may also be `paused`; the renderer uses the control route to pause, resume, or cancel them. A cancellation request remains visible as an active task until the worker has stopped and cleaned up its temporary download file.

For `download_card_missing_mods`, task-level `progress`, `phase_progress`, byte totals and speed describe the batch. The separate top-level `file_progress` object maps normalized manifest GUIDs to immutable per-file snapshots: `{ remote_id, phase, download_progress, install_progress, downloaded_bytes, total_bytes, current_file }`. File phases are `download`, `downloaded` (verified download waiting for indexing), `install`, `completed` (single-zipmod index finished), or `failed`. Each dependency row reads its own GUID snapshot and validates its owning task ID; it must never use another task's last event or the batch aggregate. Task-level completion additionally waits for dependency relinking. These snapshots remain outside `data` so assigning final results does not discard them. See the character-card layout record dated 2026-11-07.

Current task types:

- `check_game_dir`
  - Payload: `{ "game_dir": "D:\\HS2" }`
  - Data: `{ "is_valid": true, "game_dir": "..." }`
- `extract_mods`
  - Payload: `{ "game_dir": "...", "input_dir": "...", "output_dir": "...", "card_paths": [], "zipmod_extract_mode": "copy | move" }`
  - Extracts zipmods required by selected character cards from the game `mods` directory and the optional `auxiliary_mod_dirs` list.
- `sort_mods`
  - Payload: `{ "input_dir": "...", "output_dir": "...", "delete_empty": false }`
  - Sorts zipmods by manifest metadata.
- `build_mod_database`
  - Optional `auxiliary_mod_dirs` adds a list of directories to the recursive zipmod scan. All directories participate in the same GUID groups. The field is also accepted by `index_single_zipmod`, `import_external_zipmods`, and the rebuild step of `organize_all_zipmods_by_author`.
  - Payload: `{ "game_dir": "D:\\HS2", "mode": "incremental | full", "worker_count": 1, "card_changes": { "added": 0, "removed": 0, "modified": 0 } }`; `worker_count` is clamped by the backend to the range `1..min(8, floor(available logical processors / 2))`. `card_changes` is an optional snapshot from `/mods/database/changes`; when all three counts are zero and no mod GUID is affected, the incremental task reuses the character-card index without rescanning PNG files. Manual callers may omit it; the backend then computes the snapshot before the mod build, so manual incremental builds use the same fast path.
  - Rebuilds the SQLite mod database, mod thumbnail cache, and character-card index. The frontend uses incremental mode for automatic small-change rebuilds.
  - Mod item preparation and character-card preparation always use the configured worker count; neither stage is reduced because the current task is small. SQLite writes remain serialized on the main thread.
  - On success, `data.stats.worker_count` and `data.stats.worker_limit` report the effective worker count and the current machine limit.
  - The top-bar task progress is a fixed weighted estimate from the reference run: builtin resource index 0.41%, zipmod scan 11.52%, item parsing and thumbnails 77.15%, database write 0.18%, and character-card database 10.75%. The task still reports the underlying phase timings separately and finishes at 100%.
  - On success, `data.timings` reports milliseconds for `builtin_resource_index_ms`, `zipmod_scan_ms`, `item_parse_ms`, `database_write_ms`, `character_card_database_ms`, and `total_ms`. The task messages also include one human-readable seconds summary.
- `complete_studio_thumbnails`
  - Payload: `{ "game_dir": "D:\\HS2", "item_ids": [123] }`; omit `item_ids` to fill all indexed Studio items. This is a background task even for one item because finding external thumbnail packs scans the installed mods directory. Optional `db_path` and `thumbnail_dir` support isolated verification.
  - Reads QAB-style PNG members under `abdata/` in installed `.zipmod` archives; writes only the manager thumbnail cache and matching database thumbnail fields. Existing caches are retained. Stale/missing item sources, ambiguous names and conflicting sources are skipped; missing PNGs do not create thumbnail diagnostics. No running game or QAB installation is required.
  - Returns `ok`, `total_count`, `completed_count`, `existing_count`, `missing_count`, `ambiguous_count`, `skipped_count`, `failure_count`, `archive_failure_count`. The first six outcome counts sum to `total_count`; archive failures are separate scan statistics. Progress reports scan and extraction phases. On completion the renderer invalidates cached item pages and refreshes current lists.
  - Studio items expose cached `thumbnail_url` through the ordinary item list and support cached-image export. Lazy `/mods/items/:id/thumbnail` recovery only reads the item's own archive; external-pack recovery uses this task. This scan API has no current UI entry: the single-item tool uses the screenshot import endpoint and does not submit this task. Studio CSV fields are never rewritten by either Studio path.
- `index_single_zipmod`
  - Payload: `{ "game_dir": "D:\\HS2", "zipmod_path": "D:\\HS2\\mods\\Author\\mod.zipmod", "worker_count": 1 }`; the worker count is used when relinking affected character cards.
  - Indexes only the specified zipmod and its item rows. It does not scan, add, remove, or reparse any other zipmod. After indexing, it incrementally relinks only character cards that depend on the affected GUIDs; the workbench uses this task immediately after packaging. The task result includes `card_stats` when a card relink was performed.
- `download_cloud_mod`
  - `GET /remote/mods?source=github|betterrepack&game_dir=…&refresh=1` lists one source. GitHub is the default, with a five-minute in-memory catalog cache and `refresh=1` to bypass it. BetterRepack loads active, valid packages from the local read-only remote index, with `item_count: null`. With a game directory, an entry is marked installed and includes `local_zipmod_id` when an indexed file for the same GUID and version exists under its mods directory. `conflicting_version` contains the installed version for a same-GUID, different-version entry and is otherwise `null`.
  - For GitHub, submit one `download_url` and `sha256` pair from the backend catalog. The downloader follows the resource repository download prefix and GitHub's release-asset CDN, verifies byte count, SHA-256, ZIP CRC, GUID and version, then installs under `mods/Remote/StarManager/<release_tag>/`. For BetterRepack, submit one `remote_id` and the file goes through the existing `mods/Remote/` download and ZIP validation flow. Both sources index the new file and refresh affected card dependencies when the card directory exists. Progress uses the same snapshot contract as `download_card_missing_mods`.
  - Each submitted selection remains a separate task. The cloud browser keeps a session queue and submits groups of up to three when the previous group's transfers have ended. The cloud and missing-card mod tasks share three transfer slots across the backend process. ZIPMOD indexing and affected-card relinking from those tasks share a write lock, with downloads proceeding independently.
  - Cloud and missing-card downloads reserve each GUID per game directory through indexing. A different indexed version with an existing local file blocks the transfer. An already indexed match reuses the local file. The installer rechecks before writing the downloaded archive and before indexing it.
- `download_card_missing_mods`
  - Payload: `{ "game_dir": "D:\\HS2", "remote_ids": [123, 456] }`. The list may contain at most 100 candidates and must contain no more than one candidate for each GUID.
  - Downloads selected files from the indexed `https://sideload.betterrepack.com/download/AISHS2/` tree into `mods/Remote/`, writing a temporary `.part` file first. Each file is checked for size, ZIP CRC, and manifest GUID and version before being atomically installed. An existing matching file can repair a missing local database row through single-zipmod indexing.
  - Up to 3 selected files are downloaded concurrently. The task then enters a separate installation phase, which runs single-zipmod indexing in order and finally relinks character cards depending on the affected GUIDs when they are indexed. Scene cards do not need a persistent dependency-table relink: their next detail request resolves against the refreshed local mod database. During the download phase, task state exposes `phase_progress`, `downloaded_bytes`, `total_bytes`, and `download_speed_bps` (bytes per second; the frontend displays the cumulative downloaded size from `downloaded_bytes`). During installation, `phase_progress` reports installation progress and download speed is zero. The task result exposes the GUIDs in `affected_mod_guids` and, when applicable, the relink result in `card_stats`. DLLs and scripts inside the archive are never executed. Failed downloads are reported in task `data.failures` and their temporary files are removed. A user cancellation stops the task with status `cancelled` and removes incomplete `.part` files; files already atomically installed before cancellation are not rolled back.
- `import_external_zipmods`
  - Payload: `{ "game_dir": "D:\\HS2", "source_dir": "D:\\Downloads\\mods" }`
  - Scans external `*.zipmod` and `*.zip` files. A `.zip` is accepted only when it is a readable archive with a root `manifest.xml` containing a GUID and actual `abdata/` content; accepted files are copied into `mods/Imported` with the target suffix normalized to `.zipmod`. The original external `.zip` is not renamed or deleted.
  - Valid candidates update only their GUID groups and resource consumers through targeted indexing, undergo duplicate GUID analysis, and keep the best candidate by the existing duplicate-completeness policy. Existing game files are only replaced when duplicate analysis marks the imported candidate as safer/better. Invalid `.zip` files are reported in `data.invalid` with `status: "invalid_zipmod_structure"` and are not copied. Import indexing skips original-resource and full mods/card-directory scans, preserves unrelated records and the content version, and synchronizes only affected resource providers after duplicate decisions. Character-card indexing includes imported cards and cached cards referencing affected GUIDs.
  - Results also include `database_stats`, `final_database_stats`, `card_stats`, and `timings.import_total_ms`. Targeted mod stats report `mode: "targeted"`, `scanned_zipmods`, `prepared_zipmods`, `affected_mod_guids`, and `timings.mod_database_total_ms`; the final stats object is empty when duplicate decisions require no provider synchronization. Unrelated filesystem changes and an existing database version mismatch still require the normal detection/rebuild flow.
  - Result counters include `zip_scanned_count`, `zip_recognized_count`, `zip_renamed_count`, and the existing `scanned_count` (recognized zipmod candidates only). `zip_renamed_count` counts accepted `.zip` files whose imported copy was written with a `.zipmod` suffix.
  - Before indexing copied zipmods, recursively searches `abdata` directories under the import source folder. When a copied zipmod references a missing `abdata/**/*.unity3d`, the matching loose unity3d file is moved into the zipmod at that referenced path.
  - Also scans external `*.png` files. `【AIS_Chara】` character cards are copied into `UserData/chara/female/imported`, while `【AIS_Clothes】` clothes cards are copied into `UserData/coordinate/female/imoprted`; ordinary PNG images are skipped. The task result reports them separately through `card_imported_count` / `imported_cards` and `coordinate_imported_count` / `imported_coordinates`.
- `build_card_database`
  - Payload: `{ "game_dir": "D:\\HS2", "mode": "incremental | full", "worker_count": 1, "card_changes": { "added": 1, "removed": 1, "modified": 0, "added_paths": ["female/new.png"], "removed_paths": ["female/old.png"], "modified_paths": [] } }`; `worker_count` follows the same `1..min(8, floor(available logical processors / 2))` limit as `build_mod_database`.
  - When an incremental task receives path-level `card_changes`, it parses only added/modified cards, marks removed paths stale, and skips workers and upserts for unchanged cards. Count-only change snapshots remain compatible and use the previous full enumeration path.
  - Rebuilds the character-card index using the configured worker count for card parsing.
- `bulk_export_zipmods`
  - Payload: `{ "zipmod_ids": [1, 2], "target_dir": "...", "mode": "copy | move" }`
  - Exports selected zipmods preserving the original mods tree, and also exports repairable external item main `.unity3d` files from game `abdata` under their original `abdata/...` paths.
- `export_character_dependency_package`
  - Payload: `{ "game_dir": "D:\\HS2", "path": "female/card.png", "target_dir": "...", "compress": true, "dependency_types": ["face", "hair", "body", "clothes", "accessory"] }`
  - Generates one portable dependency package for a character card. `dependency_types` independently selects any combination of face/features, hair, body/skin, clothes, and accessories; an empty array exports only the card and manifest, while omitting the field keeps all five types for backward compatibility. Dependencies are classified from resolver `Property`, then `CategoryNo`, then matched item Kind. The package mirrors game-root paths under `UserData/chara`, `mods`, and `abdata`, includes a UTF-8 JSON dependency manifest with selection/count metadata, deduplicates selected zipmods by database id, and reports missing GUIDs and copy failures only for selected types. `compress=true` produces a ZIP whose entries use `ZIP_STORED` without recompression; otherwise it produces a folder. Source files are always copied.
- `export_scene_character_cards`
  - Payload: `{ "game_dir": "D:\\HS2", "path": "室内/scene.png", "target_dir": "D:\\Exports\\cards" }`.
  - Reads the selected StudioNEOV2 scene card, extracts complete embedded `AIS_Chara` objects, and writes one PNG per character into the selected directory. The scene preview is reused as the visible PNG cover and the original character payload is preserved. The result includes `exported_count`, `target_dir`, and an `exported` list with each character name, sex, and path. Malformed or truncated embedded objects are skipped; a scene with no valid embedded characters fails without writing files.
- `bulk_organize_zipmods`
  - Payload: `{ "zipmod_ids": [1, 2], "target_dir": "..." }`
  - Moves selected zipmods into author-named folders and marks the original database rows stale.
- `organize_all_zipmods_by_author`
  - Payload: `{ "game_dir": "D:\\HS2" }`
  - Moves every `*.zipmod` below the current game `mods` directory into `mods/StandardEditionAuthor/<author>/`. Missing authors use `未知作者`, invalid Windows path characters are replaced, and filename collisions receive a numeric suffix instead of overwriting files. After moving files, empty directories below `mods` are deleted without deleting the `mods` root, then the task refreshes the mod database.
- `repack_zipmods_to_store`
  - Payload: `{ "source_dir": "D:\\Mods" }`
  - Recursively scans the selected directory for case-insensitive `.zipmod` files. Archives containing compressed ZIP members are rewritten with every member using `ZIP_STORED`; already-stored archives are skipped. Each replacement is written beside the source, checked with `ZipFile.testzip()` and a full compression-method check, then atomically replaces the source. Invalid or unreadable archives are isolated in `data.failures` so later files continue. The progress payload exposes `convertible_count` (the total requiring conversion), `processed_count`, and `converted_count` so the renderer can show live `converted/convertible` progress. `data.status` is `success`, `partial`, or `failed`, and the task reports `scanned_count`, `converted_count`, `unchanged_count`, `failure_count`, and aggregate size changes. This standalone directory task does not rebuild the mod database.
- `bulk_repair_zipmods_unity3d`
  - Payload: `{ "zipmod_ids": [1, 2] }`
  - Repairs repairable item Unity3D issues for selected zipmods. The task processes `.unity3d` references from both `MainAB` and `TexAB` when the referenced file is present only in game `abdata` or another zipmod. Game sources needed by multiple selected zipmods are copied into each zipmod and kept in game `abdata`, while sources needed by only one selected zipmod may be moved into that zipmod. Provider zipmods are copied when their own items still reference the resource and moved otherwise.
- `bulk_repack_zipmods_unity3d_lzma`
  - Payload: `{ "zipmod_ids": [1, 2] }`
  - Recompresses readable, uncompressed Unity3D members referenced by selected zipmods with LZMA and refreshes each affected index record. Zipmods that do not meet the existing uncompressed-warning threshold are reported as skipped. Expected ZIP, I/O, resource, and SQLite errors are isolated per zipmod so later selections continue.
  - The shared single/bulk source reader accepts variable-length UnityFS duplicate tails, including stacked suffix copies: every discarded segment must exactly match the immediately preceding bytes, with complete block/directory layout contained in the declared file length. The search covers alternative segment boundaries, permits at most 64 KiB of extra data, and limits candidate comparisons to 16 MiB of byte lengths. Only source signatures/encoding enable this rule; rebuilt members and temporary-archive verification remain strict. Unknown trailers, truncated files, exhausted limits and invalid node/block ranges are rejected. See `mod_manage/unity3d_lz4_repack_xu_mac_hcxz.md` for real-copy verification and boundaries.
  - The shared single/bulk encoder uses independent 128 KiB payload blocks and a fixed 128 KiB LZMA dictionary for both payload blocks and block info (`NORMAL`, `BT4`, `nice_len=123`). The dictionary size is encoded in each LZMA stream's properties; readers also continue to accept existing larger-dictionary streams. This changes the compression default without changing the HTTP/task contract.
  - Payloads of at least 8 blocks use an ordered, bounded block thread pool: `min(4, max(1, (os.cpu_count() or 1) // 2))` workers and at most twice that many submitted, unconsumed blocks. Smaller payloads and one-worker hosts stay serial. Block info, archive replacement and index commits remain serial; encoding errors cancel queued work and join running threads before propagating through the existing failure protocol. Full-task timing, memory and compatibility evidence is recorded in `mod_manage/bulk_unity3d_repack_benchmark.md`.
  - `data.status` is `success`, `partial`, or `failed`. `success` allows normal threshold skips but no errors; `partial` means at least one zipmod completed or recovered while other members/zipmods remain unresolved; `failed` means no zipmod completed despite errors. A skip mixed with failures is `failed`, with `ok=false`. Partial results keep task `status=completed` and `ok=true`; callers must inspect `data.status` to distinguish them from full success.
  - Results preserve `repaired`, `partial`, `skipped`, and `failures`, with corresponding counts. Entries expose `id`, `file_path`, `stage`, `file_replaced`, `index_updated`, `recovery_pending`, `repacked`, `member_skipped` (`path`/`error`), and `unresolved_count`; `skipped` within an entry remains the legacy alias of `member_skipped`. Stages are `preflight`, `compress`, `validate`, `replace`, `recovery`, `index`, and `completed`.
  - `recovered_count` counts index-only completions, including partial recovery. `repacked_file_count` counts newly repacked members in completed zipmods, excluding index-only retries; recovery never awards the same repair again. `file_replaced_count` and `total_size_before/after/delta` count replacements made during this invocation, including files whose index update failed. They exclude previous replacements recovered during this invocation. `recovery_pending_count` and `member_skipped_count` remain visible even on failed tasks.
  - Before atomic replacement, the service validates ZIP member names/counts and CRCs plus UnityFS payload/directory equality, checks the source fingerprint, and commits a `unity3d_repack_recovery` intent. If indexing fails or the process exits after replacement, submitting the same id again first verifies SHA-256 and restores the index without recompressing. This recovery runs before threshold checks. If replacement never happened, the original fingerprint permits a normal retry; a changed path or unknown fingerprint fails safely and retains the intent. There is no automatic startup recovery worker for this workflow.
- `bulk_cleanup_duplicate_zipmods`
  - Payload: `{ "zipmod_ids": [1, 2] }`
  - Runs duplicate analysis for selected primary zipmods, deletes only duplicate files that are safe to remove, and skips candidates that appear newer, more complete, contain unique item records, or have newer CSV-referenced `.unity3d` members than the primary zipmod. Only `.unity3d` files referenced by parsed CSV item rows participate in this comparison; unreferenced `.unity3d` members are ignored. File size is displayed for review but does not block cleanup by itself.
- `bulk_delete_zipmods`
  - Payload: `{ "zipmod_ids": [1, 2] }`
  - Moves selected zipmod files into `runtime/trash/mods` and removes related database records; the files remain recoverable until permanently deleted from the trash.
- `bulk_delete_character_cards`
  - Payload: `{ "game_dir": "D:\\HS2", "card_paths": ["female/card-a.png", "female/card-b.png"] }`
  - Moves selected AIS character-card PNG files into `runtime/trash/cards` after re-validating that every relative path remains inside `UserData/chara` and still points to an AIS card. Related character-card index rows, dependency rows, and preview caches are removed; the files remain restorable from the trash.
- `bulk_add_character_card_tags`
  - Payload: `{ "game_dir": "D:\\HS2", "card_paths": ["female/card-a.png", "female/card-b.png"], "tags": ["礼服", "粉发"] }`
  - Appends the selected tags to every validated card without replacing existing tags. Each successful write updates the card's `star.manager.cardmetadata.tags` plus its SQLite tag cache; per-card validation failures are reported in task data.
- `bulk_move_character_cards`
  - Payload: `{ "game_dir": "D:\\HS2", "card_paths": ["female/Old/card-a.png"], "target_directory": "female/New" }`
  - Moves selected AIS character cards without overwriting existing files. Every source and target is revalidated under `UserData/chara/female` or `UserData/chara/male`, and the source and target gender branches must match. Successful moves update character-card index paths while retaining dependency rows.

- `bulk_update_zipmod_authors`
  - Payload: `{ "zipmod_ids": [1, 2], "author": "Author name" }`
  - Updates `manifest.xml` author for selected zipmods. Task data reports `updated_count`, `unchanged_count`, and `failure_count`; matching Manifest and database values are skipped, while a stale author index is repaired without rescanning the archive.
- `bulk_apply_item_thumbnail`
  - Payload: `{ "source_item_id": 1, "source_image_path": "D:\\cache\\thumb.png", "target_item_ids": [2, 3] }`
  - Applies the selected source item's cached thumbnail PNG to specifically selected target items missing thumbnails. This reuses the single-item thumbnail import path and updates each target source zipmod/CSV.
- `bulk_delete_error_items`
  - Payload: `{ "search": "", "kind": "", "author": "", "usage": "" }`
  - Deletes every item matching the current item-browser filters with `status=error`. The task caps one run at 1000 items, re-resolves each item before deletion, and uses the same write-back behavior as single-item deletion.

### Removed task type: `search_cards`

- Background: `search_cards` was a legacy wrapper around the AIS-card scanning helper. The current renderer loads the card library through `/library/cards/tree` and passes selected card paths directly to `extract_mods`, so it had no internal submission path.
- Root cause: the task remained registered in the task bridge and documentation after the renderer flow moved to direct card-library routes and explicit selections.
- Change: removed the task from `SUPPORTED_TASK_TYPES`, removed its dispatch branch and renderer-only result handling, and removed it from the task documentation. The shared `search_ais_cards()` helper remains because `extract_mods` still uses it as a fallback when no card paths are supplied.
- Verification: runtime source search contains no `search_cards` task reference; the frontend still submits `extract_mods`, and its backend fallback still resolves through `search_ais_cards()`.
- Scope: callers that manually submit `POST /tasks` with `task_type: "search_cards"` now receive the normal unsupported-task response. No current renderer flow is affected.

Single-card profile mutation:

- `POST /library/cards/update-profile`
  - Body: `{ "game_dir": "D:\\HS2", "path": "female/card.png", "profile": { "fullname": "Name", "personality": 1, "birthMonth": 4, "birthDay": 10, "voiceRate": 0.5, "futanari": false } }`
  - Rewrites the card's `Parameter` block and mirrors `personality` into `Parameter2` when present. The PNG preview and all unrelated card blocks are preserved. `sex` is intentionally read-only because changing it without converting all sex-specific blocks would produce an internally inconsistent card.

Single-card cover mutation:

- `POST /library/cards/replace-cover`
  - Body: `{ "game_dir": "D:\\HS2", "path": "female/card.png", "image_path": "D:\\Pictures\\cover.png", "crop": { "left": 0.1, "top": 0.0, "width": 0.7159, "height": 1.0 } }`. Crop coordinates are normalized to the source image.
  - Crops the selected local image to the fixed `63:88` cover ratio while retaining the selected region's native pixel resolution; it does not force `252 x 352`. When `crop` is omitted, the backend uses a centered native-resolution crop. It atomically replaces only the visible PNG portion and preserves the appended character-card payload byte-for-byte.

Single-card favorite mutation:

- `POST /library/cards/set-favorite`
  - Body: `{ "game_dir": "D:\\HS2", "path": "female/card.png", "favorite": true }`
  - Stores the favorite state in the registered `star.manager.cardmetadata` entry of the card's `KKEx` block. Removing a favorite deletes only the `favorite` key and preserves ratings plus unknown/future Star Manager fields.

Single-card rating mutation:

- `POST /library/cards/set-rating`
  - Body: `{ "game_dir": "D:\\HS2", "path": "female/card.png", "rating": 4 }`
  - Stores an integer from `1` to `5` as `rating` in the registered `star.manager.cardmetadata` entry. The mutation preserves the favorite state, other plugin entries, and unknown/future Star Manager fields.

Single-card tag routes:

- `GET /library/cards/tags?game_dir=`
  - Returns the distinct Star Manager tags for reuse in the tag picker. The normal path reads `character_cards.tags_json` from SQLite; an upgraded database performs one recursive PNG backfill only when the cache marker is absent.
- `POST /library/cards/set-tags`
  - Body: `{ "game_dir": "D:\\HS2", "path": "female/card.png", "tags": ["粉发", "礼服"] }`
  - Replaces one card's `star.manager.cardmetadata.tags` string array. Tags are trimmed and case-insensitively deduplicated; one card accepts at most 12 tags and each tag accepts at most 24 characters. An empty array removes only the `tags` key.

Single-directory mutations:

- `POST /library/cards/folders/create`
  - Body: `{ "game_dir": "D:\\HS2", "parent_path": "female/Collection", "name": "New folder" }`
  - Creates one empty child directory. The parent must be inside the `female` or `male` character-card branch, and Windows-invalid or reserved names are rejected.
- `POST /library/cards/folders/rename`
  - Body: `{ "game_dir": "D:\\HS2", "path": "female/Collection", "name": "Favorites" }`
  - Renames one directory without moving it to a different parent. The `female` and `male` roots cannot be renamed; indexed card paths below the renamed directory are updated.

## Frontend display expectations

- The top global progress bar is reserved for `build_mod_database`.
- The overview page recent-task list displays every task, including batch mod operations.
- Recent-task rows are clickable. The renderer keeps the latest task snapshot in memory and opens a detail drawer showing status, result metrics, timing summary, timestamps, and task messages; this does not add a persistent task-history endpoint.
- Direct HTTP mutations should update their local busy state and then refresh affected lists or diagnostics.
- Task mutations should use `submitTask(...)`, let polling update logs/recent tasks, then refresh affected lists after completion.

## Local achievement routes

- `GET /achievements`: evaluates static library milestones and returns all local achievement progress plus preferences.
- `POST /achievements/preferences`: updates `enabled`, `notifications`, or `hide_locked` preferences.
- `POST /achievements/reset`: clears achievement progress and event history without changing indexed resources.

Successful duplicate-cleanup operations record released bytes. Successful thumbnail and Unity3D repairs record repaired-resource counts. Event keys are idempotent so a completed task cannot be counted twice.
