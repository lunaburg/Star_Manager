import hashlib
import json
import os
import sqlite3
import struct
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from star_manager.services import unity_preview as preview
from star_manager.services.mod_database_assets import _compress_unity_lzma, _repack_unityfs_signature


@pytest.fixture
def sample(tmp_path, monkeypatch):
    game = tmp_path / "game"
    mods = game / "mods"
    mods.mkdir(parents=True)
    archive = mods / "sample.zipmod"
    db = tmp_path / "index.sqlite"
    with sqlite3.connect(db) as conn:
        conn.executescript("""
          CREATE TABLE mod_items(id INTEGER, zipmod_id INTEGER, item_id TEXT, kind TEXT,
            main_manifest TEXT, main_ab TEXT, main_data TEXT, tex_ab TEXT, csv_path TEXT);
          CREATE TABLE zipmods(id INTEGER, file_path TEXT, relative_path TEXT, modified_at TEXT);
        """)
        conn.execute("INSERT INTO zipmods VALUES(1, ?, 'sample.zipmod', '')", (str(archive),))
        conn.execute("INSERT INTO mod_items VALUES(42, 1, '7', '240', 'abdata', 'chara/main.unity3d', 'Selected', '', 'abdata/list/test.csv')")
    monkeypatch.setattr(preview, "runtime_root", lambda: tmp_path / "runtime")
    data = {
        "abdata/chara/main.unity3d": b"main bundle bytes",
        "abdata/list/test.csv": (
            b"240\nID,Name,MainAB,MainData,MainTex,ColorMaskTex,MainTex03,ColorMask03Tex\n"
            b"8,Other,chara/other,Other,wrong,wrong,wrong,wrong\n"
            b"7,Selected,chara/main.unity3d,Selected,color,mask,color3,mask3\n"
        ),
    }
    def write(extra=None):
        with zipfile.ZipFile(archive, "w") as bundle:
            for key, value in (data | (extra or {})).items():
                bundle.writestr(key, value)
    write()
    (game / "abdata/chara").mkdir(parents=True)
    (game / "abdata/chara/mm_base.unity3d").write_bytes(b"clothing compositing")
    return db, archive, write, tmp_path


def test_clothes_preview_prepares_selected_texture_groups_and_read_only_compositor(sample):
    db, archive, write, root = sample
    write({"abdata/chara/mm_base.unity3d": b"mod override must not be used"})
    original = hashlib.sha256(archive.read_bytes()).digest()
    result = preview.prepare_unity_item_preview(42, db)
    assert result["ok"], result
    request = json.loads(Path(result["requestPath"]).read_text(encoding="utf8"))
    assert request["assetName"] == "Selected"
    assert request["hs2"]["clothesTextures"] == [
        {"mainTexture": "color", "maskTexture": "mask"}, {},
        {"mainTexture": "color3", "maskTexture": "mask3"},
    ]
    compositor = Path(request["hs2"]["clothesCompositorPath"])
    assert compositor.parent == Path(result["requestPath"]).parent
    assert compositor.read_bytes() == (root / "game/abdata/chara/mm_base.unity3d").read_bytes()
    assert request["dependencies"] == []
    assert result["warnings"] == []
    assert Path(request["bundlePath"]).read_bytes() == b"main bundle bytes"
    assert hashlib.sha256(archive.read_bytes()).digest() == original


def test_clothes_without_a_complete_texture_pair_does_not_prepare_compositor(sample):
    db, _, write, _ = sample
    write({"abdata/list/test.csv": (
        b"240\nID,Name,MainAB,MainData,MainTex,ColorMaskTex,MainTex02,ColorMask02Tex\n"
        b"7,Selected,chara/main.unity3d,Selected,color,0,0,mask\n"
    )})
    result = preview.prepare_unity_item_preview(42, db)
    assert result["ok"], result
    request_path = Path(result["requestPath"])
    assert "hs2" not in json.loads(request_path.read_text(encoding="utf8"))
    assert not list(request_path.parent.glob("*-mm_base.unity3d"))


def test_heel_preview_uses_archive_local_shoe_id_and_joint_transforms(sample):
    db, archive, write, _ = sample
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE mod_items SET item_id = '0', kind = '247' WHERE id = 42")
    write({
        "abdata/list/test.csv": b"247\nID,Name,MainAB,MainData\n0,Selected,chara/main.unity3d,Selected\n",
        "abdata/list/other.csv": b"247\nID,Name,MainAB,MainData\n9,Other,chara/main.unity3d,Other\n",
        "manifest.xml": b"""<manifest><guid>test.shoes</guid><AI_HeelsData>
            <heel id="9"><root vec="0,0.25,0"/></heel>
            <heel id="0"><root vec="10,0.55,12"/><foot01>
                <roll vec="40, 5, -6,0" min="0,0,-10" max="35,4,10"/>
                <move vec="1,2,3"/><scale vec="0.95,1,1.05"/>
            </foot01><foot02/><toes01 fixed="false"><roll vec="-25,0,0"/></toes01></heel>
        </AI_HeelsData></manifest>""",
    })
    original = hashlib.sha256(archive.read_bytes()).digest()

    result = preview.prepare_unity_item_preview(42, db)
    assert result["ok"], result
    request = json.loads(Path(result["requestPath"]).read_text(encoding="utf8"))
    pose = request["heelPose"]
    assert request["clothingKind"] == 247
    assert pose["enabled"] is True
    assert pose["rootHeight"] == 0.55
    assert pose["ankle"] == {
        "fixedRotation": False,
        "move": {"x": 1, "y": 2, "z": 3},
        "scale": {"x": 0.95, "y": 1, "z": 1.05},
        "roll": {"x": 40, "y": 5, "z": -6},
        "rollMin": {"x": 0, "y": 0, "z": -10},
        "rollMax": {"x": 35, "y": 4, "z": 10},
    }
    assert pose["foot"]["scale"] == {"x": 1, "y": 1, "z": 1}
    assert pose["toes"]["fixedRotation"] is True
    assert pose["toes"]["roll"]["x"] == -25
    assert hashlib.sha256(archive.read_bytes()).digest() == original


@pytest.mark.parametrize(("kind", "entries"), [
    ("247", ""),
    ("247", '<heel id="9"/><heel id="7"/>'),
    ("247", '<heel id="8"/><heel id="8"/><heel id="7"/>'),
    ("247", '<heel id="x"/><heel id="7"/>'),
    ("247", '<heel id="7">'),
    ("240", '<heel id="7"/>'),
])
def test_heel_preview_ignores_unregistered_or_malformed_heel_data(sample, kind, entries):
    db, _, write, _ = sample
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE mod_items SET kind = ? WHERE id = 42", (kind,))
    write({
        "abdata/list/test.csv": (
            f"{kind}\nID,Name,MainAB,MainData\n"
            "7,Selected,chara/main.unity3d,Selected\n8,Other,chara/main.unity3d,Other\n"
        ).encode(),
        "manifest.xml": f"<manifest><guid>test.shoes</guid><AI_HeelsData>{entries}</AI_HeelsData></manifest>",
    })
    result = preview.prepare_unity_item_preview(42, db)
    assert result["ok"], result
    request = json.loads(Path(result["requestPath"]).read_text(encoding="utf8"))
    assert "heelPose" not in request


def test_mannequin_hair_uses_the_game_shader_without_a_hair_mod_in_the_index(sample):
    db, _, write, root = sample
    shader = root / "game/abdata/chara/hair_shader_mat.unity3d"
    shader.write_bytes(b"game hair shaders")
    write({"abdata/chara/hair_shader_mat.unity3d": b"clothing must not override hair shaders"})

    result = preview.prepare_unity_item_preview(42, db)
    assert result["ok"], result
    request = json.loads(Path(result["requestPath"]).read_text(encoding="utf-8"))
    assert Path(request["mannequinHairShaderBundle"]) == shader
    assert request["dependencies"] == []

    shader.unlink()
    result = preview.prepare_unity_item_preview(42, db)
    assert result["ok"], result
    assert "mannequinHairShaderBundle" not in json.loads(Path(result["requestPath"]).read_text(encoding="utf-8"))


def test_builtin_clothing_uses_the_exact_indexed_list_row(sample, monkeypatch):
    db, _, _, root = sample
    game = root / "game"
    (game / "abdata/chara/main.unity3d").write_bytes(b"base game clothes")
    (game / "abdata/list").mkdir()
    source = game / "abdata/list/00.unity3d"
    source.write_bytes(b"list")
    with sqlite3.connect(db) as conn:
        conn.execute("""CREATE TABLE builtin_items(id INTEGER, item_id TEXT, category_no TEXT,
                     game_dir TEXT, source_path TEXT, source_asset TEXT, main_ab TEXT, main_data TEXT, updated_at TEXT)""")
        conn.execute("INSERT INTO builtin_items VALUES(7, '4', '240', ?, 'abdata/list/00.unity3d', 'top', 'chara/main.unity3d', 'Selected', '')", (str(game),))
    rows = (
        ("other", {"ID": "4", "MainData": "Selected", "MainTex": "wrong", "ColorMaskTex": "wrong"}),
        ("top", {"ID": "4", "MainData": "Other", "MainTex": "wrong", "ColorMaskTex": "wrong"}),
        ("top", {"ID": "4", "MainData": "Selected", "MainTex": "base", "ColorMaskTex": "mask"}),
    )
    monkeypatch.setattr(preview, "_game_list_rows", lambda path, kind: rows if (path, kind) == (source, "240") else ())
    result = preview.prepare_unity_item_preview("builtin:7", db)
    assert result["ok"], result
    request = json.loads(Path(result["requestPath"]).read_text(encoding="utf8"))
    assert request["hs2"]["clothesTextures"] == [{"mainTexture": "base", "maskTexture": "mask"}, {}, {}]


def test_patterns_resolve_from_game_lists_and_reject_ambiguous_or_missing_ids(sample, monkeypatch):
    db, archive, write, root = sample
    game = root / "game"
    listing = game / "abdata/list/characustom"
    listing.mkdir(parents=True)
    for filename in ("00.unity3d", "34.unity3d"):
        (listing / filename).write_bytes(b"list")
    asset = game / "abdata/chara/pattern.unity3d"
    asset.write_bytes(b"original pattern bundle")
    write({"abdata/chara/pattern.unity3d": b"mod override"})

    def patterns(path, category):
        assert category == "348"
        def row(identifier, resource, texture):
            return "pattern", {"ID": identifier, "MainTexAB": resource, "MainTex": texture}
        if path.name == "00.unity3d":
            return (row("0", "chara/pattern.unity3d", "none"), row("14", "chara/pattern.unity3d", "dots"),
                    row("17", "chara/pattern.unity3d", "stripes"), row("18", "chara/missing.unity3d", "missing"),
                    row("19", "../outside.unity3d", "outside"))
        return (row("17", "chara/pattern.unity3d", "duplicate"),)

    monkeypatch.setattr(preview, "_game_list_rows", patterns)
    result = preview.prepare_unity_item_preview(42, db)
    assert result["ok"], result
    request = json.loads(Path(result["requestPath"]).read_text(encoding="utf8"))
    assert request["hs2"]["clothesPatterns"] == [{"id": 14, "bundlePath": str(asset), "texture": "dots"}]
    assert request["dependencies"] == []
    assert archive.is_file()


def test_rejects_traversal_and_removes_partial_session(sample):
    db, _, _, root = sample
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE mod_items SET main_ab='../outside.unity3d'")
    result = preview.prepare_unity_item_preview(42, db)
    assert not result["ok"]
    assert list((root / "runtime/model_previews/unity").iterdir()) == []


def test_rejects_case_ambiguous_bundle(sample):
    db, _, write, _ = sample
    write({"abdata/chara/MAIN.unity3d": b"other"})
    assert "歧义" in preview.prepare_unity_item_preview(42, db)["error"]


def test_missing_item_does_not_create_session(sample):
    db, _, _, root = sample
    assert not preview.prepare_unity_item_preview(100, db)["ok"]
    assert not (root / "runtime").exists()


@pytest.mark.parametrize("state,game_bundle", [("mannequin", False), ("", True)])
def test_female_pose_uses_selected_csv_state_and_accepts_a_controller_in_game_abdata(sample, state, game_bundle):
    db, _, write, root = sample
    main_ab = "chara/base.unity3d" if game_bundle else "chara/main.unity3d"
    if game_bundle:
        (root / "game/abdata" / main_ab).write_bytes(b"game controller")
    write({"abdata/list/test.csv": (
        f"501\nID,Name,MainAB,MainData,Clip,IKAB\n"
        f"7,Selected,{main_ab},Selected,{state},chara/unused_ik.unity3d\n"
        f"8,Other,{main_ab},Selected,other-state,\n"
    ).encode()})
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE mod_items SET kind='501', main_ab=?", (main_ab,))
    result = preview.prepare_unity_item_preview(42, db)
    assert result["ok"], result
    request = json.loads(Path(result["requestPath"]).read_text(encoding="utf8"))
    assert request["femalePose"] is True
    assert request["poseState"] == state
    assert Path(request["bundlePath"]).read_bytes() == (b"game controller" if game_bundle else b"main bundle bytes")
    assert request["dependencies"] == []


def test_external_texture_dependency_without_clothing_compositor(sample):
    db, _, write, root = sample
    write({"abdata/chara/mm_base.unity3d": b"mod override must not be used"})
    game = root / "game"
    (game / "abdata/chara/mm_base.unity3d").unlink()
    (game / "abdata/chara/tex.unity3d").write_bytes(b"texture bundle")
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE mod_items SET tex_ab='chara/tex.unity3d'")
    result = preview.prepare_unity_item_preview(42, db)
    assert result["ok"] and result["warnings"] == []
    request = json.loads(Path(result["requestPath"]).read_text(encoding="utf8"))
    assert "hs2" not in request
    texture, = map(Path, request["dependencies"])
    assert texture.read_bytes() == b"texture bundle"


@pytest.mark.parametrize("tex_ab", ["texture5_D-DXT5", "chara/missing.unity3d", "../outside.unity3d"])
def test_preview_keeps_main_bundle_when_optional_texture_cannot_be_used(sample, tex_ab):
    db, _, write, _ = sample
    write({"abdata/list/test.csv": (
        "356\nID,Name,MainAB,MainData,TexAB\n"
        f"7,Selected,chara/main.unity3d,Selected,{tex_ab}\n"
    ).encode("utf-8")})
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE mod_items SET kind='356'")
    result = preview.prepare_unity_item_preview(42, db)
    assert result["ok"], result
    request_path = Path(result["requestPath"])
    request = json.loads(request_path.read_text(encoding="utf8"))
    assert request["assetName"] == "Selected"
    assert Path(request["bundlePath"]).read_bytes() == b"main bundle bytes"
    assert request["dependencies"] == []
    warning, = result["warnings"]
    assert tex_ab in warning


def test_hair_prepares_mannequin_and_keeps_csv_material_context(sample):
    db, _, write, root = sample
    write({"abdata/list/test.csv": (
        b"300\nID,Name,MainAB,MainData,TexD,TexC,Weights\n"
        b"8,Other,chara/other.unity3d,Other,wrong,wrong,1\n"
        b"7,Selected,chara/main.unity3d,Selected,dithered,cutout,2\n"
    )})
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE mod_items SET kind='300'")
    chara = root / "game/abdata/chara"
    (chara / "30").mkdir()
    face = chara / "30/fo_head_30.unity3d"
    face.write_bytes(b"face material bundle")
    (chara / "hair_shader_mat.unity3d").write_bytes(b"hair shader bundle")
    result = preview.prepare_unity_item_preview(42, db)
    assert result["ok"] and result["warnings"] == []
    request = json.loads(Path(result["requestPath"]).read_text(encoding="utf8"))
    assert request["hairKind"] == 300 and request["hairWeights"] == 2
    assert Path(request["mannequinFaceBundle"]) == face
    assert Path(request["mannequinBodyBundle"]) == chara / "mm_base.unity3d"
    assert request["hs2"] == {
        "allowPrefabTextureFallback": True, "hairTexture": "dithered", "hairShaderMaterial": "hair_dithering",
    }
    shader, = map(Path, request["dependencies"])
    assert shader.read_bytes() == b"hair shader bundle"


def test_duplicate_csv_id_is_explicit_error(sample):
    db, _, write, _ = sample
    write({"abdata/list/test.csv": b"ID,Name,MainAB,MainData\n7,A,a,a\n7,B,b,b\n"})
    assert "重复 ID" in preview.prepare_unity_item_preview(42, db)["error"]


@pytest.mark.parametrize("kind", ["240", "300", "301", "302", "303"])
def test_texture_preflight_caches_repaired_and_clean_bundles(sample, monkeypatch, kind):
    db, archive, write, root = sample
    write({"abdata/chara/main.unity3d": b"UnityFS\0main"})
    original = hashlib.sha256(archive.read_bytes()).digest()
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE mod_items SET kind=?, tex_ab='chara/tex.unity3d'", (kind,))
    external = root / "game/abdata/chara/tex.unity3d"
    external.write_bytes(b"UnityFS\0external")
    hair_shader = external.with_name("hair_shader_mat.unity3d")
    hair_shader.write_bytes(b"UnityFS\0game hair shader")
    checked = []

    def repair(target):
        checked.append(target)
        if target.name.endswith("main.unity3d"):
            target.write_bytes(b"UnityFS\0repaired")
            return 1, False
        return 0, False

    monkeypatch.setattr(preview, "UnityPy", object())
    monkeypatch.setattr(preview, "_repair_preview_texture_mips", repair)
    for expected in [{"checkedBundles": 2, "cacheHits": 0}, {"checkedBundles": 0, "cacheHits": 2}]:
        result = preview.prepare_unity_item_preview(42, db)
        assert result["ok"] and result["repairedTextures"] == 1
        assert result["texturePreflight"] == expected
        request_path = Path(result["requestPath"])
        request = json.loads(request_path.read_text(encoding="utf8"))
        main = Path(request["bundlePath"])
        texture, *shared_dependencies = map(Path, request["dependencies"])
        assert main.parent == texture.parent == request_path.parent
        assert main.read_bytes() == b"UnityFS\0repaired"
        assert texture.read_bytes() == b"UnityFS\0external"
        assert [path.read_bytes() for path in shared_dependencies] == (
            [hair_shader.read_bytes()] if kind != "240" else []
        )
    assert len(checked) == 2
    assert external.read_bytes() == b"UnityFS\0external"
    assert hashlib.sha256(archive.read_bytes()).digest() == original


def test_texture_cache_invalidates_by_content_and_version_not_csv(sample, monkeypatch):
    db, archive, write, _ = sample
    main = "abdata/chara/main.unity3d"
    write({main: b"UnityFS\0one"})
    monkeypatch.setattr(preview, "UnityPy", object())
    monkeypatch.setattr(preview, "_repair_preview_texture_mips", lambda *_: (0, False))

    def check_miss():
        result = preview.prepare_unity_item_preview(42, db)
        assert result["ok"] and result["texturePreflight"] == {"checkedBundles": 1, "cacheHits": 0}

    check_miss()
    stat = archive.stat()
    write({main: b"UnityFS\0two"})
    os.utime(archive, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert archive.stat().st_size == stat.st_size
    check_miss()
    write({main: b"UnityFS\0two", "abdata/list/test.csv": b"ID,MainAB,MainData,MainTex\n7,a,Selected,different\n"})
    result = preview.prepare_unity_item_preview(42, db)
    assert result["ok"] and result["texturePreflight"] == {"checkedBundles": 0, "cacheHits": 1}
    monkeypatch.setattr(preview, "TEXTURE_PREFLIGHT_VERSION", "clothes-dxt-single-mip-v1")
    check_miss()


def _preview_test_lzma_bundle(payloads, flags):
    prefix = b"UnityFS\0" + struct.pack(">I", 6) + b"5.x\0" + b"2018.2.21f1\0"
    blocks = [_compress_unity_lzma(payload) for payload in payloads]
    info = bytes(range(16)) + struct.pack(">I", len(blocks))
    for payload, block in zip(payloads, blocks):
        info += struct.pack(">IIH", len(payload), len(block), 0x41)
    info += struct.pack(">IQQI", 1, 0, sum(map(len, payloads)), 0) + b"CAB-preview.resS\0"
    encoded_info = _compress_unity_lzma(info) if flags & 1 else info
    packed = b"".join(blocks)
    header = prefix + struct.pack(
        ">QIII", len(prefix) + 20 + len(encoded_info) + len(packed), len(encoded_info), len(info), flags,
    )
    return header + (packed + encoded_info if flags & 0x80 else encoded_info + packed)


@pytest.mark.parametrize(("flags", "tail", "block_count", "legacy"), [
    (0x40, b"", 1, False), (0x40, b"trailer", 1, False),
    (0xC0, b"", 1, False), (0xC1, b"", 3, True),
])
def test_preflight_reuses_decoded_bundle_across_sessions(sample, monkeypatch, flags, tail, block_count, legacy):
    pytest.importorskip("UnityPy")
    from UnityPy.enums import CompressionFlags
    from UnityPy.helpers.CompressionHelper import DECOMPRESSION_MAP

    db, archive, write, root = sample
    payloads = [bytes([i]) * 131072 for i in range(block_count)]
    payload = b"".join(payloads)
    bundle = _preview_test_lzma_bundle(payloads, flags)
    write({"abdata/chara/main.unity3d": bundle + tail})
    archive_digest = hashlib.sha256(archive.read_bytes()).digest()
    monkeypatch.setattr(preview, "MIN_PREVIEW_HANDOFF_BYTES", 1)
    monkeypatch.setattr(preview.shutil, "disk_usage", lambda *_: SimpleNamespace(free=2**30))
    decode = DECOMPRESSION_MAP[CompressionFlags.LZMA]
    calls = []

    def track_decode(packed, size):
        calls.append(size)
        return decode(packed, size)

    monkeypatch.setitem(DECOMPRESSION_MAP, CompressionFlags.LZMA, track_decode)

    def prepare(expected_preflight):
        result = preview.prepare_unity_item_preview(42, db)
        assert result["ok"] and result["warnings"] == []
        assert result["repairedTextures"] == 0
        assert result["texturePreflight"] == expected_preflight
        request = json.loads(Path(result["requestPath"]).read_text(encoding="utf8"))
        return Path(request["bundlePath"]), request.get("mainBundleReuseKey")

    cold_path, cold_key = prepare({"checkedBundles": 1, "cacheHits": 0})
    assert cold_key
    fast_copy = cold_path.read_bytes()
    expected = _repack_unityfs_signature(bundle)
    assert fast_copy.endswith(payload) and _repack_unityfs_signature(fast_copy) == expected
    expected_decodes = len(payloads) + bool(flags & 1)
    assert len(calls) == expected_decodes
    assert calls[-block_count:] == list(map(len, payloads))
    entry, = (root / "runtime/unity_texture_preflight").glob("*.cache")
    header = preview.TEXTURE_CACHE_HEADER.pack(0, len(fast_copy))
    cached = entry.with_suffix(".unity3d")
    assert entry.read_bytes() == header
    assert cached.samefile(cold_path)
    if legacy:
        cached.unlink()
        entry.write_bytes(header + fast_copy)
    warm_path, warm_key = prepare({"checkedBundles": 0, "cacheHits": 1})
    assert warm_path.read_bytes() == fast_copy
    assert cached.samefile(warm_path)
    assert warm_key and (warm_key != cold_key if legacy else warm_key == cold_key)
    assert entry.read_bytes() == header
    assert len(calls) == expected_decodes

    cached.unlink()
    regenerated, regenerated_key = prepare({"checkedBundles": 1, "cacheHits": 0})
    assert regenerated.read_bytes() == fast_copy
    assert regenerated_key and regenerated_key != warm_key

    def no_hardlinks(*args):
        raise OSError("filesystem does not support hard links")

    monkeypatch.setattr(preview.os, "link", no_hardlinks)
    copied, copied_key = prepare({"checkedBundles": 0, "cacheHits": 1})
    assert copied_key is None
    assert copied.read_bytes() == fast_copy and not cached.samefile(copied)
    monkeypatch.setattr(preview.shutil, "disk_usage", lambda *_: SimpleNamespace(free=0))
    original, original_key = prepare({"checkedBundles": 0, "cacheHits": 1})
    assert original_key is None and original.read_bytes() == bundle + tail
    assert hashlib.sha256(archive.read_bytes()).digest() == archive_digest


@pytest.mark.parametrize("flags", [0x40, 0xC1])
def test_parallel_preview_matches_serial_bundle(flags, monkeypatch):
    pytest.importorskip("UnityPy")
    payloads = [bytes([index]) * (131072 + index) for index in range(40)]
    bundle = _preview_test_lzma_bundle(payloads, flags)
    monkeypatch.setattr(preview, "MIN_PREVIEW_HANDOFF_BYTES", 1)
    monkeypatch.setattr(preview, "_preview_lzma_workers", lambda *_: 1)
    _, serial_parts = preview._load_texture_preflight(bundle)

    calls = []
    decode = preview._decode_parallel_preview_blocks

    def track(blocks, size, workers):
        calls.append((len(blocks), size, workers))
        return decode(blocks, size, workers)

    monkeypatch.setattr(preview, "_preview_lzma_workers", lambda *_: 4)
    monkeypatch.setattr(preview, "_decode_parallel_preview_blocks", track)
    _, parallel_parts = preview._load_texture_preflight(bundle)
    assert calls == [(len(payloads), sum(map(len, payloads)), 4)]
    assert b"".join(parallel_parts) == b"".join(serial_parts)
    assert _repack_unityfs_signature(b"".join(parallel_parts)) == _repack_unityfs_signature(bundle)

    def fail(*_):
        raise RuntimeError("worker initialization failed")

    monkeypatch.setattr(preview, "_decode_parallel_preview_blocks", fail)
    _, fallback_parts = preview._load_texture_preflight(bundle)
    assert b"".join(fallback_parts) == b"".join(serial_parts)


def test_preview_worker_count_uses_half_the_cpu_and_only_scales_large_bundles(monkeypatch):
    cpu_function = "process_cpu_count" if hasattr(preview.os, "process_cpu_count") else "cpu_count"
    monkeypatch.setattr(preview.os, cpu_function, lambda: 32)
    assert preview._preview_lzma_workers(1, 96 * 1024 * 1024) == 1
    assert preview._preview_lzma_workers(438, 55 * 1024 * 1024) == 4
    assert preview._preview_lzma_workers(856, 107 * 1024 * 1024) == 16
    monkeypatch.setattr(preview.os, cpu_function, lambda: 6)
    assert preview._preview_lzma_workers(856, 107 * 1024 * 1024) == 3


@pytest.mark.parametrize("condition", ["size-limit", "low-disk", "write-failed", "unknown-tail"])
def test_skips_optional_preview_handoff_if_it_cannot_be_used(tmp_path, monkeypatch, condition):
    pytest.importorskip("UnityPy")
    original = _preview_test_lzma_bundle([b"preview data\0" * 8192], 0x40)
    if condition == "unknown-tail":
        original += b"x" * 65
    target = tmp_path / "sample.unity3d"
    target.write_bytes(original)
    monkeypatch.setattr(preview, "MIN_PREVIEW_HANDOFF_BYTES", 1)
    monkeypatch.setattr(preview.shutil, "disk_usage", lambda *_: SimpleNamespace(free=0 if condition == "low-disk" else 2**30))
    if condition == "size-limit":
        monkeypatch.setattr(preview, "MAX_PREVIEW_HANDOFF_BYTES", 65536)

    calls = []

    def reject_write(*args):
        calls.append(args)
        raise OSError("test write failure")

    monkeypatch.setattr(preview, "_replace_preview_bundle", reject_write)
    assert preview._repair_preview_texture_mips(target) == (0, False)
    assert bool(calls) == (condition == "write-failed")
    assert target.read_bytes() == original


def test_texture_preflight_falls_back_without_caching_a_parse_failure(sample, monkeypatch):
    db, _, write, root = sample
    original = b"UnityFS\0malformed"
    write({"abdata/chara/main.unity3d": original})
    monkeypatch.setattr(preview, "UnityPy", object())

    def fail(*_):
        raise ValueError("parse failure")

    monkeypatch.setattr(preview, "_repair_preview_texture_mips", fail)
    result = preview.prepare_unity_item_preview(42, db)
    assert result["ok"] and result["warnings"]
    request = json.loads(Path(result["requestPath"]).read_text(encoding="utf8"))
    assert Path(request["bundlePath"]).read_bytes() == original
    assert not (root / "runtime/unity_texture_preflight").exists()


def test_texture_repair_is_still_used_when_cache_is_unavailable(sample, monkeypatch):
    db, _, write, root = sample
    write({"abdata/chara/main.unity3d": b"UnityFS\0original"})
    cache = root / "runtime/unity_texture_preflight"
    cache.parent.mkdir()
    cache.touch()
    monkeypatch.setattr(preview, "UnityPy", object())

    def repair(target):
        target.write_bytes(b"UnityFS\0repaired")
        return 1, False

    monkeypatch.setattr(preview, "_repair_preview_texture_mips", repair)
    result = preview.prepare_unity_item_preview(42, db)
    assert result["ok"] and result["repairedTextures"] == 1
    assert result["texturePreflight"] == {"checkedBundles": 1, "cacheHits": 0}
    request = json.loads(Path(result["requestPath"]).read_text(encoding="utf8"))
    assert Path(request["bundlePath"]).read_bytes() == b"UnityFS\0repaired"


def test_corrupt_texture_cache_is_rechecked_and_old_entries_are_evicted(sample, monkeypatch):
    db, _, write, root = sample
    bundle = "abdata/chara/main.unity3d"
    write({bundle: b"UnityFS\0first"})
    monkeypatch.setattr(preview, "UnityPy", object())
    monkeypatch.setattr(preview, "_repair_preview_texture_mips", lambda *_: (1, False))
    monkeypatch.setattr(preview, "TEXTURE_CACHE_MAX_ENTRIES", 1)
    assert preview.prepare_unity_item_preview(42, db)["ok"]
    cache = root / "runtime/unity_texture_preflight"
    first, = cache.glob("*.cache")
    payload = first.with_suffix(".unity3d")
    first.write_bytes(b"corrupt")
    assert preview.prepare_unity_item_preview(42, db)["texturePreflight"]["checkedBundles"] == 1
    payload.unlink()
    assert preview.prepare_unity_item_preview(42, db)["texturePreflight"]["checkedBundles"] == 1
    linked = preview.prepare_unity_item_preview(42, db)
    assert linked["texturePreflight"]["cacheHits"] == 1
    request = json.loads(Path(linked["requestPath"]).read_text(encoding="utf-8"))
    in_use = Path(request["bundlePath"])
    assert payload.samefile(in_use)
    os.utime(first, (1, 1))
    write({bundle: b"UnityFS\0next"})
    assert preview.prepare_unity_item_preview(42, db)["ok"]
    assert not first.exists()
    assert not payload.exists()
    assert in_use.read_bytes() == b"UnityFS\0first"
    assert len(list(cache.glob("*.cache"))) == 1


@pytest.mark.parametrize(("can_handoff", "free_disk", "expected_packers"), [
    (False, 2**30, ["lz4"]),
    (True, 2**30, ["none"]),
    (True, 0, ["none", "lz4"]),
])
def test_bundle_preflight_repairs_unlisted_textures_and_preserves_unsafe_entries(
    tmp_path, monkeypatch, can_handoff, free_disk, expected_packers,
):
    target = tmp_path / "main.unity3d"
    target.write_bytes(b"UnityFS\0original")
    packers = []

    def save(packer):
        packers.append(packer)
        return b"UnityFS\0repaired"

    bundle = SimpleNamespace(files={}, save=save)

    def texture(name, mip_count=0, image_bytes=16, extra_change=False, local=True):
        original = bytes([mip_count]) + b"\x09" * image_bytes
        fields = {
            "m_Name": name, "m_MipCount": mip_count, "m_TextureFormat": 12, "m_TextureDimension": 2,
            "m_ImageCount": 1, "m_Width": 4, "m_Height": 4, "m_CompleteImageSize": 16,
            "image data": original[1:],
        }
        entry = SimpleNamespace(type=SimpleNamespace(name="Texture2D"), raw=original, original=original)
        entry.assets_file = SimpleNamespace(parent=bundle if local else object())
        entry.read_typetree = lambda: fields.copy()
        entry.get_raw_data = lambda: entry.raw

        def set_raw(data):
            entry.raw = data
            return data

        entry.set_raw_data = set_raw
        entry.save_typetree = lambda value: set_raw(
            bytes([value["m_MipCount"]]) + (b"\x07" + entry.raw[2:] if extra_change else entry.raw[1:])
        )
        return entry

    normal = texture("prefab_only_normal")
    third = texture("third_color")
    untouched = [texture("valid", mip_count=1), texture("truncated", image_bytes=15),
                 texture("serializer_changed_payload", extra_change=True), texture("external", local=False)]
    environment = SimpleNamespace(file=bundle, objects=[normal, third, *untouched])
    monkeypatch.setattr(preview, "UnityPy", object())
    handoff = (b"uncompressed",) if can_handoff else None
    monkeypatch.setattr(preview, "_load_texture_preflight", lambda _: (environment, handoff))
    monkeypatch.setattr(preview.shutil, "disk_usage", lambda *_: SimpleNamespace(free=free_disk))

    assert preview._repair_preview_texture_mips(target) == (2, expected_packers[-1] == "none")
    assert packers == expected_packers
    assert target.read_bytes() == b"UnityFS\0repaired"
    for entry in (normal, third):
        assert entry.raw == b"\x01" + entry.original[1:]
    assert all(entry.raw == entry.original for entry in untouched)


@pytest.mark.parametrize(("stream_size", "length", "expected"), [(32, 48, 32), (31, 48, 0), (32, 47, 0), (40, 56, 0)])
def test_single_mip_size_checks_bc1_block_layout_and_stream_bounds(stream_size, length, expected):
    texture = {
        "m_TextureFormat": 10, "m_TextureDimension": 2, "m_ImageCount": 1,
        "m_Width": 7, "m_Height": 5, "m_CompleteImageSize": 32,
        "m_StreamData": {"path": "archive:/CAB-example/CAB-example.resS", "offset": 16, "size": stream_size},
    }
    assert preview._single_mip_size(texture, {"CAB-example.resS": SimpleNamespace(Length=length)}) == expected


@pytest.mark.parametrize("streamed", [False, True])
def test_bc7_preflight_preserves_dimensions_and_each_mip(tmp_path, monkeypatch, streamed):
    pytest.importorskip("UnityPy")
    from UnityPy.enums import BuildTarget
    from UnityPy.streams import EndianBinaryReader

    target = tmp_path / "main.unity3d"
    target.write_bytes(b"UnityFS\0original")
    # BC7 mode 6 with zero-valued endpoints, stored in 4x4 blocks.
    block = b"\x40" + bytes(15)
    packed = block * 6  # 7x5, 3x2, 1x1
    stream = {"path": "archive:/CAB-example/CAB-example.resS", "offset": 3, "size": len(packed)}
    resource = EndianBinaryReader(b"pad" + packed)
    resource.Position = 1
    saved = []
    texture = {
        "m_Name": "Cloth", "m_TextureFormat": 25, "m_TextureDimension": 2, "m_ImageCount": 1,
        "m_Width": 7, "m_Height": 5, "m_MipCount": 3, "m_CompleteImageSize": len(packed),
        "m_ColorSpace": 1, "image data": b"" if streamed else packed,
        "m_StreamData": stream if streamed else {},
    }
    bundle = SimpleNamespace(files={"CAB-example.resS": resource}, save=lambda packer: b"UnityFS\0repaired")
    obj = SimpleNamespace(type=SimpleNamespace(name="Texture2D"), assets_file=SimpleNamespace(parent=bundle),
                          platform=BuildTarget.StandaloneWindows64, version=(2018, 4, 11),
                          read_typetree=lambda: texture, save_typetree=saved.append)
    monkeypatch.setattr(preview, "_load_texture_preflight", lambda _: (SimpleNamespace(file=bundle, objects=[obj]), None))

    assert preview._repair_preview_texture_mips(target) == (1, False)
    assert target.read_bytes() == b"UnityFS\0repaired"
    converted, = saved
    assert (converted["m_Width"], converted["m_Height"], converted["m_MipCount"], converted["m_ColorSpace"]) == (7, 5, 3, 1)
    assert converted["m_TextureFormat"] == 4
    assert len(converted["image data"]) == converted["m_CompleteImageSize"] == (35 + 6 + 1) * 4
    assert not converted["m_StreamData"].get("size")
    assert resource.Position == 1


@pytest.mark.parametrize("external", [False, True])
def test_unrepairable_bc7_is_reported_before_unity_load(sample, monkeypatch, external):
    db, _, write, root = sample
    ref = "chara/tex.unity3d" if external else "chara/main.unity3d"
    write({"abdata/" + ref: b"UnityFS\0invalid"})
    if external:
        with sqlite3.connect(db) as conn:
            conn.execute("UPDATE mod_items SET tex_ab=?", (ref,))
    bundle = SimpleNamespace(files={})
    texture = {
        "m_Name": "DamagedCloth", "m_TextureFormat": 25, "m_TextureDimension": 2,
        "m_Width": 512, "m_Height": 502, "m_MipCount": 10, "m_ImageCount": 1,
        "m_CompleteImageSize": 344432, "image data": b"truncated",
    }
    obj = SimpleNamespace(type=SimpleNamespace(name="Texture2D"), assets_file=SimpleNamespace(parent=bundle),
                          platform=19, read_typetree=lambda: texture)
    monkeypatch.setattr(preview, "_load_texture_preflight", lambda _: (SimpleNamespace(file=bundle, objects=[obj]), None))
    result = preview.prepare_unity_item_preview(42, db)

    message = "无法转换 512×502 BC7 贴图「DamagedCloth」"
    if external:
        assert result["ok"] and message in result["warnings"][0]
        request = Path(result["requestPath"])
        assert json.loads(request.read_text(encoding="utf-8"))["dependencies"] == []
        assert not list(request.parent.glob("*-tex.unity3d"))
    else:
        assert result == {"ok": False, "error": message}
        assert not list((root / "runtime/model_previews/unity").iterdir())
    assert not (root / "runtime/unity_texture_preflight").exists()


def test_texture_preflight_limits_unityfs_decoded_payload(monkeypatch):
    pytest.importorskip("UnityPy")
    bundle = _preview_test_lzma_bundle([b"x" * 4096, b"y" * 4096], 0x40)
    monkeypatch.setattr(preview, "MAX_TEXTURE_PREFLIGHT_DECODED_BYTES", 7000)
    with pytest.raises(preview.PreviewTextureCompatibilityError, match="UnityFS 展开数据超过"):
        preview._load_texture_preflight(bundle)


def test_large_bundle_is_copied_across_chunks_and_size_limit_cleans_session(sample, monkeypatch):
    db, _, write, root = sample
    bundle_bytes = b"0123456789" * 20
    write({"abdata/chara/main.unity3d": bundle_bytes})
    monkeypatch.setattr(preview, "COPY_CHUNK_BYTES", 23)
    result = preview.prepare_unity_item_preview(42, db)
    assert result["ok"], result
    request_path = Path(result["requestPath"])
    request = json.loads(request_path.read_text(encoding="utf8"))
    assert Path(request["bundlePath"]).read_bytes() == bundle_bytes
    monkeypatch.setattr(preview, "MAX_RESOURCE_BYTES", len(bundle_bytes) - 1)
    assert "超过" in preview.prepare_unity_item_preview(42, db)["error"]
    assert list((root / "runtime/model_previews/unity").iterdir()) == [request_path.parent]
