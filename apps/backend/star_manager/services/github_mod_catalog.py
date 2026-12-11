from __future__ import annotations

import json
from pathlib import Path
import re
from threading import Lock
from time import monotonic
from urllib.parse import unquote, urlsplit
from urllib.request import Request, urlopen

from star_manager.services.mod_database_core import DEFAULT_DB_PATH
from star_manager.services.remote_mod_index import cloud_installation_status, normalize_guid


GITHUB_RELEASE_SOURCE = "https://github.com/lunaburg/star-manager-zipmods/releases/download/"
GITHUB_CATALOG_URL = "https://raw.githubusercontent.com/lunaburg/star-manager-zipmods/refs/heads/main/catalog.json"
MAX_CATALOG_BYTES = 32 * 1024 * 1024
CATALOG_TTL = 300
_catalog_lock = Lock()
_catalog_cache: tuple[float, list[dict]] | None = None


def is_github_asset_redirect(url: str) -> bool:
    address = urlsplit(url)
    return address.scheme == "https" and address.netloc == "release-assets.githubusercontent.com"


def parse_catalog(content: bytes) -> list[dict]:
    records = json.loads(content)
    if not isinstance(records, list):
        raise ValueError("The cloud mod catalog must be a JSON array.")

    results = []
    seen_urls = set()
    for row in records:
        if not isinstance(row, dict):
            raise ValueError("Invalid cloud mod catalog record.")
        fields = ("guid", "version", "name", "author", "sha256", "release_tag", "download_url")
        if any(not isinstance(row.get(field), str) for field in fields):
            raise ValueError("Invalid cloud mod catalog text fields.")

        url = row["download_url"]
        tag = row["release_tag"]
        prefix = f"{GITHUB_RELEASE_SOURCE}{tag}/"
        address = urlsplit(url)
        filename = unquote(address.path.rsplit("/", 1)[-1])
        if (
            not normalize_guid(row["guid"])
            or not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9._-]*", tag)
            or not url.startswith(prefix)
            or "/" in url.removeprefix(prefix)
            or address.query
            or address.fragment
            or not filename.lower().endswith(".zipmod")
            or re.search(r'[<>:"/\\|?*\x00-\x1f]', filename)
            or url in seen_urls
            or not re.fullmatch(r"[a-fA-F0-9]{64}", row["sha256"])
            or type(row.get("item_count")) is not int
            or row["item_count"] < 0
            or type(row.get("file_size")) is not int
            or not 0 < row["file_size"] < 2 * 1024**3
        ):
            raise ValueError("Invalid cloud mod catalog entry.")
        seen_urls.add(url)
        results.append({
            **{field: row[field] for field in fields},
            "sha256": row["sha256"].lower(),
            "item_count": row["item_count"],
            "file_size": row["file_size"],
        })
    return results


def load_catalog(*, refresh: bool = False) -> list[dict]:
    global _catalog_cache
    with _catalog_lock:
        if not refresh and _catalog_cache is not None and monotonic() < _catalog_cache[0]:
            return _catalog_cache[1]
        request = Request(GITHUB_CATALOG_URL, headers={"Accept": "application/json", "Cache-Control": "no-cache"})
        with urlopen(request, timeout=12) as response:
            content = response.read(MAX_CATALOG_BYTES + 1)
        if len(content) > MAX_CATALOG_BYTES:
            raise ValueError("The cloud mod catalog is too large.")
        records = parse_catalog(content)
        _catalog_cache = (monotonic() + CATALOG_TTL, records)
        return records


def list_github_mods(game_dir: str, *, refresh: bool = False, db_path: Path = DEFAULT_DB_PATH) -> dict:
    records = load_catalog(refresh=refresh)
    return {"ok": True, "entries": cloud_installation_status(records, game_dir, db_path)}
