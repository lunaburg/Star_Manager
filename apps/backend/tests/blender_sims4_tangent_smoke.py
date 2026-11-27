"""Run with Blender --background --factory-startup --python this_file.py."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import tempfile
from unittest.mock import patch

import bpy

APP = Path(__file__).resolve().parents[2]
SCRIPT = APP / "resources/sims4/attach_ts4_skin_blender.py"
spec = importlib.util.spec_from_file_location("sims4_tangent_export", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def make_mesh(bad_normals=False):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    mesh = bpy.data.meshes.new("two-uv-triangles")
    mesh.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0)],
                     [], [(0, 1, 2), (1, 3, 2)])
    mesh.update()
    for p in mesh.polygons:
        p.use_smooth = True
    # Mirrored second island plus a completely collapsed second channel.
    coordinates = [(0, 0), (1, 0), (0, 1), (1, 0), (0, 0), (1, 1)]
    for name, values in [("UV1", coordinates), ("UV2", [(0.5, 0.5)] * 6)]:
        layer = mesh.uv_layers.new(name=name)
        for datum, value in zip(layer.data, values):
            datum.uv = value
    mesh.normals_split_custom_set([(1, 0, 0) if bad_normals else (0, 0, 1)] * 6)
    obj = bpy.data.objects.new("clothing", mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def geometry(obj):
    return {
        "vertices": [tuple(obj.matrix_world @ v.co) for v in obj.data.vertices],
        "faces": [tuple(p.vertices) for p in obj.data.polygons],
        "uv": {uv.name: [tuple(d.uv) for d in uv.data] for uv in obj.data.uv_layers},
    }


reports = []
(APP / "tmp").mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(prefix="sims4-tangents-", dir=APP / "tmp") as folder:
    root = Path(folder)
    obj = make_mesh()
    before = geometry(obj)
    output = root / "valid.fbx"
    result = module.export_static_fbx(output)
    assert result["tangent_space_verified"]
    assert result["tangent_space_normals_rebuilt"] is False
    assert result["tangent_uv_layers"][1]["degenerate_uv_faces"] == 2
    assert len(result["tangent_uv_layers"]) == 2
    reports.append(result)
    module.clear_scene()
    bpy.ops.import_scene.fbx(filepath=str(output), use_anim=False)
    restored = next(o for o in bpy.context.scene.objects if o.type == "MESH")
    after = geometry(restored)
    assert before["faces"] == after["faces"]
    assert before["uv"] == after["uv"]
    assert max(abs(a-b) for x,y in zip(before["vertices"], after["vertices"]) for a,b in zip(x,y)) < 1e-6
    assert not restored.vertex_groups
    assert not any(o.type == "ARMATURE" for o in bpy.context.scene.objects)

    # A mesh without skin metadata must still run the Blender tangent stage.
    result = module.process_job(root / "unused-template.fbx", {"fbx_path": str(output)})
    assert result["tangent_space_verified"] and not result["t_pose_baked"]
    reports.append(result)

    # An imported normal parallel to the UV tangent can yield a zero vector.
    obj = make_mesh(bad_normals=True)
    result = module.export_static_fbx(root / "bad-normals.fbx")
    assert result["tangent_space_verified"]
    assert result["tangent_space_normals_rebuilt"] is True
    reports.append(result)

    # Check actual binary-layer rejection, then the atomic failure boundary.
    missing = root / "missing-layers.fbx"
    bpy.ops.export_scene.fbx(filepath=str(missing), object_types={"MESH"}, use_tspace=False, bake_anim=False)
    try:
        module.verify_exported_tangent_space(missing, result["tangent_uv_layers"])
    except RuntimeError:
        pass
    else:
        raise AssertionError("FBX without tangent layers was accepted")
    original = output.read_bytes()
    with patch.object(module, "verify_exported_tangent_space", side_effect=RuntimeError("injected invalid vectors")):
        try:
            module.export_static_fbx(output)
        except RuntimeError:
            pass
        else:
            raise AssertionError("Failed validation did not stop replacement")
    assert output.read_bytes() == original
    assert not output.with_name(output.stem + ".tpose.tmp.fbx").exists()

    # Exercise the real template/skin/T-Pose path, not just a direct FBX export.
    obj = make_mesh()
    skinned_source = root / "skin-source.fbx"
    module.export_static_fbx(skinned_source)
    module.clear_scene()
    template = APP / "resources/sims4/ts4_reference_rig.fbx"
    rig = module.load_template(template)
    bone_name = rig.data.bones[0].name
    skin = root / "skin.json"
    skin.write_text(json.dumps({"vertex_count": 4, "bone_hashes": [module.fnv32_lower(bone_name)],
                                "bone_indices": [0] * 16, "bone_weights": [255, 0, 0, 0] * 4}), encoding="utf-8")
    result = module.process_job(template, {"fbx_path": str(skinned_source), "skin_path": str(skin)})
    assert result["t_pose_baked"] and result["skin_data_removed"] and result["tangent_space_verified"]
    assert result["bone_count"] == 0 and result["weighted_vertex_count"] == 0
    reports.append(result)

print(json.dumps({"ok": True, "cases": reports}, ensure_ascii=False, indent=2))
