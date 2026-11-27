from __future__ import annotations

import argparse
from contextlib import closing
import json
import mimetypes
import os
import sqlite3
import subprocess
import zipfile
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit


TOOL_ROOT = Path(__file__).resolve().parent
DEFAULT_XRM5_HOME = Path(r"D:\desktop_app\XRM5")
MAX_PAGE_SIZE = 100
MAX_THUMBNAIL_BYTES = 12 * 1024 * 1024


def escape_like(value: str) -> str:
    return "%" + value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


class OfflineData:
    def __init__(self, home: Path):
        self.home = home.resolve()
        self.db_dir = self.home / "XrmData" / "cache" / "mods"

    def databases(self) -> list[Path]:
        found = []
        for path in self.db_dir.glob("*.db"):
            try:
                with closing(self.connect(path)) as connection:
                    tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
                    if {"mods", "mod_items", "meta"}.issubset(tables):
                        found.append(path)
            except (OSError, sqlite3.Error):
                continue
        return sorted(found, key=lambda path: path.stat().st_mtime, reverse=True)

    def resolve_db(self, requested: str | None = None) -> Path:
        if requested:
            name = Path(requested).name
            if name != requested or not name.lower().endswith(".db"):
                raise ValueError("Database selection must be a cache filename.")
            path = (self.db_dir / name).resolve()
            if path.parent != self.db_dir.resolve() or not path.is_file():
                raise FileNotFoundError("The selected cache database was not found.")
            return path
        candidates = self.databases()
        if not candidates:
            raise FileNotFoundError(f"No readable mod database was found in {self.db_dir}.")
        return candidates[0]

    @staticmethod
    def connect(path: Path) -> sqlite3.Connection:
        uri = f"{path.resolve().as_uri()}?mode=ro"
        connection = sqlite3.connect(uri, uri=True, timeout=2)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
        return connection

    def db_options(self) -> list[dict]:
        options = []
        for path in self.databases():
            with closing(self.connect(path)) as connection:
                options.append({
                    "name": path.name,
                    "size": path.stat().st_size,
                    "modified": datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds"),
                    "mods": connection.execute("SELECT COUNT(*) FROM mods").fetchone()[0],
                })
        return options

    def summary(self, requested_db: str | None = None) -> dict:
        path = self.resolve_db(requested_db)
        with closing(self.connect(path)) as connection:
            counts = connection.execute(
                """SELECT
                    (SELECT COUNT(*) FROM mods) AS mods,
                    (SELECT COUNT(*) FROM mod_items) AS items,
                    (SELECT COUNT(DISTINCT author) FROM mods WHERE COALESCE(author, '') <> '') AS authors,
                    (SELECT COUNT(*) FROM mods WHERE enabled = 1) AS enabled,
                    (SELECT COUNT(*) FROM mods WHERE valid = 0) AS invalid
                """
            ).fetchone()
            meta = dict(connection.execute("SELECT k, v FROM meta").fetchall())
            authors = [
                row[0]
                for row in connection.execute(
                    "SELECT DISTINCT author FROM mods WHERE COALESCE(author, '') <> '' ORDER BY author COLLATE NOCASE"
                )
            ]
        return {
            "database": path.name,
            "databaseSize": path.stat().st_size,
            "modified": datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds"),
            "game": meta.get("game", "Unknown"),
            "counts": dict(counts),
            "authors": authors,
            "databases": self.db_options(),
        }

    def list_mods(self, params: dict[str, list[str]]) -> dict:
        path = self.resolve_db(self.param(params, "db"))
        page = self.integer_param(params, "page", 1, 1, 1000000)
        limit = self.integer_param(params, "limit", 50, 1, MAX_PAGE_SIZE)
        query = self.param(params, "q").strip()
        author = self.param(params, "author").strip()
        enabled = self.param(params, "enabled")
        valid = self.param(params, "valid")
        sort_fields = {
            "name": "COALESCE(name, file_name) COLLATE NOCASE",
            "file": "file_name COLLATE NOCASE",
            "author": "author COLLATE NOCASE",
            "items": "item_count",
            "size": "size",
            "folder": "dir COLLATE NOCASE",
        }
        sort_key = self.param(params, "sort", "name")
        order = "DESC" if self.param(params, "order", "asc").lower() == "desc" else "ASC"
        sort_sql = sort_fields.get(sort_key, sort_fields["name"])

        clauses = []
        values: list[object] = []
        if query:
            pattern = escape_like(query)
            clauses.append("(name LIKE ? ESCAPE '\\' OR file_name LIKE ? ESCAPE '\\' OR author LIKE ? ESCAPE '\\' OR guid LIKE ? ESCAPE '\\' OR dir LIKE ? ESCAPE '\\')")
            values.extend([pattern] * 5)
        if author:
            clauses.append("author = ?")
            values.append(author)
        if enabled in {"0", "1"}:
            clauses.append("enabled = ?")
            values.append(int(enabled))
        if valid in {"0", "1"}:
            clauses.append("valid = ?")
            values.append(int(valid))
        where = " WHERE " + " AND ".join(clauses) if clauses else ""

        with closing(self.connect(path)) as connection:
            total = connection.execute(f"SELECT COUNT(*) FROM mods{where}", values).fetchone()[0]
            rows = connection.execute(
                f"""SELECT id, name, file_name, version, author, dir, size, item_count,
                           enabled, valid, error, guid, game_match, thumb_kind
                    FROM mods{where}
                    ORDER BY {sort_sql} {order}, id ASC
                    LIMIT ? OFFSET ?""",
                [*values, limit, (page - 1) * limit],
            ).fetchall()
        return {"items": [dict(row) for row in rows], "total": total, "page": page, "limit": limit}

    def list_items(self, params: dict[str, list[str]]) -> dict:
        path = self.resolve_db(self.param(params, "db"))
        page = self.integer_param(params, "page", 1, 1, 1000000)
        limit = self.integer_param(params, "limit", 50, 1, MAX_PAGE_SIZE)
        query = self.param(params, "q").strip()
        category = self.param(params, "category").strip()
        clauses = []
        values: list[object] = []
        if query:
            pattern = escape_like(query)
            clauses.append("(i.name LIKE ? ESCAPE '\\' OR i.item_id LIKE ? ESCAPE '\\' OR m.name LIKE ? ESCAPE '\\' OR m.file_name LIKE ? ESCAPE '\\' OR m.author LIKE ? ESCAPE '\\')")
            values.extend([pattern] * 5)
        if category.isdigit():
            clauses.append("i.cat_no = ?")
            values.append(int(category))
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with closing(self.connect(path)) as connection:
            total = connection.execute(
                f"SELECT COUNT(*) FROM mod_items i JOIN mods m ON m.id = i.mod_id{where}", values
            ).fetchone()[0]
            rows = connection.execute(
                f"""SELECT i.id, i.name, i.item_id, i.cat_no, i.kind, i.possess,
                           i.mod_id, m.name AS mod_name, m.file_name, m.author, m.dir, m.thumb_kind
                    FROM mod_items i JOIN mods m ON m.id = i.mod_id{where}
                    ORDER BY i.name COLLATE NOCASE, i.id
                    LIMIT ? OFFSET ?""",
                [*values, limit, (page - 1) * limit],
            ).fetchall()
        return {"items": [dict(row) for row in rows], "total": total, "page": page, "limit": limit}

    def mod_detail(self, mod_id: int, requested_db: str | None = None) -> dict:
        path = self.resolve_db(requested_db)
        with closing(self.connect(path)) as connection:
            mod = connection.execute("SELECT * FROM mods WHERE id = ?", (mod_id,)).fetchone()
            if mod is None:
                raise KeyError("Mod not found.")
            items = connection.execute(
                "SELECT id, name, item_id, cat_no, kind, possess, main_ab FROM mod_items WHERE mod_id = ? ORDER BY name COLLATE NOCASE LIMIT 250",
                (mod_id,),
            ).fetchall()
        return {"mod": dict(mod), "items": [dict(row) for row in items], "itemsTruncated": len(items) == 250}

    def thumbnail(self, mod_id: int, requested_db: str | None = None) -> tuple[bytes, str]:
        path = self.resolve_db(requested_db)
        with closing(self.connect(path)) as connection:
            row = connection.execute(
                "SELECT path, thumb_kind, thumb_ref FROM mods WHERE id = ?", (mod_id,)
            ).fetchone()
        if row is None:
            raise KeyError("Mod not found.")
        if int(row["thumb_kind"] or 0) != 1 or not row["thumb_ref"]:
            raise FileNotFoundError("This record has no cached image thumbnail.")
        archive = Path(row["path"] or "")
        member = str(row["thumb_ref"]).replace("\\", "/").lstrip("/")
        if ".." in Path(member).parts:
            raise ValueError("Invalid thumbnail member path.")
        if not archive.is_file() or archive.suffix.lower() not in {".zipmod", ".zip"}:
            raise FileNotFoundError("The local zipmod archive is not available.")
        try:
            with zipfile.ZipFile(archive) as package:
                info = package.getinfo(member)
                if info.file_size > MAX_THUMBNAIL_BYTES:
                    raise ValueError("Thumbnail exceeds the 12 MiB read limit.")
                if Path(member).suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
                    raise ValueError("Unsupported thumbnail format.")
                with package.open(info) as image_file:
                    image = image_file.read(MAX_THUMBNAIL_BYTES + 1)
        except KeyError as error:
            raise FileNotFoundError("Thumbnail file is missing from the zipmod.") from error
        if len(image) > MAX_THUMBNAIL_BYTES:
            raise ValueError("Thumbnail exceeds the 12 MiB read limit.")
        content_type = mimetypes.guess_type(member)[0] or "application/octet-stream"
        if not content_type.startswith("image/"):
            raise ValueError("Unsupported thumbnail format.")
        valid_image = (
            (content_type == "image/png" and image.startswith(b"\x89PNG\r\n\x1a\n"))
            or (content_type in {"image/jpeg", "image/pjpeg"} and image.startswith(b"\xff\xd8\xff"))
            or (content_type == "image/webp" and image[:4] == b"RIFF" and image[8:12] == b"WEBP")
        )
        if not valid_image:
            raise ValueError("Thumbnail image header is invalid.")
        return image, content_type

    @staticmethod
    def param(params: dict[str, list[str]], key: str, default: str = "") -> str:
        values = params.get(key, [])
        return values[0] if values else default

    @classmethod
    def integer_param(cls, params: dict[str, list[str]], key: str, default: int, low: int, high: int) -> int:
        try:
            value = int(cls.param(params, key, str(default)))
        except ValueError:
            return default
        return max(low, min(value, high))


class BrowserHandler(BaseHTTPRequestHandler):
    data: OfflineData
    home: Path

    def log_message(self, _format: str, *_args) -> None:
        return

    def do_GET(self) -> None:
        request = urlsplit(self.path)
        params = parse_qs(request.query, keep_blank_values=True)
        try:
            if request.path == "/api/bootstrap":
                self.send_json(self.data.summary(OfflineData.param(params, "db")))
            elif request.path == "/api/mods":
                self.send_json(self.data.list_mods(params))
            elif request.path == "/api/items":
                self.send_json(self.data.list_items(params))
            elif request.path.startswith("/api/mod/") and request.path.endswith("/thumbnail"):
                mod_id = int(request.path.split("/")[3])
                image, content_type = self.data.thumbnail(mod_id, OfflineData.param(params, "db"))
                self.send_bytes(image, content_type)
            elif request.path.startswith("/api/mod/"):
                mod_id = int(request.path.rsplit("/", 1)[1])
                self.send_json(self.data.mod_detail(mod_id, OfflineData.param(params, "db")))
            else:
                self.serve_static(request.path)
        except FileNotFoundError as error:
            self.send_json({"error": str(error)}, 404)
        except ValueError as error:
            self.send_json({"error": str(error)}, 400)
        except KeyError as error:
            self.send_json({"error": str(error)}, 404)
        except sqlite3.Error as error:
            self.send_json({"error": f"Database read failed: {error}"}, 500)

    def do_POST(self) -> None:
        if not self.local_origin_allowed():
            self.send_json({"error": "Requests must come from this local viewer."}, 403)
            return
        request = urlsplit(self.path)
        if request.path != "/api/preview":
            self.send_json({"error": "Unknown action."}, 404)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if size < 1 or size > 4096:
                raise ValueError("Invalid request size.")
            payload = json.loads(self.rfile.read(size))
            mod_id = int(payload.get("modId"))
            detail = self.data.mod_detail(mod_id, payload.get("db"))
            mod_path = Path(detail["mod"].get("path") or "")
            preview = self.home / "XrmUnityPreview.exe"
            if not mod_path.is_file():
                raise FileNotFoundError("The zipmod path recorded in the cache is not available.")
            if mod_path.suffix.lower() not in {".zipmod", ".zip"}:
                raise ValueError("Only local zipmod archives can be sent to the preview program.")
            if not preview.is_file():
                raise FileNotFoundError("XrmUnityPreview.exe was not found beside the XRM5 installation.")
            process = subprocess.Popen([str(preview), str(mod_path)], cwd=str(self.home))
            self.send_json({"ok": True, "pid": process.pid, "fileName": mod_path.name})
        except (ValueError, TypeError, json.JSONDecodeError) as error:
            self.send_json({"error": str(error)}, 400)
        except FileNotFoundError as error:
            self.send_json({"error": str(error)}, 404)
        except sqlite3.Error as error:
            self.send_json({"error": f"Database read failed: {error}"}, 500)
        except OSError as error:
            self.send_json({"error": f"Could not start the preview program: {error}"}, 500)

    def local_origin_allowed(self) -> bool:
        host = self.headers.get("Host", "").split(":", 1)[0].lower()
        if host not in {"127.0.0.1", "localhost"}:
            return False
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        return origin in {f"http://{self.headers['Host']}", f"http://localhost:{self.server.server_port}"}

    def send_json(self, value: dict, status: int = 200) -> None:
        body = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; connect-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def send_bytes(self, body: bytes, content_type: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; img-src 'self'; sandbox")
        self.end_headers()
        self.wfile.write(body)

    def serve_static(self, requested: str) -> None:
        relative = unquote(requested).lstrip("/") or "index.html"
        file_path = (TOOL_ROOT / relative).resolve()
        if not file_path.is_relative_to(TOOL_ROOT) or not file_path.is_file():
            self.send_json({"error": "Not found."}, 404)
            return
        body = file_path.read_bytes()
        content_type = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8" if content_type.startswith("text/") or "javascript" in content_type else content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; connect-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    parser = argparse.ArgumentParser(description="Read-only local browser for an XRM5 mod cache.")
    parser.add_argument("--xrm5-home", type=Path, default=Path(os.environ.get("XRM5_HOME", DEFAULT_XRM5_HOME)))
    parser.add_argument("--host", default="127.0.0.1", choices=["127.0.0.1"])
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()

    data = OfflineData(args.xrm5_home)
    data.resolve_db()
    handler = type("BoundBrowserHandler", (BrowserHandler,), {"data": data, "home": data.home})
    server = ThreadingHTTPServer((args.host, args.port), handler)
    print(f"XRM offline browser: http://{args.host}:{args.port}")
    print(f"Read-only database cache: {data.db_dir}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
