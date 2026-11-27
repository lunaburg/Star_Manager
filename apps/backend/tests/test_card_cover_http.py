import io
import json
import os
import sys
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from app.server import RequestHandler  # noqa: E402
from star_manager.core import scene_card  # noqa: E402
from star_manager.services.card_library import prune_legacy_card_previews  # noqa: E402


class CardCoverTests(unittest.TestCase):
    def test_image_routes_serve_original_cover_without_appended_data(self):
        with TemporaryDirectory() as directory:
            game = Path(directory)
            (game / "HoneySelect2.exe").touch()
            output = io.BytesIO()
            Image.new("RGB", (504, 704), "purple").save(output, format="PNG")
            cover = output.getvalue()
            # Split the marker across a probe block to cover the streaming search.
            scene_payload = b"x" * 65526 + scene_card.STUDIO_SCENE_MARKER.encode("utf-8")
            for folder, payload in (
                ("chara", b"character data"),
                ("coordinate", b"clothes data"),
                ("studio/scene", scene_payload),
            ):
                root = game / "UserData" / folder
                root.mkdir(parents=True)
                (root / "封面.png").write_bytes(cover + payload)
            (game / "UserData/studio/scene/plain.png").write_bytes(cover)
            (game / "UserData/chara/truncated.png").write_bytes(cover[:-1])

            with ThreadingHTTPServer(("127.0.0.1", 0), RequestHandler) as server:
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                client = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
                try:
                    query = urlencode({"game_dir": str(game), "path": "封面.png"})
                    for kind in ("cards", "clothes", "scene"):
                        route = f"/library/{kind}/image?{query}"
                        for url in (route, route + "&original=1"):
                            client.request("GET", url)
                            response = client.getresponse()
                            self.assertEqual(response.status, 200, url)
                            self.assertEqual(response.getheader("Content-Type"), "image/png")
                            self.assertEqual(response.read(), cover)
                        client.request("GET", route, headers={"If-None-Match": response.getheader("ETag")})
                        response = client.getresponse()
                        self.assertEqual(response.status, 304)
                        self.assertEqual(response.read(), b"")
                    for kind, path in (("scene", "plain.png"), ("cards", "truncated.png")):
                        query = urlencode({"game_dir": str(game), "path": path})
                        client.request("GET", f"/library/{kind}/image?{query}")
                        response = client.getresponse()
                        self.assertEqual(response.status, 404)
                        response.read()
                finally:
                    client.close()
                    server.shutdown()
                    worker.join(timeout=3)

    def test_scene_tree_warms_cover_checks_and_rechecks_changed_cards(self):
        with TemporaryDirectory() as directory:
            game = Path(directory)
            (game / "HoneySelect2.exe").touch()
            scene = game / "UserData" / "studio" / "scene"
            scene.mkdir(parents=True)
            output = io.BytesIO()
            Image.new("RGB", (12, 8)).save(output, format="PNG")
            cover = output.getvalue()
            marker = scene_card.STUDIO_SCENE_MARKER.encode("utf-8")
            card = scene / "card.png"
            card.write_bytes(cover + marker)
            (scene / "plain.png").write_bytes(cover)

            query = urlencode({"game_dir": str(game)})
            with ThreadingHTTPServer(("127.0.0.1", 0), RequestHandler) as server:
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                client = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
                try:
                    def get(route):
                        client.request("GET", route)
                        response = client.getresponse()
                        return response.status, response.read()

                    image_route = f"/library/scene/image?{query}&path=card.png"
                    with patch.object(scene_card, "has_scene_marker", wraps=scene_card.has_scene_marker) as probe:
                        status, body = get(f"/library/scene/tree?{query}")
                        self.assertEqual(status, 200)
                        self.assertEqual(json.loads(body)["total"], 1)
                        self.assertEqual(probe.call_count, 2)
                        status, body = get(f"/library/scene?{query}")
                        self.assertEqual(status, 200)
                        self.assertEqual(json.loads(body)["total"], 1)
                        self.assertEqual(get(image_route), (200, cover))
                        self.assertEqual(get(f"/library/scene/image?{query}&path=plain.png")[0], 404)
                        self.assertEqual(probe.call_count, 2)

                        previous = card.stat()
                        card.write_bytes(cover + b"x" * len(marker))
                        os.utime(card, ns=(previous.st_atime_ns, previous.st_mtime_ns + 1_000_000_000))
                        self.assertEqual(get(image_route)[0], 404)
                        status, body = get(f"/library/scene?{query}")
                        self.assertEqual(status, 200)
                        self.assertEqual(json.loads(body)["total"], 0)
                        self.assertEqual(probe.call_count, 3)
                finally:
                    client.close()
                    server.shutdown()
                    worker.join(timeout=3)

    def test_cleanup_removes_only_legacy_preview_files(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            shard = root / "card_previews" / "ab" / "cd"
            shard.mkdir(parents=True)
            preview = shard / f"abcd{'0' * 36}.png"
            unrelated = shard / "cover.png"
            wrong_shard = shard / f"dcba{'1' * 36}.png"
            outside = root / preview.name
            for path in (preview, unrelated, wrong_shard, outside):
                path.write_bytes(b"file")
            self.assertEqual(prune_legacy_card_previews(shard.parents[1]), 1)
            self.assertFalse(preview.exists())
            self.assertTrue(all(path.exists() for path in (unrelated, wrong_shard, outside)))
            self.assertEqual(prune_legacy_card_previews(shard.parents[1]), 0)
