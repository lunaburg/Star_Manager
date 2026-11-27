# XRM Offline Browser

This standalone local viewer reads XRM5's cached mod database in SQLite read-only mode. It does not contact XRM services or modify the database.

## Run

From the repository root:

```powershell
python apps/tools/xrm-offline-browser/server.py
```

The default XRM5 location is `D:\desktop_app\XRM5`. To use another installation:

```powershell
python apps/tools/xrm-offline-browser/server.py --xrm5-home "E:\Apps\XRM5"
```

Open `http://127.0.0.1:8766`. The server binds only to loopback. Use Ctrl+C in the terminal to stop it.

The viewer supports local mod and item search, author/status/category filters, mod details, associated item records, and image thumbnails embedded in zipmods when the cache identifies them. Unity-bundle thumbnails remain placeholders; use the local preview program for those. The preview action passes the selected local `.zipmod` path as the first argument to `XrmUnityPreview.exe`; preview argument behavior should be verified against the installed build.

## Validation

```powershell
python -m unittest discover -s apps/tools/xrm-offline-browser -p "test_*.py"
```
