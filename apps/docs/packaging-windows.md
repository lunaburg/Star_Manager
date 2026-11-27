# Windows Packaging Guide

`release/unity6-reuse-preview/win-unpacked/` includes the reusable Unity Player and the Electron preview changes. Packaged regression covers cold start, prewarm, sequential clothes/hair/Studio/map loading, and idle cleanup using an isolated database. See [Player prewarm and reuse](unity6-native-preview.md#player-预热与复用).

The same `release/unity6-map-preview/win-unpacked/` directory was rebuilt with the clothes front-view/reset and camera-relative key/fill lighting fixes. Packaged prefab and map regressions passed using isolated data; see [front view and lighting](unity6-native-preview.md#服装正面视角与随相机补光2026-11-18). Reopen the preview session to load the new Player.

The map-scene fix has a newer isolated directory build at `release/unity6-map-preview/win-unpacked/`. The bundled frozen backend and Player passed Cozy Room 1 scene loading, interior camera, 512 PNG and cleanup checks with an isolated test database. Set `STAR_MANAGER_PREVIEW_PACKAGE=release/unity6-map-preview/win-unpacked` and run `node scripts/smoke_unity_preview.cjs --packaged --maps` to verify it. No user runtime was copied; see [map preview](unity6-native-preview.md#地图场景加载与室内视角2026-11-18).

Unity 6 item previews require a current Built-in Player at `apps/build/unity6-preview-builtin/` before packaging. Run `tools/unity6-preview/build.ps1 -WithSmokeFixture` after runtime changes. The installer includes the Player, Data and Mono directories for D3D11 along with the HS2Next notices. The D3D12 Agility SDK and smoke fixtures are excluded. Keep the DirectStorage DLLs that the Unity Player imports. See [embedded preview](unity6-native-preview.md#star-manager-内使用2026-11-18).

2026-11-18 preview integration was packaged separately at `release/unity6-preview/win-unpacked/` because the ordinary output's app.asar was held open by a running process. The frozen backend plus bundled Player passed three real-item GPU checks with isolated runtime data (`node scripts/smoke_unity_preview.cjs --packaged`). The new folder has its own EXE-adjacent runtime; it does not automatically copy existing user data. No installer or release was published.

This document records the current Windows packaging flow for the maintained Electron/Vue/Python Star_Manager app.

## English build verification (2026-10-29)

The English/Chinese application was successfully packaged with `npm run package:win` on branch `English-translation`. Outputs:

- `apps/release/win-unpacked/Star_Manager.exe`, with its accompanying runtime/resources files.
- `apps/release/Star_Manager-English-win-x64.zip` (155,115,355 bytes), containing the entire `win-unpacked` directory. Extract the whole directory before launching; the executable is not standalone.

The checkout initially lacked a Python build environment, a complete Electron runtime, and the required remote index. A local `apps/.venv` was created with `uv venv --python 3.11 .venv`; backend requirements and PyInstaller were installed using `uv pip install --python .venv/Scripts/python.exe -r backend/requirements.txt pyinstaller`. Set `PYTHON_EXECUTABLE` to this environment's absolute `Scripts/python.exe` path when rebuilding.

Electron 35.7.5's official `electron-v35.7.5-win32-x64.zip` was verified against the SHA-256 in the installed Electron package's `checksums.json` and extracted into `apps/node_modules/electron/dist`; `path.txt` identifies `electron.exe`. This completed the distribution left incomplete by the npm install step.

The remote index was recovered from the project's [V0.0.3 release archive](https://github.com/lunaburg/Star_Manager/releases/download/V0.0.3/Star_Manager.rar), extracting only `Star_Manager/runtime/remote/remote_zipmod_index.sqlite` into the existing packaging input location. SQLite `integrity_check` returned `ok`; the index has 12,979 records, including 12,978 valid manifests and one pre-existing `read_error`. Its SHA-256 is `8b3305f1cb15bdbc194d693a4250ce93a835a0097f47a0975a605fc72b071e0f`. This reuses the upstream snapshot rather than fabricating an empty index or claiming a new complete remote scan.

Validation: Python syntax checks, strict translation coverage and all 9 localization tests passed. The ASAR contains the shared localization module, English catalog and built renderer. A smoke launch of the actual packaged executable reached `renderer-ready`, `first-screen-shown` and `did-finish-load`; its packaged backend returned `ok: true` from `/health` on isolated port 18765, with all reported resource modules available and `fmod_dll_exists: true`. The test processes were stopped, then `clean_packaged_runtime.cjs` reset only the release runtime directory before ZIP creation. Existing external user settings were preserved; no game directory was configured and no game/resource mutation was tested.

The dependency audit passes when Windows' system DLL directory is included:

```powershell
.venv/Scripts/python.exe scripts/check_package_deps.py --extra-search-path "$env:WINDIR/System32"
```

Without that explicit search path, the current audit reports the companion plugins' `mscoree.dll` dependency as missing; both Windows system copies were verified to exist. PyInstaller's `fmod.dll` ctypes warning did not represent a missing bundled file: the DLL was explicitly collected and the packaged health check verified it. Other reported missing modules were classified as optional/platform noise. Vite's existing Lottie `eval` and bundle-size warnings and Electron Builder's missing-author warning remain non-blocking.

## Output

Since 2026-11-06, `npm run package:win` builds a Windows x64 NSIS installer, `latest.yml` and a blockmap in `apps/release/`. See [GitHub Releases automatic updates](auto-updates.md) for publishing, update protection and legacy data import. `npm run package:dir` retains the unpacked-only target. Both builds also generate the application directory:

```text
apps/release/win-unpacked/
|-- Star_Manager.exe
|-- resources/
|   |-- app.asar
|   `-- backend/
|       |-- star_manager_backend.exe
|       `-- _internal/
`-- Electron runtime files...
```

Run `apps/release/win-unpacked/Star_Manager.exe` to start the packaged app.

The 2026-11-21 Windows x64 build reduced the installer from 158.4 MiB to 145.5 MiB (8.2%) against a build of the same workspace with the previous packaging rules. Unpacked size rose from 418.4 MiB to 431.2 MiB because PyInstaller writes its runtime files alongside the backend executable. The installer archive and update metadata passed validation. An isolated launch of the extracted application verified the first screen, video wallpaper, frozen backend and remote index initialization. Packaged Unity D3D11 smoke checks covered clothing, hair, pose, Studio items, maps and Player reuse.

The interactive installer appends `Star_Manager` to the selected parent directory, including drive roots (`D:\` → `D:\Star_Manager`). An existing final component named `Star_Manager` is retained without nesting. Silent updates keep the registered installation path. See the directory-page rules in [automatic updates](auto-updates.md).

PyInstaller builds the backend at the following path. Keep its adjacent `_internal/` directory when copying the executable.

```text
apps/build/backend/star_manager_backend/star_manager_backend.exe
```

Installed NSIS builds and unpacked directory builds store runtime data beside `Star_Manager.exe`. Startup does not migrate previous AppData data, as explicitly requested by the user. Existing runtime data beside the executable is used directly; otherwise a new runtime is created. Both use this structure:

```text
<runtime>/
|-- remote/
|   `-- remote_zipmod_index.sqlite  # bundled read-only remote mod index
|-- star_manager.sqlite
|-- ais_card_cache.json
|-- thumbnails/
|-- model_previews/          # normal app exit clears this preview cache
|-- unity3d_open/            # extracted copies for external tools
`-- unity3d_preprocessed/    # workbench-derived Unity3D outputs
```

The complete cache, temporary-file, and cleanup registry is maintained in [缓存与运行时文件登记](runtime-cache-registry.md). In particular, `star_manager.sqlite` also contains local achievement state and must not be treated as a disposable image cache.

The bundled remote index is `resources/runtime-seed/remote/remote_zipmod_index.sqlite`, sourced from `apps/backend/runtime/remote/remote_zipmod_index.sqlite`. The `afterPack` hook removes stale runtime data and the install marker from the generated build directory before NSIS creates its archive. First launch seeds/refreshes only the remote index in the user runtime; application updates preserve the local database, achievements, pending operations and trash.

Installation, upgrade and ordinary uninstall also preserve any existing EXE-adjacent `runtime/` in place. The custom NSIS removal macro skips that directory; the generated upgrade helper uses the new safe uninstaller even for an older installation whose uninstaller recursively deleted the installation root. Build-output cleanup is separate from installed-user data. Run `node scripts/test_installer_runtime.cjs` for isolated, registry-free NSIS preservation checks; see [automatic updates](auto-updates.md#安装目录旁-runtime-保留2026-11-06) for details.

The release excludes the Python backend source/vendor tree and development dependencies. Production Node dependencies, including electron-updater and its dependency tree, are included in app.asar. The packaged Electron main process starts `resources/backend/star_manager_backend.exe`, while Vite has already bundled the Vue, Three.js and Lottie renderer code into `dist`. Only `en-US` and `zh-CN` Electron locale files are included.

## Prerequisites

- Windows.
- Node dependencies installed under `apps/node_modules`.
- A Python environment with the backend dependencies and PyInstaller installed. Install backend dependencies with:

```powershell
cd apps
D:\desktop_app\anaconda\envs\mm_env\python.exe -m pip install -r backend\requirements.txt
```
- By default, `apps/scripts/python.cjs` uses:

```text
D:\desktop_app\anaconda\envs\mm_env\python.exe
```

To use another interpreter for the packaging step, set `PYTHON_EXECUTABLE` before running the build:

```powershell
cd apps
$env:PYTHON_EXECUTABLE="D:\path\to\python.exe"
npm run package:win
```

## Standard Packaging Command

From the repository root:

```powershell
cd apps
npm run package:win
```

This script runs four stages:

1. `npm run stage:plugins`

   Synchronizes newer Release outputs from
   `tools/star-manager-*/bin/Release/net472/` into `tools/StarManager/`, the
   directory consumed by Electron Builder. This includes the thumbnail cache
   plugin. The diagnostic `CharacterCardReadProbe` is intentionally excluded
   from this staging list. A lower versioned build output never downgrades an
   existing bundled DLL.

2. `npm run build`

   Builds the Vue renderer with Vite into `apps/dist`.

3. `npm run build:backend`

   Runs PyInstaller through `apps/scripts/python.cjs` and creates the backend directory at `apps/build/backend/star_manager_backend/`. NSIS compresses the backend libraries directly. The build includes native texture codecs and required data while omitting duplicate source copies, dependency build artifacts and test tooling.

4. `electron-builder --win nsis --x64 --publish never --config.electronDist=node_modules/electron/dist`

   Creates `release/Star_Manager-Setup-<version>-x64.exe`, its `.blockmap`, `latest.yml` and the unpacked application. The afterPack hook runs before installer creation. No GitHub upload occurs.

The packaging configuration lives in the `build` field of `apps/package.json`. The packaged app includes:

- `dist/**/*`, including the Vite-bundled `dist/assets/wallpaper-default-<hash>.mp4` used as the default application wallpaper
- `electron/**/*`
- runtime icon, installer definitions and workbench Python scripts from `build-resources/`
- production `node_modules` inside ASAR, with development dependencies and Python backend source/vendor files excluded
- `package.json`
- `build/backend/star_manager_backend/` as `resources/backend/`
- the remote SQLite index as `resources/runtime-seed/remote/remote_zipmod_index.sqlite`
- `tools/StarManager/*.dll` as `resources/StarManager/*.dll` (the four manager companion plugins)

The four bundled plugins are installed by the Electron main process into the selected
game directory's `BepInEx/Plugins/StarManager/` folder. Each check compares the bundled
DLL's Windows assembly file version with the installed DLL. A mismatched version is
replaced; when file-version metadata cannot be read, the SHA-256 file hash is used as
the fallback comparison. The same comparison applies to disabled `.dl_` and historical
`.dll.disabled` files, and replacement keeps the disabled filename so a user's disabled
state is preserved. Symbolic-link targets are rejected. The check runs when a game
directory is selected and when the saved directory is restored at application startup.
Missing `BepInEx` and `Plugins/StarManager` directories are created as needed. The
installation result reports separate counts for newly installed and updated plugins.
The same check creates or updates `BepInEx/config/star.manager.thumbnailcache.cfg` so
`[Cache] DatabasePath` points to the current `runtime/star_manager.sqlite`. It preserves
all other existing config values and skips writing the file when the path is unchanged.

The bundled release inputs currently report these file versions:

| DLL | File version |
| --- | --- |
| `StarManager.CardMetadata.dll` | `1.4.2.0` |
| `StarManager.CharacterCardDirectoryCache.dll` | `0.1.2.0` |
| `StarManager.GameItemProbe.dll` | `0.9.6.0` |
| `StarManager.ThumbnailCache.dll` | `0.3.2.0` |

## Verification

After packaging, confirm the expected files exist:

```powershell
Test-Path .\release\win-unpacked\Star_Manager.exe
Test-Path .\release\win-unpacked\resources\backend\star_manager_backend.exe
Test-Path .\release\win-unpacked\resources\runtime-seed\remote\remote_zipmod_index.sqlite
Test-Path .\release\win-unpacked\resources\StarManager\StarManager.CardMetadata.dll
Test-Path .\release\win-unpacked\resources\StarManager\StarManager.CharacterCardDirectoryCache.dll
Test-Path .\release\win-unpacked\resources\StarManager\StarManager.GameItemProbe.dll
Test-Path .\release\win-unpacked\resources\StarManager\StarManager.ThumbnailCache.dll
# 应为 False：诊断探针不随标准发行包提供
Test-Path .\release\win-unpacked\resources\StarManager\StarManager.CharacterCardReadProbe.dll
Test-Path .\release\win-unpacked\resources\app.asar.unpacked\node_modules
# Should be False immediately after packaging
Test-Path .\release\win-unpacked\runtime
npm run release:verify
```

The diagnostic probe and generated runtime directory should be absent. Production Node modules are inside ASAR; `release:verify` checks that the updater is included and validates release metadata and installer checksums.

The package does not include or reset the user's external Electron settings under `%APPDATA%\star-manager\settings.json`; those settings are outside the release directory and must not be deleted during packaging.

Then perform a smoke launch:

```powershell
$exe = Resolve-Path ".\release\win-unpacked\Star_Manager.exe"
$p = Start-Process -FilePath $exe -PassThru -WindowStyle Hidden
Start-Sleep -Seconds 6
if ($p.HasExited) { throw "Packaged app exited early with code $($p.ExitCode)" }
Stop-Process -Id $p.Id -Force
```

If the command reaches `Stop-Process`, the packaged Electron main process started successfully.

To audit packaged dependencies, run:

```powershell
npm run check:package-deps
```

This checks three dependency classes:

- PE dynamic imports from packaged `.exe`, `.dll`, and `.pyd` files. Windows system DLLs and files already present under `release/win-unpacked` are treated as resolved.
- PyInstaller missing-module warnings from `build/pyinstaller/star_manager_backend/warn-star_manager_backend.txt`, with common platform and optional-package noise filtered out.
- Static libraries (`.lib` and `.a`) accidentally present in the packaged app. Static libraries are build-time inputs and normally should not ship with the unpacked app.

The backend package explicitly collects Pillow, UnityPy, `texture2ddecoder`, `etcpak`, `astc_encoder`, `fmod_toolkit`, `archspec`, XML/expat support, and required Conda runtime DLLs. Runtime Python package requirements are recorded in `backend/requirements.txt`. `archspec` is required at runtime by texture decoder CPU-dispatch code; missing `archspec/json/cpu/microarchitectures.json` causes packaged thumbnail extraction to fail even though the Python modules import correctly.

## Runtime Backend Resolution

In a packaged app, `electron/main.cjs` prefers:

```text
resources/backend/star_manager_backend.exe
```

If `STAR_MANAGER_BACKEND_EXE` is set, that executable path takes priority. In development, or if no backend executable is present, the app falls back to a Python interpreter and starts `backend/app/server.py`.

Electron passes `STAR_MANAGER_RUNTIME_DIR` to the backend. NSIS and unpacked builds set it to the EXE-adjacent `runtime`; development uses `apps/backend/runtime`. Startup never imports old AppData data automatically. The existing settings action can still import data when explicitly invoked by the user.

## Notes and Known Warnings

The following 2026-10-28 entries are historical directory-only build records. Their statements about a `dir` default target, EXE-adjacent data and excluding all Node modules do not describe the current NSIS configuration.

### Current-workspace rebuild on 2026-10-28

- Ran `npm run package:win` against the current working tree successfully. The Windows x64 unpacked output is `apps/release/win-unpacked/`; its measured size is approximately 299.50 MiB. This target produces a complete application directory, not an installer.
- Verified the Electron executable, ASAR, frozen backend, remote index and four companion plugins. Plugin file versions are CardMetadata `1.4.2.0`, CharacterCardDirectoryCache `0.1.5.0`, GameItemProbe `0.9.6.0` and ThumbnailCache `0.3.2.0`. The diagnostic read probe and unpacked Node modules are absent; release runtime contains only the remote index.
- Isolated frozen-backend `/health` returned `ok: true`, all five runtime modules available and `fmod_dll_exists: true`. Logs are retained under `apps/artifacts/package-smoke-20261028-1793194638881/`; the two backend smoke-test processes were stopped after verification.
- Dependency audit remains nonzero: the audit reports `mscoree.dll` despite its presence in `C:/Windows/System32/`, plus conditional import warnings. PyInstaller also reported unresolved `isa-l.dll` imports from optional `isal` extensions. The successful health check does not validate every optional compression path.
- Packaged Electron startup in the sandbox exited before renderer readiness, reporting `Lock file can not be created! Error code: 5`. An isolated-profile outside-sandbox retry was not executed because automatic approval review returned HTTP 503. Desktop renderer startup remains unverified; this run establishes successful packaging and backend health only. Electron logs are under `apps/artifacts/package-electron-smoke-20261028-1793194658831/`.

### Packaging verification on 2026-10-28

- `npm run package:win` completed successfully for the current working tree; the unpacked directory was approximately 299.45 MiB.
- Verified the Electron executable, ASAR, frozen backend, remote index and four companion plugins. Bundled plugin file versions were CardMetadata `1.4.2.0`, CharacterCardDirectoryCache `0.1.5.0`, GameItemProbe `0.9.6.0` and ThumbnailCache `0.3.2.0`. The diagnostic read probe and unpacked Node modules were absent.
- An isolated launch of the packaged backend returned `/health` with `ok: true`, all five reported runtime modules available, and `fmod_dll_exists: true`.
- `check:package-deps` returned nonzero: it reported `mscoree.dll` for the game-side managed plugins even though `C:/Windows/System32/mscoree.dll` existed, plus conditional/optional pytest, Pygments and defusedxml imports. This audit result is not a clean dependency pass and does not establish full feature coverage.
- The Electron smoke launch inside the execution sandbox failed: renderer launch exit code `49`, GPU subprocess exit code `-1073741515`, followed by a fatal GPU error. The cause was not established. An outside-sandbox retry was not executed because the automatic approval service returned HTTP 503. Desktop startup therefore still requires verification outside that sandbox; backend health alone does not verify the renderer.

- The current `package:win` target is `dir`, so it creates an unpacked app folder rather than a single installer.
- `electron-builder` may warn that `author` is missing in `apps/package.json`; this does not block the unpacked build.
- `apps/scripts/python.cjs` explicitly includes `pyexpat`, `xml.parsers.expat`, `PIL`, `UnityPy`, the Sims 4 `ts4_reference_rig.fbx` plus its Blender T-pose baking helper, `fmod_toolkit`'s `fmod.dll`, and available Conda runtime DLLs needed by XML parsing, compressed standard-library modules, Unity3D thumbnail extraction, and Package FBX export. This avoids packaged-backend failures such as `No module named expat; use SimpleXMLTreeBuilder instead` while reading `manifest.xml`, `UnityPy is not available`, missing TS4 pose resources, and frozen-runtime `fmod.dll` errors while extracting thumbnails.
- PyInstaller may still report optional platform modules as missing in `apps/build/pyinstaller/star_manager_backend/warn-star_manager_backend.txt`. Treat these as packaging warnings unless the backend executable fails to launch or backend features fail at runtime.
- The default Electron icon is used unless an application icon is added to the `build.win` configuration.
