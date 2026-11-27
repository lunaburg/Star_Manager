import json
import sqlite3
from contextlib import closing
from zipfile import ZipFile

from star_manager.core.card_parser import UNCENSOR_SELECTOR_ID
from star_manager.services.card_database import build_card_database
from star_manager.services.card_library import (
    export_character_dependency_package,
    get_character_card_detail,
)
from star_manager.services.mod_database_assets import read_manifest, upsert_zipmod
from star_manager.services.mod_database_core import ZipmodCandidate, init_db, timestamp_to_utc, utc_now
from test_card_metadata import build_character_card


def make_card(tmp_path, plugin_data):
    card = tmp_path / "UserData" / "chara" / "female" / "test.png"
    card.parent.mkdir(parents=True)
    (tmp_path / "HoneySelect2.exe").touch()
    card.write_bytes(build_character_card({UNCENSOR_SELECTOR_ID: plugin_data}))
    return card


def add_provider(conn, tmp_path):
    conn.row_factory = sqlite3.Row
    path = tmp_path / "mods" / "provider.zipmod"
    path.parent.mkdir()
    with ZipFile(path, "w") as archive:
        archive.writestr(
            "manifest.xml",
            """<manifest><guid>provider.package</guid><name>Provider</name>
            <KK_UncensorSelector>
                <body><guid>test.body</guid><displayName>Custom body</displayName></body>
                <penis><guid>test.penis</guid></penis>
                <body><guid>test.balls</guid></body>
            </KK_UncensorSelector></manifest>""",
        )
    stat = path.stat()
    candidate = ZipmodCandidate(
        path=path, relative_path=path.name, file_size=stat.st_size,
        modified_at=timestamp_to_utc(stat.st_mtime), manifest=read_manifest(path),
    )
    upsert_zipmod(conn, candidate, utc_now())


def test_uncensor_detail_and_portable_export(tmp_path):
    make_card(tmp_path, [2, {
        "BodyGUID": " TEST.BODY ", "PenisGUID": "test.penis", "BallsGUID": "test.balls",
        "DisplayPenis": False,
    }])
    db = tmp_path / "index.sqlite"
    out = tmp_path / "export"
    out.mkdir()
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.row_factory = sqlite3.Row
        init_db(conn)
        add_provider(conn, tmp_path)

    details = get_character_card_detail(str(tmp_path), "female/test.png", db_path=db)
    body, penis, balls = details["card"]["dependencies"]
    assert (body["name"], body["mod_id"], body["resource_guid"]) == (
        "Custom body", "provider.package", "TEST.BODY",
    )
    assert body["matched"] and penis["matched"]
    assert balls["mod_id"] == "" and not balls["matched"]

    result = export_character_dependency_package(
        str(tmp_path), "female/test.png", str(out), db_path=db,
    )
    assert result["ok"] and result["exported_zipmod_count"] == 1
    assert result["missing_uncensor_guids"] == ["test.balls"]
    assert result["missing_mod_ids"] == []
    with ZipFile(result["target_path"]) as bundle:
        assert bundle.namelist().count("mods/provider.zipmod") == 1
        manifest = json.loads(bundle.read("Star_Manager_依赖清单.json"))
        assert manifest["dependency_type_counts"]["body"] == 3
        assert [mod["guid"] for mod in manifest["zipmods"]] == ["provider.package"]

    excluded = export_character_dependency_package(
        str(tmp_path), "female/test.png", str(out), compress=False,
        dependency_types=["clothes"], db_path=db,
    )
    assert excluded["ok"] and excluded["exported_zipmod_count"] == 0
    assert excluded["missing_uncensor_guids"] == []


def test_uncensor_index_backfills_unchanged_cards_and_relinks_on_package_changes(tmp_path):
    card = make_card(tmp_path, [2, {"BodyGUID": "test.body", "PenisGUID": None, "BallsGUID": ""}])
    db = tmp_path / "index.sqlite"
    stat = card.stat()
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.row_factory = sqlite3.Row
        init_db(conn)
        conn.execute(
            """
            INSERT INTO character_cards (
                file_path, relative_path, file_name, modified_at, metadata_file_size,
                metadata_modified_ns, parse_status, last_scanned_at
            ) VALUES (?, 'female/test.png', 'test.png', ?, ?, ?, 'ok', '')
            """,
            (str(card.resolve()), timestamp_to_utc(stat.st_mtime), stat.st_size, stat.st_mtime_ns),
        )

    build_card_database(tmp_path, db_path=db, known_card_changes={"added": 0, "removed": 0, "modified": 0})
    with closing(sqlite3.connect(db)) as conn, conn:
        assert conn.execute(
            "SELECT mod_id, slot, resolve_status FROM character_card_dependencies"
        ).fetchall() == [("test.body", "test.body", "missing_zipmod")]
        add_provider(conn, tmp_path)

    stats = build_card_database(
        tmp_path, db_path=db, affected_mod_guids=["provider.package"], target_card_paths=[],
    )
    assert stats["relinked_cards"] == 1
    with closing(sqlite3.connect(db)) as conn, conn:
        assert conn.execute(
            "SELECT mod_id, slot, resolve_status FROM character_card_dependencies"
        ).fetchall() == [("provider.package", "test.body", "resolved")]
        conn.execute("UPDATE zipmods SET scan_status = 'stale'")

    build_card_database(
        tmp_path, db_path=db, affected_mod_guids=["provider.package"], target_card_paths=[],
    )
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute(
            "SELECT mod_id, slot, resolve_status FROM character_card_dependencies"
        ).fetchall() == [("test.body", "test.body", "missing_zipmod")]
