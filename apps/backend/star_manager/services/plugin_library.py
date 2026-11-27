from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import hashlib
import json
import re
import sqlite3
import threading
from typing import Any

from star_manager.core.zipmod_utils import is_hs2_game_dir
from star_manager.services.mod_database_core import DEFAULT_DB_PATH, utc_now

try:
    import dnfile
except ImportError:  # pragma: no cover - reported through the API
    dnfile = None


SCAN_AREAS = (
    ("plugin", "Plugins"),
    ("patcher", "patchers"),
    ("core", "core"),
)
PLUGIN_DISABLED_SUFFIX = ".dl_"
LEGACY_PLUGIN_DISABLED_SUFFIX = ".disabled"
INTERIM_PLUGIN_DISABLED_SUFFIX = ".dll.dl_"
PLUGIN_DISABLED_SUFFIXES = (
    INTERIM_PLUGIN_DISABLED_SUFFIX,
    LEGACY_PLUGIN_DISABLED_SUFFIX,
    PLUGIN_DISABLED_SUFFIX,
)

# Plugin scans are read-heavy and the HTTP server handles requests on separate
# threads.  Keep the most recent result in this process so filtering or opening
# the plugin page again does not deserialize the same SQLite payload repeatedly.
# The filesystem fingerprint remains the source of truth, so external changes
# still invalidate the entry on the next request.
_PLUGIN_CACHE_LOCK = threading.RLock()
_PLUGIN_MEMORY_CACHE: dict[tuple[str, str], tuple[str, dict[str, Any], str]] = {}
_PLUGIN_STATUS_CACHE: dict[str, tuple[str, list[dict[str, Any]]]] = {}
PLUGIN_CACHE_SCHEMA = "plugin-cache-v3"
PLUGIN_MEMORY_CACHE_LIMIT = 8
PLUGIN_STATUS_CACHE_LIMIT = 16


def _remember_plugin_payload(
    cache_key: tuple[str, str],
    fingerprint: str,
    payload: dict[str, Any],
    scanned_at: str,
) -> None:
    with _PLUGIN_CACHE_LOCK:
        _PLUGIN_MEMORY_CACHE[cache_key] = (fingerprint, payload, scanned_at)
        while len(_PLUGIN_MEMORY_CACHE) > PLUGIN_MEMORY_CACHE_LIMIT:
            _PLUGIN_MEMORY_CACHE.pop(next(iter(_PLUGIN_MEMORY_CACHE)))


def _remember_plugin_status(game_identity: str, signature: str, items: list[dict[str, Any]]) -> None:
    with _PLUGIN_CACHE_LOCK:
        _PLUGIN_STATUS_CACHE[game_identity] = (signature, items)
        while len(_PLUGIN_STATUS_CACHE) > PLUGIN_STATUS_CACHE_LIMIT:
            _PLUGIN_STATUS_CACHE.pop(next(iter(_PLUGIN_STATUS_CACHE)))


def _plugin_directory_signature(bepinex_root: Path) -> str:
    """Fingerprint directory entries for the lightweight status endpoint.

    Enabled/disabled state changes are file renames, which update the parent
    directory timestamp.  Checking directory timestamps avoids stat'ing every
    DLL on repeated startup-plugin reads; the full plugin scan still uses file
    signatures when metadata must be validated.
    """
    digest = hashlib.sha256()
    digest.update(b"plugin-status-directories-v1\0")
    for _, folder_name in SCAN_AREAS:
        folder = bepinex_root / folder_name
        if not folder.is_dir():
            continue
        directories = [folder]
        try:
            directories.extend(path for path in folder.rglob("*") if path.is_dir())
        except OSError:
            continue
        for path in sorted(directories, key=lambda item: str(item).casefold()):
            try:
                stat = path.stat()
            except OSError:
                continue
            relative = str(path.relative_to(bepinex_root)).replace("\\", "/")
            digest.update(f"{relative}\0{stat.st_mtime_ns}\n".encode("utf-8"))
    return digest.hexdigest()


def _plugin_disabled_suffix(name: str) -> str:
    lowered_name = str(name or "").casefold()
    return next((suffix for suffix in PLUGIN_DISABLED_SUFFIXES if lowered_name.endswith(suffix)), "")


def _plugin_logical_name_from_name(name: str) -> str:
    suffix = _plugin_disabled_suffix(name)
    if not suffix:
        return name
    base_name = name[:-len(suffix)]
    return base_name if base_name.casefold().endswith(".dll") else f"{base_name}.dll"


def _is_plugin_file(path: Path) -> bool:
    name = path.name.casefold()
    return name.endswith(".dll") or bool(_plugin_disabled_suffix(name))


def _iter_plugin_files(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    return [path for path in folder.rglob("*") if path.is_file() and _is_plugin_file(path)]


def _plugin_logical_name(path: Path) -> str:
    return _plugin_logical_name_from_name(path.name)


def _plugin_is_disabled(path: Path) -> bool:
    return bool(_plugin_disabled_suffix(path.name))


def _plugin_id(game_root: Path, path: Path) -> str:
    relative = str(path.relative_to(game_root)).replace("\\", "/")
    if _plugin_is_disabled(path):
        relative = f"{relative[:-len(path.name)]}{_plugin_logical_name(path)}"
    return relative.casefold()


def _collect_plugin_sources(
    bepinex_root: Path,
    *,
    include_support: bool = True,
) -> tuple[list[dict[str, Any]], list[Path]]:
    """Collect plugin and support files once, including the stat used by a scan.

    The old implementation walked the plugin folders once for the fingerprint,
    a second time for metadata, and a third time while building the support
    index.  Returning a small manifest lets one request reuse the same directory
    enumeration and stat calls throughout the scan.
    """
    plugin_sources: list[dict[str, Any]] = []
    for category, folder_name in SCAN_AREAS:
        folder = bepinex_root / folder_name
        for path in _iter_plugin_files(folder):
            try:
                stat = path.stat()
            except OSError:
                continue
            plugin_sources.append({
                "category": category,
                "path": path,
                "relative_path": str(path.relative_to(bepinex_root.parent)).replace("\\", "/"),
                "size": stat.st_size,
                "modified_ns": stat.st_mtime_ns,
            })

    support_files: list[Path] = []
    if include_support:
        for folder, pattern in ((bepinex_root / "config", "*.cfg"), (bepinex_root / "Translation", "*.txt")):
            if folder.is_dir():
                support_files.extend(path for path in folder.rglob(pattern) if path.is_file())
    category_order = {category: index for index, (category, _) in enumerate(SCAN_AREAS)}
    plugin_sources.sort(key=lambda item: (category_order.get(item["category"], 99), str(item["path"]).casefold()))
    support_files.sort(key=lambda item: str(item).casefold())
    return plugin_sources, support_files


def _fingerprint_files(
    bepinex_root: Path,
    plugin_sources: list[dict[str, Any]],
    support_files: list[Path],
) -> tuple[str, str, str]:
    """Return the full, support-file, and description-catalog fingerprints."""
    catalog_json = json.dumps(PLUGIN_DESCRIPTION_DATA, ensure_ascii=False, sort_keys=True)
    catalog_fingerprint = hashlib.sha256(catalog_json.encode("utf-8")).hexdigest()
    support_digest = hashlib.sha256()
    support_digest.update(PLUGIN_CACHE_SCHEMA.encode("utf-8"))
    for path in support_files:
        try:
            stat = path.stat()
        except OSError:
            continue
        relative = str(path.relative_to(bepinex_root)).replace("\\", "/")
        support_digest.update(f"{relative}\0{stat.st_size}\0{stat.st_mtime_ns}\n".encode("utf-8"))
    support_fingerprint = support_digest.hexdigest()

    digest = hashlib.sha256()
    digest.update(b"plugin-toggle-v2\0")
    digest.update(PLUGIN_CACHE_SCHEMA.encode("utf-8"))
    digest.update(catalog_json.encode("utf-8"))
    for source in plugin_sources:
        relative = str(source["path"].relative_to(bepinex_root)).replace("\\", "/")
        digest.update(f"{relative}\0{source['size']}\0{source['modified_ns']}\n".encode("utf-8"))
    for path in support_files:
        try:
            stat = path.stat()
        except OSError:
            continue
        relative = str(path.relative_to(bepinex_root)).replace("\\", "/")
        digest.update(f"{relative}\0{stat.st_size}\0{stat.st_mtime_ns}\n".encode("utf-8"))
    return digest.hexdigest(), support_fingerprint, catalog_fingerprint


def _plugin_source_fingerprint(bepinex_root: Path) -> str:
    """Compatibility helper used by diagnostics and older callers."""
    plugin_sources, support_files = _collect_plugin_sources(bepinex_root)
    return _fingerprint_files(bepinex_root, plugin_sources, support_files)[0]


def _open_cache_database(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    # Plugin reads should not run the complete mod database migration pipeline.
    # The cache table is self-contained and can be created lazily when a user
    # opens the plugin page before the main database has been built.
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS bepinex_plugin_cache (
            game_dir TEXT PRIMARY KEY,
            fingerprint TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            scanned_at TEXT NOT NULL
        )
        """
    )
    return conn


def _read_plugin_cache(db_path: Path, game_dir: str, fingerprint: str) -> tuple[dict[str, Any], str] | None:
    try:
        with _open_cache_database(db_path) as conn:
            row = conn.execute("SELECT payload_json, scanned_at FROM bepinex_plugin_cache WHERE game_dir = ? AND fingerprint = ?", (game_dir, fingerprint)).fetchone()
        if not row:
            return None
        return json.loads(str(row["payload_json"])), str(row["scanned_at"])
    except (OSError, sqlite3.Error, json.JSONDecodeError):
        return None


def _read_latest_plugin_cache(db_path: Path, game_dir: str) -> tuple[dict[str, Any], str, str] | None:
    """Read the previous payload so a changed scan can reuse stable DLL rows."""
    try:
        with _open_cache_database(db_path) as conn:
            row = conn.execute(
                "SELECT payload_json, fingerprint, scanned_at FROM bepinex_plugin_cache WHERE game_dir = ?",
                (game_dir,),
            ).fetchone()
        if not row:
            return None
        return json.loads(str(row["payload_json"])), str(row["fingerprint"]), str(row["scanned_at"])
    except (OSError, sqlite3.Error, json.JSONDecodeError):
        return None


def _write_plugin_cache(db_path: Path, game_dir: str, fingerprint: str, payload: dict[str, Any]) -> str:
    scanned_at = utc_now()
    with _open_cache_database(db_path) as conn:
        conn.execute(
            """INSERT INTO bepinex_plugin_cache (game_dir, fingerprint, payload_json, scanned_at)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(game_dir) DO UPDATE SET fingerprint=excluded.fingerprint, payload_json=excluded.payload_json, scanned_at=excluded.scanned_at""",
            (game_dir, fingerprint, json.dumps(payload, ensure_ascii=False, separators=(",", ":")), scanned_at),
        )
    return scanned_at


def _filter_plugin_payload(payload: dict[str, Any], search: str, category: str, offset: int, limit: int, *, cached: bool, scanned_at: str) -> dict[str, Any]:
    plugins = payload.get("items") or []
    needle = search.strip().lower()
    filtered = [item for item in plugins if (not category or category == "all" or item["category"] == category) and (not needle or needle in " ".join(str(item.get(key) or "") for key in ("name", "plugin_guid", "assembly_name", "relative_path")).lower())]
    offset = max(0, offset)
    limit = max(1, min(1000, limit))
    visible_payload = {key: value for key, value in payload.items() if not str(key).startswith("_")}
    visible_items = [
        {key: value for key, value in item.items() if not str(key).startswith("_")}
        for item in filtered[offset : offset + limit]
    ]
    return {"ok": True, "data": {**visible_payload, "cached": cached, "scanned_at": scanned_at, "total": len(filtered), "offset": offset, "limit": limit, "items": visible_items}}


@dataclass
class AssemblyMetadata:
    assembly_name: str = ""
    assembly_version: str = ""
    plugin_guid: str = ""
    plugin_name: str = ""
    plugin_version: str = ""
    description: str = ""
    dependencies: list[dict[str, str]] = field(default_factory=list)
    processes: list[str] = field(default_factory=list)
    incompatibilities: list[str] = field(default_factory=list)
    assembly_references: list[str] = field(default_factory=list)


def _value(value: Any, default: Any = "") -> Any:
    return getattr(value, "value", value) if value is not None else default


def _heap_string(value: Any) -> str:
    raw = _value(value, "")
    return str(raw or "")


def _compressed_uint(blob: bytes, offset: int) -> tuple[int, int]:
    first = blob[offset]
    if first & 0x80 == 0:
        return first, offset + 1
    if first & 0xC0 == 0x80:
        return ((first & 0x3F) << 8) | blob[offset + 1], offset + 2
    return ((first & 0x1F) << 24) | (blob[offset + 1] << 16) | (blob[offset + 2] << 8) | blob[offset + 3], offset + 4


def _read_ser_strings(blob: bytes) -> list[str]:
    if len(blob) < 2 or blob[:2] != b"\x01\x00":
        return []
    values: list[str] = []
    offset = 2
    while offset < len(blob):
        if blob[offset] == 0xFF:
            values.append("")
            offset += 1
            continue
        try:
            length, start = _compressed_uint(blob, offset)
            end = start + length
            if end > len(blob):
                break
            text = blob[start:end].decode("utf-8")
            if not text or any(ord(char) < 0x20 for char in text):
                break
            values.append(text)
            offset = end
        except (IndexError, UnicodeDecodeError):
            break
    return values


def _attribute_type_name(row: Any) -> str:
    constructor = getattr(row, "Type", None)
    constructor_row = getattr(constructor, "row", None)
    owner = getattr(constructor_row, "Class", None)
    owner_row = getattr(owner, "row", None)
    return _heap_string(getattr(owner_row, "TypeName", ""))


def _blob_bytes(value: Any) -> bytes:
    raw = _value(value, b"")
    return bytes(raw) if isinstance(raw, (bytes, bytearray)) else b""


def read_dotnet_metadata(path: Path) -> AssemblyMetadata:
    if dnfile is None:
        raise RuntimeError("缺少 dnfile，无法解析 .NET DLL 元数据")
    pe = dnfile.dnPE(str(path), fast_load=False)
    try:
        if not getattr(pe, "net", None):
            raise ValueError("不是 .NET 程序集")
        result = AssemblyMetadata()
        tables = pe.net.mdtables
        assembly_rows = getattr(getattr(tables, "Assembly", None), "rows", []) or []
        if assembly_rows:
            row = assembly_rows[0]
            result.assembly_name = _heap_string(row.Name)
            result.assembly_version = f"{row.MajorVersion}.{row.MinorVersion}.{row.BuildNumber}.{row.RevisionNumber}"
        for row in getattr(getattr(tables, "AssemblyRef", None), "rows", []) or []:
            name = _heap_string(row.Name)
            if name and name not in result.assembly_references:
                result.assembly_references.append(name)
        for row in getattr(getattr(tables, "CustomAttribute", None), "rows", []) or []:
            name = _attribute_type_name(row)
            if name not in {"BepInPlugin", "BepInDependency", "BepInProcess", "BepInIncompatibility", "AssemblyDescriptionAttribute"}:
                continue
            strings = _read_ser_strings(_blob_bytes(row.Value))
            if name == "BepInPlugin" and len(strings) >= 3:
                result.plugin_guid, result.plugin_name, result.plugin_version = strings[:3]
            elif name == "BepInDependency" and strings:
                result.dependencies.append({"guid": strings[0], "minimum_version": strings[1] if len(strings) > 1 else ""})
            elif name == "BepInProcess" and strings:
                result.processes.append(strings[0])
            elif name == "BepInIncompatibility" and strings:
                result.incompatibilities.append(strings[0])
            elif name == "AssemblyDescriptionAttribute" and strings:
                result.description = strings[0]
        return result
    finally:
        close = getattr(pe, "close", None)
        if close:
            close()


PLUGIN_DESCRIPTION_CATALOG_PATH = Path(__file__).resolve().parents[1] / "data" / "plugin_descriptions.json"


def load_plugin_descriptions(path: Path = PLUGIN_DESCRIPTION_CATALOG_PATH) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(payload, dict):
        return {}
    catalog = payload.get("catalog")
    rules = payload.get("inference_rules")
    fallbacks = payload.get("fallbacks")
    if not isinstance(catalog, dict) or not isinstance(rules, list) or not isinstance(fallbacks, dict):
        return {}
    return {
        "catalog": {
        str(key).strip().casefold(): str(description).strip()
        for key, description in catalog.items()
        if str(key).strip() and str(description).strip()
        },
        "inference_rules": [
            (tuple(str(keyword).casefold() for keyword in rule.get("keywords", []) if str(keyword).strip()), str(rule.get("description") or "").strip())
            for rule in rules
            if isinstance(rule, dict) and isinstance(rule.get("keywords"), list) and str(rule.get("description") or "").strip()
        ],
        "fallbacks": {str(key): str(description).strip() for key, description in fallbacks.items() if str(description).strip()},
    }


PLUGIN_DESCRIPTION_DATA = load_plugin_descriptions()
PLUGIN_DESCRIPTIONS = PLUGIN_DESCRIPTION_DATA.get("catalog", {})
DESCRIPTION_RULES = PLUGIN_DESCRIPTION_DATA.get("inference_rules", [])
DESCRIPTION_FALLBACKS = PLUGIN_DESCRIPTION_DATA.get("fallbacks", {})


def describe_plugin(metadata: AssemblyMetadata, path: Path, category: str) -> tuple[str, str]:
    identity = " ".join((metadata.plugin_name, metadata.plugin_guid, metadata.assembly_name, path.stem)).lower()
    compact = "".join(char for char in identity if char.isalnum())
    for key, description in PLUGIN_DESCRIPTIONS.items():
        if key in compact:
            return description, "catalog"
    if metadata.description.strip():
        return metadata.description.strip(), "assembly"
    for keywords, description in DESCRIPTION_RULES:
        if any(keyword in identity for keyword in keywords):
            return description, "inferred"
    fallback = DESCRIPTION_FALLBACKS.get(category) or DESCRIPTION_FALLBACKS.get("plugin") or ""
    return fallback, "generic"


def _normalize_identity(value: str) -> str:
    return "".join(char for char in value.casefold() if char.isalnum())


def _read_support_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""


def build_support_index(bepinex_root: Path, support_files: list[Path] | None = None) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    paths = support_files
    if paths is None:
        paths = []
        for folder, pattern in ((bepinex_root / "config", "*.cfg"), (bepinex_root / "Translation", "*.txt")):
            if folder.is_dir():
                paths.extend(path for path in folder.rglob(pattern) if path.is_file())
    for path in paths:
        text = _read_support_text(path)
        if not text:
            continue
        kind = "config" if path.suffix.casefold() == ".cfg" else "translation"
        records.append({
            "kind": kind,
            "path": path,
            "relative_path": str(path.relative_to(bepinex_root.parent)).replace("\\", "/"),
            "stem": _normalize_identity(path.stem),
            "text": text,
            "normalized_text": _normalize_identity(text),
        })
    return records


def _matching_support_files(metadata: AssemblyMetadata, path: Path, support_index: list[dict[str, Any]]) -> list[dict[str, Any]]:
    identities = {
        _normalize_identity(value)
        for value in (metadata.plugin_guid, metadata.plugin_name, metadata.assembly_name, path.stem)
        if len(_normalize_identity(value)) >= 5
    }
    matches = []
    for record in support_index:
        if any(identity == record["stem"] or identity in record["normalized_text"] for identity in identities):
            matches.append(record)
    return matches


def _translation_map(records: list[dict[str, Any]]) -> dict[str, str]:
    translations: dict[str, str] = {}
    for record in records:
        if record["kind"] != "translation":
            continue
        for raw_line in record["text"].splitlines():
            line = raw_line.strip()
            if not line or line.startswith("//") or "=" not in line:
                continue
            source, translated = line.split("=", 1)
            source = re.sub(r"\{\{.*?\}\}|[▲▼]", "", source).strip()
            translated = re.sub(r"\{\{.*?\}\}|[▲▼]|\\n.*$", "", translated).strip()
            if source and translated:
                translations[source.casefold()] = translated
    return translations


def describe_from_support_files(metadata: AssemblyMetadata, path: Path, support_index: list[dict[str, Any]]) -> tuple[str, str, str, list[str]] | None:
    matches = _matching_support_files(metadata, path, support_index)
    configs = [record for record in matches if record["kind"] == "config"]
    translations = [record for record in matches if record["kind"] == "translation"]
    if not configs:
        return None
    translated = _translation_map(translations)
    setting_names: list[str] = []
    restart_required = False
    for record in configs:
        for raw_line in record["text"].splitlines():
            line = raw_line.strip()
            if "restart" in line.casefold():
                restart_required = True
            if not line or line.startswith(("#", "[")) or "=" not in line:
                continue
            key = line.split("=", 1)[0].strip()
            display = translated.get(key.casefold(), key)
            if display and display not in setting_names:
                setting_names.append(display)
    plugin_label = ""
    identity = _normalize_identity(metadata.plugin_name or metadata.plugin_guid or path.stem)
    for value in translated.values():
        clean = value.strip("▲▼ ")
        if "插件" in clean and (identity in _normalize_identity(clean) or not plugin_label):
            plugin_label = clean
    subject = plugin_label or metadata.plugin_name or path.stem
    if setting_names:
        description = f"{subject}，可配置{'、'.join(setting_names[:5])}。"
    else:
        description = f"{subject}；配置文件提供了可调整的插件选项。"
    if restart_required:
        description += "部分设置需要重启游戏后生效。"
    source = "config+translation" if translations else "config"
    confidence = "high" if translations and setting_names else "medium"
    evidence = [record["relative_path"] for record in matches]
    return description, source, confidence, evidence


def _scan_file(
    game_root: Path,
    path: Path,
    category: str,
    support_index: list[dict[str, Any]],
    *,
    stat_result: Any | None = None,
) -> dict[str, Any]:
    if isinstance(stat_result, dict):
        stat_size = int(stat_result["size"])
        stat_modified_ns = int(stat_result["modified_ns"])
    else:
        stat = stat_result or path.stat()
        stat_size = stat.st_size
        stat_modified_ns = stat.st_mtime_ns
    logical_name = _plugin_logical_name(path)
    record: dict[str, Any] = {
        "id": _plugin_id(game_root, path),
        "name": Path(logical_name).stem,
        "category": category,
        "relative_path": str(path.relative_to(game_root)).replace("\\", "/"),
        "file_path": str(path),
        "enabled": not _plugin_is_disabled(path),
        "size": stat_size,
        "modified_ns": stat_modified_ns,
        "metadata_status": "ok",
        "metadata_error": "",
    }
    try:
        metadata = read_dotnet_metadata(path)
        logical_path = path.with_name(logical_name)
        description, description_source = describe_plugin(metadata, logical_path, category)
        support_description = describe_from_support_files(metadata, logical_path, support_index)
        description_confidence = "high" if description_source in {"assembly", "catalog"} else "low"
        description_evidence: list[str] = []
        if support_description and description_source not in {"assembly", "catalog"}:
            description, description_source, description_confidence, description_evidence = support_description
        record.update({
            "assembly_name": metadata.assembly_name,
            "assembly_version": metadata.assembly_version,
            "plugin_guid": metadata.plugin_guid,
            "plugin_name": metadata.plugin_name,
            "plugin_version": metadata.plugin_version,
            "_assembly_description": metadata.description,
            "description": description,
            "description_source": description_source,
            "description_confidence": description_confidence,
            "description_evidence": description_evidence,
            "dependencies": metadata.dependencies,
            "processes": metadata.processes,
            "incompatibilities": metadata.incompatibilities,
            "assembly_references": metadata.assembly_references,
        })
        if metadata.plugin_name:
            record["name"] = metadata.plugin_name
    except Exception as error:  # one malformed DLL must not abort the library scan
        record.update({"metadata_status": "error", "metadata_error": str(error), "description": DESCRIPTION_FALLBACKS.get("metadata_error", ""), "description_source": "error", "description_confidence": "none", "description_evidence": [], "dependencies": [], "processes": [], "incompatibilities": [], "assembly_references": []})
    return record


def _metadata_from_cached_item(item: dict[str, Any]) -> AssemblyMetadata:
    """Rehydrate metadata fields without opening the DLL again."""
    return AssemblyMetadata(
        assembly_name=str(item.get("assembly_name") or ""),
        assembly_version=str(item.get("assembly_version") or ""),
        plugin_guid=str(item.get("plugin_guid") or ""),
        plugin_name=str(item.get("plugin_name") or ""),
        plugin_version=str(item.get("plugin_version") or ""),
        description=str(item.get("_assembly_description") or ""),
        dependencies=[dict(value) for value in (item.get("dependencies") or []) if isinstance(value, dict)],
        processes=[str(value) for value in (item.get("processes") or [])],
        incompatibilities=[str(value) for value in (item.get("incompatibilities") or [])],
        assembly_references=[str(value) for value in (item.get("assembly_references") or [])],
    )


def _refresh_cached_description(
    item: dict[str, Any],
    path: Path,
    category: str,
    support_index: list[dict[str, Any]],
) -> dict[str, Any]:
    """Refresh description text after catalog/config changes using cached metadata."""
    record = dict(item)
    logical_path = path.with_name(_plugin_logical_name(path))
    metadata = _metadata_from_cached_item(record)
    description, description_source = describe_plugin(metadata, logical_path, category)
    support_description = describe_from_support_files(metadata, logical_path, support_index)
    description_confidence = "high" if description_source in {"assembly", "catalog"} else "low"
    description_evidence: list[str] = []
    if support_description and description_source not in {"assembly", "catalog"}:
        description, description_source, description_confidence, description_evidence = support_description
    record.update({
        "description": description,
        "description_source": description_source,
        "description_confidence": description_confidence,
        "description_evidence": description_evidence,
    })
    # Internal metadata is only needed when a future support/catalog refresh
    # occurs.  It is removed from the HTTP payload below.
    return record


def _update_cached_file_record(
    cached_item: dict[str, Any],
    game_root: Path,
    source: dict[str, Any],
    support_index: list[dict[str, Any]],
    *,
    support_changed: bool,
) -> dict[str, Any]:
    path = source["path"]
    record = dict(cached_item)
    record.update({
        "id": _plugin_id(game_root, path),
        "category": source["category"],
        "relative_path": source["relative_path"],
        "file_path": str(path),
        "enabled": not _plugin_is_disabled(path),
        "size": source["size"],
        "modified_ns": source["modified_ns"],
    })
    if support_changed:
        record = _refresh_cached_description(record, path, source["category"], support_index)
    return record


def set_bepinex_plugin_enabled(game_dir: str, relative_path: str, enabled: bool) -> dict[str, Any]:
    root = Path(game_dir).expanduser().resolve()
    if not is_hs2_game_dir(str(root)):
        return {"ok": False, "error": "请选择有效的 HS2 游戏目录"}

    bepinex_root = root / "BepInEx"
    if not bepinex_root.is_dir():
        return {"ok": False, "error": "所选游戏目录中不存在 BepInEx 文件夹"}

    raw_relative_path = str(relative_path or "").strip().replace("\\", "/")
    if not raw_relative_path:
        return {"ok": False, "error": "缺少插件相对路径"}

    try:
        requested_path = root / Path(raw_relative_path)
        if requested_path.is_symlink():
            return {"ok": False, "error": "不支持对符号链接插件进行启用或禁用"}
        plugin_path = requested_path.resolve(strict=False)
    except (OSError, ValueError) as error:
        return {"ok": False, "error": f"插件路径无效：{error}"}

    in_scan_area = False
    for _, folder_name in SCAN_AREAS:
        area_root = (bepinex_root / folder_name).resolve()
        try:
            plugin_path.relative_to(area_root)
            in_scan_area = True
            break
        except ValueError:
            continue
    if not in_scan_area:
        return {"ok": False, "error": "插件必须位于 BepInEx 插件目录内"}

    filename = plugin_path.name
    lowered_filename = filename.casefold()
    disabled_suffix = _plugin_disabled_suffix(filename)
    if disabled_suffix:
        base_filename = _plugin_logical_name_from_name(filename)
        current_enabled = False
    elif lowered_filename.endswith(".dll"):
        base_filename = filename
        current_enabled = True
    else:
        return {"ok": False, "error": "目标文件不是 DLL 插件"}

    if not base_filename.casefold().endswith(".dll"):
        return {"ok": False, "error": "目标文件不是 DLL 插件"}
    if not plugin_path.is_file():
        return {"ok": False, "error": "插件文件不存在，可能已被移动"}

    requested_enabled = bool(enabled)
    if current_enabled == requested_enabled and not (
        not requested_enabled and disabled_suffix not in {"", PLUGIN_DISABLED_SUFFIX}
    ):
        return {
            "ok": True,
            "data": {
                "changed": False,
                "enabled": current_enabled,
                "relative_path": str(plugin_path.relative_to(root)).replace("\\", "/"),
            },
        }

    target_name = base_filename if requested_enabled else f"{base_filename[:-len('.dll')]}{PLUGIN_DISABLED_SUFFIX}"
    target_path = plugin_path.with_name(target_name)
    if target_path.exists() or target_path.is_symlink():
        return {"ok": False, "error": "目标文件已存在，未执行覆盖操作"}

    try:
        plugin_path.rename(target_path)
    except OSError as error:
        return {"ok": False, "error": f"修改插件状态失败：{error}"}

    with _PLUGIN_CACHE_LOCK:
        _PLUGIN_STATUS_CACHE.pop(str(root).casefold(), None)

    return {
        "ok": True,
        "data": {
            "changed": True,
            "enabled": requested_enabled,
            "previous_relative_path": str(plugin_path.relative_to(root)).replace("\\", "/"),
            "relative_path": str(target_path.relative_to(root)).replace("\\", "/"),
        },
    }


def scan_bepinex_plugins(game_dir: str, *, search: str = "", category: str = "", offset: int = 0, limit: int = 500, refresh: bool = False, db_path: Path = DEFAULT_DB_PATH) -> dict[str, Any]:
    root = Path(game_dir).expanduser().resolve()
    if not is_hs2_game_dir(str(root)):
        return {"ok": False, "error": "请选择有效的 HS2 游戏目录"}
    bepinex_root = root / "BepInEx"
    if not bepinex_root.is_dir():
        return {"ok": False, "error": "所选游戏目录中不存在 BepInEx 文件夹"}

    game_identity = str(root).casefold()
    cache_key = (str(db_path.expanduser().resolve()), game_identity)
    plugin_sources, support_files = _collect_plugin_sources(bepinex_root)
    fingerprint, support_fingerprint, catalog_fingerprint = _fingerprint_files(bepinex_root, plugin_sources, support_files)

    previous_payload: dict[str, Any] | None = None
    previous_fingerprint = ""
    previous_scanned_at = ""
    if not refresh:
        with _PLUGIN_CACHE_LOCK:
            memory_entry = _PLUGIN_MEMORY_CACHE.get(cache_key)
        if memory_entry:
            previous_fingerprint, previous_payload, previous_scanned_at = memory_entry
            if previous_fingerprint == fingerprint:
                return _filter_plugin_payload(previous_payload, search, category, offset, limit, cached=True, scanned_at=previous_scanned_at)
        else:
            latest = _read_latest_plugin_cache(db_path, game_identity)
            if latest:
                previous_payload, previous_fingerprint, previous_scanned_at = latest
                _remember_plugin_payload(cache_key, previous_fingerprint, previous_payload, previous_scanned_at)
                if previous_fingerprint == fingerprint:
                    return _filter_plugin_payload(previous_payload, search, category, offset, limit, cached=True, scanned_at=previous_scanned_at)

    # A changed support file only invalidates descriptions.  Metadata fields
    # remain reusable from the old payload, avoiding another dnfile parse for
    # every DLL when one config/translation file changes.
    cache_schema_changed = not previous_payload or previous_payload.get("_cache_schema") != PLUGIN_CACHE_SCHEMA
    support_changed = not previous_payload or previous_payload.get("_support_fingerprint") != support_fingerprint
    catalog_changed = not previous_payload or previous_payload.get("_catalog_fingerprint") != catalog_fingerprint
    previous_items = list((previous_payload or {}).get("items") or [])
    previous_by_key: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for item in previous_items:
        key = (str(item.get("id") or "").casefold(), str(item.get("category") or ""))
        previous_by_key.setdefault(key, []).append(item)

    requires_support_index = support_changed or catalog_changed or cache_schema_changed or refresh
    if not requires_support_index:
        for source in plugin_sources:
            key = (_plugin_id(root, source["path"]), source["category"])
            candidates = previous_by_key.get(key, [])
            if not any(
                int(candidate.get("size", -1)) == source["size"]
                and int(candidate.get("modified_ns", -1)) == source["modified_ns"]
                for candidate in candidates
            ):
                requires_support_index = True
                break
    support_index = build_support_index(bepinex_root, support_files) if requires_support_index else []

    plugins: list[dict[str, Any]] = []
    used_cached_items: set[int] = set()
    for source in plugin_sources:
        path = source["path"]
        key = (_plugin_id(root, path), source["category"])
        candidates = previous_by_key.get(key, [])
        cached_item = next(
            (
                candidate for candidate in candidates
                if id(candidate) not in used_cached_items
                and int(candidate.get("size", -1)) == source["size"]
                and int(candidate.get("modified_ns", -1)) == source["modified_ns"]
            ),
            None,
        )
        if cached_item is not None and not refresh and not catalog_changed and not cache_schema_changed:
            used_cached_items.add(id(cached_item))
            plugins.append(_update_cached_file_record(
                cached_item,
                root,
                source,
                support_index,
                support_changed=support_changed,
            ))
        else:
            plugins.append(_scan_file(root, path, source["category"], support_index, stat_result=source))

    # A DLL in Plugins is not necessarily a BepInEx plugin. Only assemblies with
    # a successfully parsed BepInPlugin attribute and GUID belong in this library.
    plugins = [plugin for plugin in plugins if str(plugin.get("plugin_guid") or "").strip()]

    guid_counts: dict[str, int] = {}
    for plugin in plugins:
        guid = str(plugin.get("plugin_guid") or "").lower()
        if guid:
            guid_counts[guid] = guid_counts.get(guid, 0) + 1
    for plugin in plugins:
        guid = str(plugin.get("plugin_guid") or "").lower()
        plugin["status"] = "duplicate" if guid and guid_counts.get(guid, 0) > 1 else ("unreadable" if plugin["metadata_status"] == "error" else "ready")

    summary = {
        "total": len(plugins),
        "plugins": sum(item["category"] == "plugin" for item in plugins),
        "patchers": sum(item["category"] == "patcher" for item in plugins),
        "core": sum(item["category"] == "core" for item in plugins),
        "metadata_errors": sum(item["metadata_status"] == "error" for item in plugins),
        "duplicates": sum(item["status"] == "duplicate" for item in plugins),
        "described": sum(bool(item.get("description")) and item.get("description_source") != "generic" for item in plugins),
        "with_dependencies": sum(bool(item.get("dependencies")) for item in plugins),
    }
    payload = {
        "bepinex_path": str(bepinex_root),
        "summary": summary,
        "items": plugins,
        "_cache_schema": PLUGIN_CACHE_SCHEMA,
        "_support_fingerprint": support_fingerprint,
        "_catalog_fingerprint": catalog_fingerprint,
    }
    scanned_at = _write_plugin_cache(db_path, game_identity, fingerprint, payload)
    _remember_plugin_payload(cache_key, fingerprint, payload, scanned_at)
    return _filter_plugin_payload(payload, search, category, offset, limit, cached=False, scanned_at=scanned_at)


def list_bepinex_plugin_files(game_dir: str) -> dict[str, Any]:
    """Return DLL filename states without requiring readable BepInEx metadata."""
    root = Path(game_dir).expanduser().resolve()
    if not is_hs2_game_dir(str(root)):
        return {"ok": False, "error": "请选择有效的 HS2 游戏目录"}
    bepinex_root = root / "BepInEx"
    if not bepinex_root.is_dir():
        return {"ok": False, "error": "所选游戏目录中不存在 BepInEx 文件夹"}

    signature = _plugin_directory_signature(bepinex_root)
    game_identity = str(root).casefold()
    with _PLUGIN_CACHE_LOCK:
        cached = _PLUGIN_STATUS_CACHE.get(game_identity)
    if cached and cached[0] == signature:
        return {"ok": True, "data": {"items": [dict(item) for item in cached[1]]}}

    sources, _ = _collect_plugin_sources(bepinex_root, include_support=False)
    items: list[dict[str, Any]] = []
    for source in sources:
        path = source["path"]
        item = {
            "id": _plugin_id(root, path),
            "category": source["category"],
            "relative_path": source["relative_path"],
            "enabled": not _plugin_is_disabled(path),
        }
        # Keep every physical file: active/disabled siblings must be visible
        # to callers so that a switch cannot silently choose a conflicting copy.
        items.append(item)
    _remember_plugin_status(game_identity, signature, items)
    return {"ok": True, "data": {"items": [dict(item) for item in items]}}
