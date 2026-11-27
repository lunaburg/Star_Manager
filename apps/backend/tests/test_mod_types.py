import json
import sqlite3
import sys
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from star_manager.services import mod_database
from star_manager.services.mod_database_assets import get_zipmod_manifest, read_manifest
from star_manager.services.mod_database_core import DATABASE_BUILDER_VERSION, init_db, set_database_metadata
from star_manager.services.mod_database_queries import database_status, list_zipmods


class ModTypeTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.game = self.root / "game"
        (self.game / "mods").mkdir(parents=True)
        self.db = self.root / "index.sqlite"
        for name, options in (
            ("begin_thumbnail_profile", {"return_value": self.root / "profile.jsonl"}),
            ("write_thumbnail_profile", {}),
            ("refresh_zipmod_visibility", {"return_value": {"status": "unavailable"}}),
        ):
            patcher = patch.object(mod_database, name, **options)
            patcher.start()
            self.addCleanup(patcher.stop)

    def archive(self, name, nodes="", guid=None):
        path = self.game / "mods" / f"{name}.zipmod"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("manifest.xml", f"<manifest><guid>{guid or name}</guid>{nodes}</manifest>")
        return path

    def build(self):
        return mod_database.build_database(self.game, self.db, self.root / "thumbs")

    def rows(self):
        return {row["guid"]: row for row in list_zipmods(self.db)["rows"]}

    def test_manifest_classification_and_exact_top_level_nodes(self):
        cases = [
            ("", ("normal",)),
            ("<KK_UncensorSelector><body /></KK_UncensorSelector>", ("uncensor",)),
            ("<MaterialEditor><Shader /></MaterialEditor>", ("shader",)),
            ("<AI_MaterialEditor />", ("shader",)),
            ("<HS2_MaterialEditor />", ("shader",)),
            ("<AI_MaterialEditor /><HS2_MaterialEditor />", ("shader",)),
            ("<KK_UncensorSelector /><MaterialEditor />", ("uncensor", "shader")),
            ("<description>MaterialEditor KK_UncensorSelector</description>", ("normal",)),
            ("<description><MaterialEditor /></description>", ("normal",)),
            ("<materialeditor /><AI_MaterialEditorExtra />", ("normal",)),
        ]
        for index, (nodes, expected) in enumerate(cases):
            with self.subTest(nodes=nodes):
                result = read_manifest(self.archive(str(index), nodes))
                self.assertEqual(result.mod_types, expected)
                self.assertEqual(result.scan_status, "ok")

    def test_unreadable_manifests_are_not_falsely_classified_as_normal(self):
        for index, payload in enumerate((None, "<manifest>", "not xml")):
            path = self.game / "mods" / f"bad{index}.zipmod"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("other" if payload is None else "manifest.xml", payload or "x")
            self.assertEqual(read_manifest(path).mod_types, ())
        self.build()
        self.assertTrue(all(row["mod_types"] == [] for row in self.rows().values()))

    def test_full_build_persists_types_and_manifest_responses_return_them(self):
        self.archive("normal")
        self.archive("uncensor", """
            <KK_UncensorSelector>
                <body><guid> Body.One </guid><displayName> First body </displayName></body>
                <body><guid>Body.Two</guid></body>
                <penis><guid> </guid></penis>
                <other><guid>Other</guid></other>
            </KK_UncensorSelector>
            <KK_UncensorSelector><balls><guid>Balls.One</guid></balls></KK_UncensorSelector>
        """)
        self.archive("shader", "<HS2_MaterialEditor />")
        self.archive("both", "<KK_UncensorSelector /><MaterialEditor />")
        self.build()
        expected = {"normal": ["normal"], "uncensor": ["uncensor"], "shader": ["shader"], "both": ["uncensor", "shader"]}
        for guid, row in self.rows().items():
            self.assertEqual(row["mod_types"], expected[guid])
            response = get_zipmod_manifest(row["id"], self.db)
            self.assertTrue(response["ok"])
            self.assertEqual(response["zipmod"]["mod_types"], expected[guid])
            self.assertEqual(row["item_count"], 0)
            self.assertEqual(response["uncensor_entries"], [
                {"role": "body", "guid": "Body.One", "name": "First body"},
                {"role": "body", "guid": "Body.Two", "name": ""},
                {"role": "balls", "guid": "Balls.One", "name": ""},
            ] if guid == "uncensor" else [])
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(dict(conn.execute("SELECT guid, mod_types_json FROM zipmods")), {
                guid: json.dumps(types) for guid, types in expected.items()
            })

    def test_incremental_reuse_and_changed_manifest_preserve_and_update_types(self):
        self.archive("shader", "<AI_MaterialEditor />")
        self.archive("unchanged", "<KK_UncensorSelector />")
        self.build()
        with patch.object(mod_database, "read_manifest", side_effect=AssertionError("no reread")):
            self.assertTrue(self.build()["database_write_skipped"])
        self.assertEqual(self.rows()["shader"]["mod_types"], ["shader"])
        self.archive("shader")
        self.build()
        self.assertEqual(self.rows()["shader"]["mod_types"], ["normal"])
        self.assertEqual(self.rows()["unchanged"]["mod_types"], ["uncensor"])

    def test_duplicate_cache_retains_its_own_types_when_promoted(self):
        primary = self.archive("primary", "<KK_UncensorSelector />", guid="shared")
        self.build()
        self.archive("duplicate", "<HS2_MaterialEditor />", guid="shared")
        self.build()
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(json.loads(conn.execute("SELECT mod_types_json FROM duplicate_zipmods").fetchone()[0]), ["shader"])
        primary.unlink()
        with patch.object(mod_database, "read_manifest", side_effect=AssertionError("reuse duplicate manifest")):
            self.build()
        self.assertEqual(self.rows()["shared"]["mod_types"], ["shader"])

    def test_version_one_database_is_forced_full_to_fill_classification(self):
        self.archive("shader", "<MaterialEditor />")
        self.build()
        with closing(sqlite3.connect(self.db)) as conn, conn:
            set_database_metadata(conn, "database_version", "1")
            conn.execute("UPDATE zipmods SET mod_types_json = '[]'")
        self.assertTrue(database_status(self.db)["requires_full_rebuild"])
        result = self.build()
        self.assertEqual(result["mode"], "full")
        self.assertEqual(result["database_version"], DATABASE_BUILDER_VERSION)
        self.assertEqual(self.rows()["shader"]["mod_types"], ["shader"])

    def test_schema_migration_keeps_unclassified_rows_and_existing_version(self):
        self.archive("normal")
        self.build()
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.row_factory = sqlite3.Row
            conn.execute("ALTER TABLE zipmods DROP COLUMN mod_types_json")
            conn.execute("ALTER TABLE duplicate_zipmods DROP COLUMN mod_types_json")
            set_database_metadata(conn, "database_version", "1")
            init_db(conn)
            self.assertEqual(conn.execute("SELECT mod_types_json FROM zipmods").fetchone()[0], "[]")
        self.assertEqual(database_status(self.db)["database_version"], "1")

    def test_single_zipmod_index_also_sets_the_type(self):
        path = self.archive("single", "<HS2_MaterialEditor />")
        mod_database.index_single_zipmod(self.game, self.db, self.root / "thumbs", path)
        self.assertEqual(self.rows()["single"]["mod_types"], ["shader"])

    def test_studio_type_requires_exclusively_studio_registrations(self):
        studio_path = "abdata/studio/info/Author/ItemList_01_10_20.csv"
        studio_list = "ID,BigCategory,MidCategory,Name,Manifest,Bundle,Object\n1,10,20,Prop,abdata,studio/a.unity3d,prefab\n"
        map_list = "MAPMOD,,,\n0,Studio map,studio/map.unity3d,scene,abdata\n"
        map_path = "abdata/studio/info/kPlug/Map_kPlug.csv"
        character_list = "205\nID,Kind,Possess,Name,MainManifest,MainAB,MainData\n1,205,1,Clothes,abdata,chara/a.unity3d,prefab\n"
        cases = {
            "props": ({studio_path: studio_list}, "studio"),
            "map": ({map_path: map_list}, "studio"),
            "props-and-map": ({studio_path: studio_list, map_path: map_list}, "studio"),
            "mixed-character": ({studio_path: studio_list, "abdata/list/characustom/list.csv": character_list}, "normal"),
            "mixed-map": ({map_path: map_list, "ABDATA/Map/List/MapInfo/map.Unity3D": b"map"}, "normal"),
            "empty": ({studio_path: studio_list.splitlines()[0]}, "normal"),
            "bad-list": ({studio_path: "broken", map_path: map_list}, "normal"),
            "special": ({studio_path: studio_list}, "uncensor"),
        }
        for guid, (members, expected) in cases.items():
            nodes = "<KK_UncensorSelector />" if expected == "uncensor" else ""
            path = self.archive(guid, nodes)
            with zipfile.ZipFile(path, "a") as archive:
                for member, data in members.items():
                    archive.writestr(member, data)
            self.assertEqual(read_manifest(path).mod_types, (expected,), guid)

        self.build()
        with closing(sqlite3.connect(self.db)) as conn, conn:
            set_database_metadata(conn, "database_version", "2")
            conn.execute("UPDATE zipmods SET mod_types_json = '[\"normal\"]' WHERE guid = 'props'")
        self.assertTrue(database_status(self.db)["requires_full_rebuild"])
        self.assertEqual(self.build()["mode"], "full")

        studio_rows = list_zipmods(self.db, mod_type="studio", limit=2)
        self.assertEqual(studio_rows["total"], 3)
        self.assertTrue(studio_rows["has_more"])
        self.assertEqual({row["guid"] for row in list_zipmods(self.db, mod_type="studio")["rows"]},
                         {"props", "map", "props-and-map"})
        for guid, (_, expected) in cases.items():
            self.assertEqual(self.rows()[guid]["mod_types"], [expected], guid)

    def test_type_filter_uses_array_membership_before_count_and_pagination(self):
        self.archive("normal")
        self.archive("uncensor", "<KK_UncensorSelector />")
        self.archive("shader1", "<MaterialEditor />")
        self.archive("shader2", "<HS2_MaterialEditor />")
        self.archive("both", "<KK_UncensorSelector /><AI_MaterialEditor />")
        self.build()
        for kind, expected in (
            ("normal", {"normal"}),
            ("uncensor", {"uncensor", "both"}),
            ("shader", {"shader1", "shader2", "both"}),
        ):
            result = list_zipmods(self.db, mod_type=kind)
            self.assertEqual({row["guid"] for row in result["rows"]}, expected)
            self.assertEqual(result["total"], len(expected))
            self.assertEqual(result["filters"]["mod_type"], kind)
        first = list_zipmods(self.db, mod_type="shader", limit=1)
        second = list_zipmods(self.db, mod_type="shader", limit=1, offset=1)
        last = list_zipmods(self.db, mod_type="shader", limit=1, offset=2)
        self.assertEqual([page["rows"][0]["guid"] for page in (first, second, last)], ["both", "shader1", "shader2"])
        self.assertEqual([page["has_more"] for page in (first, second, last)], [True, True, False])
        self.assertTrue(all(page["total"] == 3 for page in (first, second, last)))
        self.assertEqual(list_zipmods(self.db)["total"], 5)

    def test_type_filter_combines_with_author_status_usage_and_ignores_unclassified_rows(self):
        self.archive("shader", "<MaterialEditor />")
        self.archive("normal")
        self.archive("legacy")
        self.build()
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("UPDATE zipmods SET author = 'Creator' WHERE guid = 'shader'")
            conn.execute("UPDATE zipmods SET mod_types_json = '[]' WHERE guid = 'legacy'")
        result = list_zipmods(self.db, mod_type="shader", author="reat", status="normal", usage="unused")
        self.assertEqual([row["guid"] for row in result["rows"]], ["shader"])
        self.assertEqual(list_zipmods(self.db, mod_type="shader", author_missing=True)["total"], 0)
        self.assertEqual(list_zipmods(self.db, mod_type="normal")["total"], 1)
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("UPDATE zipmods SET mod_types_json = 'bad json' WHERE guid = 'legacy'")
        self.assertEqual(list_zipmods(self.db, mod_type="shader")["total"], 1)
        self.assertEqual(list_zipmods(self.db, mod_type="not-a-type")["total"], 3)


if __name__ == "__main__":
    unittest.main()
