"""Build the Unity preview mannequin (YUK1 + YPS1 + YSK1) from an HS22Blender export bundle.

Input: a folder produced by the HS2 exporter (manifest.json + meshes/*.h2bm + textures/*.png).
Output: furuta-yuka.bytes / furuta-yuka.pose / furuta-yuka.skin for the Unity 6 preview player.

Coordinate space: the export is Unity left-handed Y-up in HS2 decimetres, which is exactly the
frame the preview player already uses (no mirror, no scale change).

Usage:
  python build_mannequin_from_hs2bundle.py <bundle_dir> <out_dir>
"""

import argparse
import io
import json
import math
import os
import struct
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

MAX_TEXTURE = 2048       # template albedo cap (matches the GLB pipeline)
MAX_SKIN = 1024          # runtime skin map cap
TOP_ROOT = "BodyTop"     # dummy root so the player sees GetChild(0) as the rig

SKIN_PROPS = ("_BumpMap", "_BumpMap2", "_OcclusionMap", "_DetailMainTex")
SKIN_SRGB = (False, False, False, True)
ARM_POSE = (("cf_J_ArmUp00_L", 68.0), ("cf_J_ArmUp00_R", -68.0))   # degrees about the model forward axis


# ------------------------------------------------------------------ h2bm input
FLAG_NORMALS, FLAG_UV0, FLAG_UV1, FLAG_COLORS = 1, 2, 4, 8
FLAG_LIVE, FLAG_WEIGHTS, FLAG_BLENDSHAPES = 16, 32, 64


def read_h2bm(path):
    with path.open("rb") as f:
        magic = f.read(4)
        if magic != b"H2BM":
            raise ValueError(f"{path.name}: bad magic {magic!r}")
        version = struct.unpack("<i", f.read(4))[0]
        flags = struct.unpack("<I", f.read(4))[0]
        count = struct.unpack("<i", f.read(4))[0]
        sections = struct.unpack("<i", f.read(4))[0]
        shapes = struct.unpack("<i", f.read(4))[0]
        data = np.frombuffer(f.read(), dtype=np.uint8)
        offset = 0

        def take(dtype, size):
            nonlocal offset
            block = np.frombuffer(data[offset:offset + size], dtype=dtype)
            offset += size
            return block

        positions = take("<f4", count * 12).reshape(count, 3)
        normals = take("<f4", count * 12).reshape(count, 3) if flags & FLAG_NORMALS else None
        uv0 = take("<f4", count * 8).reshape(count, 2) if flags & FLAG_UV0 else None
        uv1 = take("<f4", count * 8).reshape(count, 2) if flags & FLAG_UV1 else None
        if flags & FLAG_COLORS:
            take("u1", count * 4)
        live = take("<f4", count * 12).reshape(count, 3) if flags & FLAG_LIVE else None
        if flags & FLAG_WEIGHTS:
            bone_ids = take("<i4", count * 16).reshape(count, 4)
            weights = take("<f4", count * 16).reshape(count, 4)
        else:
            bone_ids = weights = None
        submeshes = []
        for _ in range(sections):
            index_count = struct.unpack("<i", data[offset:offset + 4].tobytes())[0]
            offset += 4
            indices = take("<i4", index_count * 4).reshape(-1, 3)
            submeshes.append(indices)
        # blend shapes are not used by the preview player
        return dict(version=version, flags=flags, positions=positions, normals=normals,
                    uv0=uv0, uv1=uv1, live=live, bone_ids=bone_ids, weights=weights,
                    submeshes=submeshes, blendshapes=shapes)


# ------------------------------------------------------------------- matrices
def matrix_from_manifest(values):
    """manifest matrices are row-major 4x4 with the translation in the last column."""
    return np.array(values, dtype=np.float64).reshape(4, 4)


def inverse_bind(world):
    return np.linalg.inv(world)


def local_trs(parent_world, world):
    local = np.linalg.inv(parent_world) @ world
    translation = local[:3, 3]
    scale = np.linalg.norm(local[:3, :3], axis=0)
    rotation = local[:3, :3] / np.where(scale == 0, 1, scale)
    trace = rotation[0, 0] + rotation[1, 1] + rotation[2, 2]
    if trace > 0:
        s = np.sqrt(trace + 1.0) * 2.0
        w, x, y, z = 0.25 * s, (rotation[2, 1] - rotation[1, 2]) / s, (rotation[0, 2] - rotation[2, 0]) / s, (rotation[1, 0] - rotation[0, 1]) / s
    elif rotation[0, 0] > rotation[1, 1] and rotation[0, 0] > rotation[2, 2]:
        s = np.sqrt(1.0 + rotation[0, 0] - rotation[1, 1] - rotation[2, 2]) * 2.0
        w, x, y, z = (rotation[2, 1] - rotation[1, 2]) / s, 0.25 * s, (rotation[0, 1] + rotation[1, 0]) / s, (rotation[0, 2] + rotation[2, 0]) / s
    elif rotation[1, 1] > rotation[2, 2]:
        s = np.sqrt(1.0 + rotation[1, 1] - rotation[0, 0] - rotation[2, 2]) * 2.0
        w, x, y, z = (rotation[0, 2] - rotation[2, 0]) / s, (rotation[0, 1] + rotation[1, 0]) / s, 0.25 * s, (rotation[1, 2] + rotation[2, 1]) / s
    else:
        s = np.sqrt(1.0 + rotation[2, 2] - rotation[0, 0] - rotation[1, 1]) * 2.0
        w, x, y, z = (rotation[1, 0] - rotation[0, 1]) / s, (rotation[0, 2] + rotation[2, 0]) / s, (rotation[1, 2] + rotation[2, 1]) / s, 0.25 * s
    return translation, np.array([x, y, z, w]), scale


# --------------------------------------------------------------------- output
def write_name(handle, value):
    raw = value.encode("utf8")
    handle.write(struct.pack("<i", len(raw)))
    handle.write(raw)


def image_png(image):
    if image.mode not in ("RGB", "RGBA"):
        image = image.convert("RGBA")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def png_bytes(path, limit):
    image = Image.open(path)
    if max(image.size) > limit:
        image = image.copy()
        image.thumbnail((limit, limit), Image.Resampling.LANCZOS)
    if image.mode == "P":
        image = image.convert("RGBA")
    elif image.mode not in ("RGB", "RGBA"):
        image = image.convert("RGBA")
    return image_png(image)


def material_visual(mat):
    """Derive (twoSided, cutoff) the way the stock template did."""
    name = (mat["name"] + " " + mat["shader"]).lower()
    keywords = [k.lower() for k in mat.get("keywords") or []]
    floats = mat.get("floats") or {}
    if "eyelash" in name:
        return True, float(floats.get("_Cutoff", 0.1))
    if "namida" in name:
        return True, float(floats.get("_Cutoff", 0.02))
    if "eyeshadow" in name or "eyekage" in name:
        return True, 0.15
    if "hair" in name:
        return True, float(floats.get("_Cutoff", 0.5))
    if "_alphablend_on" in keywords:
        return True, 0.2
    return False, -1.0


def load_image(path):
    image = Image.open(path)
    return image.convert("RGBA") if image.mode != "RGBA" else image


def bake_brows(base, mesh_data, brow_path, brow_color, strength):
    """The HS2 face shader composites _Texture3 eyebrows through the mesh's second UV set."""
    if not brow_path.exists():
        return base
    brows = np.asarray(load_image(brow_path), dtype=np.float32) / 255.0
    height, width = brows.shape[:2]
    canvas = np.asarray(base, dtype=np.float32) / 255.0
    out_h, out_w = canvas.shape[:2]
    uv0 = mesh_data["uv0"].astype(np.float64)
    uv1 = mesh_data["uv1"].astype(np.float64)
    indices = mesh_data["submeshes"][0]
    factor = np.zeros((out_h, out_w), dtype=np.float32)
    for tri in indices:
        a, b, c = uv0[tri[0]], uv0[tri[1]], uv0[tri[2]]
        xs = np.array([a[0], b[0], c[0]]) * out_w
        ys = (1.0 - np.array([a[1], b[1], c[1]])) * out_h
        x0, x1 = int(np.floor(xs.min())), int(np.ceil(xs.max())) + 1
        y0, y1 = int(np.floor(ys.min())), int(np.ceil(ys.max())) + 1
        x0, x1 = max(x0, 0), min(x1, out_w)
        y0, y1 = max(y0, 0), min(y1, out_h)
        if x1 <= x0 or y1 <= y0:
            continue
        det = (xs[1] - xs[0]) * (ys[2] - ys[0]) - (xs[2] - xs[0]) * (ys[1] - ys[0])
        if abs(det) < 1e-9:
            continue
        px, py = np.meshgrid(np.arange(x0, x1) + 0.5, np.arange(y0, y1) + 0.5)
        w1 = ((px - xs[0]) * (ys[2] - ys[0]) - (py - ys[0]) * (xs[2] - xs[0])) / det
        w2 = ((xs[1] - xs[0]) * (py - ys[0]) - (ys[1] - ys[0]) * (px - xs[0])) / det
        w0 = 1.0 - w1 - w2
        inside = (w0 >= -0.001) & (w1 >= -0.001) & (w2 >= -0.001)
        if not inside.any():
            continue
        u = w0 * uv1[tri[0], 0] + w1 * uv1[tri[1], 0] + w2 * uv1[tri[2], 0]
        v = w0 * uv1[tri[0], 1] + w1 * uv1[tri[1], 1] + w2 * uv1[tri[2], 1]
        sx = np.clip((u[inside] * width).astype(np.int32), 0, width - 1)
        sy = np.clip(((1.0 - v[inside]) * height).astype(np.int32), 0, height - 1)
        sample = brows[sy, sx, :3].mean(axis=1)
        target = factor[y0:y1, x0:x1][inside]
        np.maximum(target, sample, out=target)
        factor[y0:y1, x0:x1][inside] = target
    mask = np.clip(factor * strength, 0.0, 1.0)[..., None]
    canvas[..., :3] = canvas[..., :3] * (1.0 - mask) + np.array(brow_color[:3], dtype=np.float32) * mask
    return Image.fromarray((canvas * 255.0).clip(0, 255).astype(np.uint8), "RGBA")


def opaque(image):
    """The exporter saves skin render textures with an empty alpha channel; restore opacity."""
    image = image.convert("RGBA")
    pixels = np.array(image)
    pixels[..., 3] = 255
    return Image.fromarray(pixels, "RGBA")


def heal_artifact(image, box=56):
    """The exported face render texture carries a tiny misplaced eyebrow stamp between the brows."""
    pixels = np.array(image.convert("RGBA"), dtype=np.float32)
    height, width = pixels.shape[:2]
    rows = slice(int(height * 0.34), int(height * 0.46))
    cols = slice(int(width * 0.40), int(width * 0.60))
    region = pixels[rows, cols, :3]
    redness = region[..., 0] - region[..., 1:].mean(axis=2)
    index = int(np.argmax(redness))
    y, x = divmod(index, region.shape[1])
    cy, cx = y + rows.start, x + cols.start
    if redness.reshape(-1)[index] < 25:
        return image
    y0, y1 = max(cy - box, 0), min(cy + box, height)
    x0, x1 = max(cx - box, 0), min(cx + box, width)
    ring = np.concatenate([
        pixels[y0 - 6:y0, x0:x1, :3].reshape(-1, 3) if y0 >= 6 else np.empty((0, 3)),
        pixels[y1:y1 + 6, x0:x1, :3].reshape(-1, 3) if y1 + 6 <= height else np.empty((0, 3)),
        pixels[y0:y1, x0 - 6:x0, :3].reshape(-1, 3) if x0 >= 6 else np.empty((0, 3)),
        pixels[y0:y1, x1:x1 + 6, :3].reshape(-1, 3) if x1 + 6 <= width else np.empty((0, 3)),
    ])
    fill = np.median(ring, axis=0)
    patch = pixels[y0:y1, x0:x1]
    feather = np.ones((y1 - y0, x1 - x0), dtype=np.float32)
    ramp = min(10, (y1 - y0) // 2, (x1 - x0) // 2)
    for step in range(ramp):
        weight = 0.5 + 0.5 * step / ramp
        feather[step, :] = weight
        feather[-1 - step, :] = weight
        feather[:, step] = np.minimum(feather[:, step], weight)
        feather[:, -1 - step] = np.minimum(feather[:, -1 - step], weight)
    for channel in range(3):
        patch[..., channel] = patch[..., channel] * (1.0 - feather) + fill[channel] * feather
    pixels[y0:y1, x0:x1] = patch
    return Image.fromarray(pixels.clip(0, 255).astype(np.uint8), "RGBA")


def warm_skin(image, gain=(1.16, 1.08, 1.0)):
    pixels = np.array(image.convert("RGBA"), dtype=np.float32)
    for channel, factor in enumerate(gain):
        pixels[..., channel] = np.clip(pixels[..., channel] * factor, 0, 255)
    return Image.fromarray(pixels.astype(np.uint8), "RGBA")


def lash_alpha(image):
    """HS2 eyelash masks carry their coverage in the red channel; the alpha stays opaque."""
    pixels = np.array(image.convert("RGBA"), dtype=np.uint8)
    coverage = pixels[..., 0].astype(np.float32) / 255.0
    alpha = (coverage ** 0.85 * 255).clip(0, 255).astype(np.uint8)
    pixels[..., :3] = 255
    pixels[..., 3] = alpha
    return Image.fromarray(pixels, "RGBA")


def eye_geometry(mesh):
    """UV centre of the eyeball's forward pole."""
    positions = mesh["positions"].astype(np.float64)
    uvs = mesh["uv0"].astype(np.float64)
    centre = positions.mean(axis=0)
    pole = int(np.argmax((positions - centre) @ np.array([0.0, 0.0, 1.0])))
    return uvs[pole]


def iris_radii(image):
    """Radius and centre of the iris disc inside the HS2 iris texture, in UV units."""
    pixels = np.asarray(image.convert("RGBA"), dtype=np.float32)
    if pixels[..., 3].min() < 240:
        mask = pixels[..., 3] > 20
    else:
        mask = pixels[..., :3].max(axis=2) > 25
    rows, cols = np.nonzero(mask)
    height, width = pixels.shape[:2]
    return (float((cols.max() - cols.min() + 1) / 2.0 / width),
            float((rows.max() - rows.min() + 1) / 2.0 / height))


def compose_eye(base, iris_path, highlight_path, centre, radius):
    """The visible eyeball is the UV-sphere pole cap, so the iris is painted as a polar disc around v=1."""
    base_image = np.asarray(load_image(base).convert("RGBA"), dtype=np.float32) / 255.0
    height, width = base_image.shape[:2]
    iris = np.asarray(load_image(iris_path).convert("RGB"), dtype=np.float32) / 255.0
    iris_size = iris.shape[0]
    ys, xs = np.mgrid[0:height, 0:width]
    v = 1.0 - ys / float(height)
    top, bottom = 0.88, 0.40
    depth = np.clip((top - v) / (top - bottom), 0.0, 1.0)
    sx = (xs / float(width)) * (iris_size - 1)
    sy = depth * (iris_size - 1)
    sampled = iris[sy.astype(np.int32), sx.astype(np.int32)]
    inside = (v <= top) & (v >= bottom)
    feather = np.clip(np.minimum(depth, 1.0 - depth) / 0.14, 0.0, 1.0)
    weight = np.where(inside, feather, 0.0)[..., None]
    base_image[..., :3] = base_image[..., :3] * (1.0 - weight) + sampled * weight
    return Image.fromarray((base_image * 255.0).clip(0, 255).astype(np.uint8), "RGBA")


def skin_to_bind_pose(data, old_worlds, new_worlds):
    """Move the exported vertices onto the new bind pose (arms lowered) with their skin weights."""
    ids = data["bone_ids"]
    weights = data["weights"]
    matrices_by_slot = []
    for slot in range(ids.shape[1]):
        matrices_by_slot.append(np.stack([new_worlds[int(gid)] @ inverse_bind(old_worlds[int(gid)])
                                          for gid in ids[:, slot]]))
    positions = data["positions"].astype(np.float64)
    normals = data["normals"].astype(np.float64)
    blended_pos = np.zeros_like(positions)
    blended_nrm = np.zeros_like(normals)
    for slot, matrices in enumerate(matrices_by_slot):
        weight = weights[:, slot][:, None]
        blended_pos += weight * (np.einsum("nij,nj->ni", matrices[:, :3, :3], positions) + matrices[:, :3, 3])
        blended_nrm += weight * np.einsum("nij,nj->ni", matrices[:, :3, :3], normals)
    lengths = np.linalg.norm(blended_nrm, axis=1, keepdims=True)
    lengths[lengths < 1e-8] = 1.0
    data["positions"] = blended_pos.astype(np.float32)
    data["normals"] = (blended_nrm / lengths).astype(np.float32)


def build(bundle, out_dir):
    manifest = json.load(open(bundle / "manifest.json", encoding="utf-8"))
    bones = manifest["bones"]
    bone_index = {b["id"]: position for position, b in enumerate(bones)}
    worlds = {b["id"]: matrix_from_manifest(b["bind_matrix"]) for b in bones}
    live_worlds = {b["id"]: matrix_from_manifest(b["live_matrix"]) for b in bones}

    children = {b["id"]: [] for b in bones}
    roots = []
    for b in bones:
        parent = b["parent"]
        if parent in children:
            children[parent].append(b["id"])
        else:
            roots.append(b["id"])
    if len(roots) != 1:
        raise ValueError(f"Expected one skeleton root, found {[bones[bone_index[r]]['name'] for r in roots]}")

    # runtime transform order (depth-first, BodyTop first) drives YPS1 bone indices
    order = []

    def walk(bid):
        order.append(bid)
        for child in children[bid]:
            walk(child)

    walk(roots[0])
    runtime_index = {bid: slot + 1 for slot, bid in enumerate(order)}   # +1 for BodyTop

    # ---- A-pose baking: the export is bound in a T-pose, the preview mannequin stands arms down ----
    old_worlds = {bid: matrix.copy() for bid, matrix in worlds.items()}
    for bone_name, degrees in ARM_POSE:
        ids = [b["id"] for b in bones if b["name"] == bone_name]
        if not ids:
            continue
        root_id = ids[0]
        pivot = worlds[root_id][:3, 3]
        radians = math.radians(degrees)
        spin = np.array([[math.cos(radians), -math.sin(radians), 0.0],
                         [math.sin(radians), math.cos(radians), 0.0],
                         [0.0, 0.0, 1.0]])
        delta = np.eye(4)
        delta[:3, :3] = spin
        delta[:3, 3] = pivot - spin @ pivot
        stack = [root_id]
        while stack:
            current = stack.pop()
            worlds[current] = delta @ worlds[current]
            stack.extend(children[current])

    # ---- bones (BodyTop + full hierarchy, bind pose) ----
    bone_rows = [(TOP_ROOT, -1, np.zeros(3), np.array([0.0, 0.0, 0.0, 1.0]), np.ones(3))]
    for bid in order:
        b = bones[bone_index[bid]]
        parent = runtime_index.get(b["parent"], 0)
        parent_world = worlds[b["parent"]] if b["parent"] in worlds else np.eye(4)
        translation, rotation, scale = local_trs(parent_world, worlds[bid])
        bone_rows.append((b["name"], parent, translation, rotation, scale))

    # ---- meshes ----
    parts = []
    skip = {"o_eyeshadow", "o_namida"}   # baked into the face albedo / transparent overlays the player cannot blend
    for mesh in manifest["meshes"]:
        if mesh["name"] in skip or "hair" in mesh["name"].lower():
            # hair comes from the previewed hair mod (or the bundled default hair), like the original template
            continue
        data = read_h2bm(bundle / mesh["file"])
        if data["uv1"] is None:
            data["uv1"] = data["uv0"]
        if data["bone_ids"] is not None:
            skin_to_bind_pose(data, old_worlds, worlds)
        parts.append((mesh, data))

    head_centre = None
    for mesh, data in parts:
        if mesh["name"] == "o_head":
            low = data["positions"].min(axis=0)
            high = data["positions"].max(axis=0)
            head_centre = (low + high) / 2.0
    if head_centre is None:
        raise ValueError("The export has no o_head mesh, so the iris cannot be placed.")

    # ---- textures / materials ----
    texture_slots = {}
    texture_images = []
    material_rows = []
    material_slot = {}

    def texture_slot(key, pixels):
        if key not in texture_slots:
            texture_slots[key] = len(texture_images)
            texture_images.append(pixels)
        return texture_slots[key]

    def mesh_for_material(position):
        for mesh, data in parts:
            if mesh["materials"] and mesh["materials"][0] == position:
                return data
        return None

    for position, mat in enumerate(manifest["materials"]):
        two_sided, cutoff = material_visual(mat)
        tex = mat["textures"].get("_MainTex")
        pixels = None
        key = tex["file"] if tex else None
        if tex:
            if mat["name"] == "cf_m_skin_head_02":
                # bake the UV2 eyebrows into the face albedo (the player cannot sample UV1)
                head = mesh_for_material(position)
                brow = (mat["textures"].get("_Texture3") or {}).get("file")
                baked = load_image(bundle / tex["file"])
                if head is not None and brow:
                    baked = bake_brows(baked, head, bundle / brow,
                                       mat["colors"].get("_Color3", [0.08, 0.05, 0.04, 1.0]),
                                       0.9)
                baked = heal_artifact(warm_skin(opaque(baked)))
                if max(baked.size) > MAX_TEXTURE:
                    baked = baked.resize((MAX_TEXTURE, MAX_TEXTURE), Image.Resampling.LANCZOS)
                pixels = image_png(baked)
                key = tex["file"] + "#baked"
            elif "eye translucency" in mat["shader"].lower():
                iris = (mat["textures"].get("_Texture2") or {}).get("file")
                highlight = (mat["textures"].get("_Texture4") or {}).get("file")
                eye = mesh_for_material(position)
                if iris and eye is not None:
                    centre = np.array([0.66, 0.70])
                    radius = (0.11, 0.20)
                    if os.environ.get("EYE_CALIB"):
                        pixels = image_png(eye_calibration(load_image(bundle / tex["file"])))
                    else:
                        pixels = image_png(compose_eye(bundle / tex["file"], bundle / iris, bundle / highlight,
                                                       centre, radius))
                    key = tex["file"] + "#iris"
            elif "eyelash" in mat["name"].lower():
                pixels = image_png(lash_alpha(load_image(bundle / tex["file"])))
                key = tex["file"] + "#lash"
        if pixels is None:
            if tex and mat["name"].startswith("cf_m_skin"):
                pixels = image_png(warm_skin(opaque(load_image(bundle / tex["file"]))))
            else:
                pixels = png_bytes(bundle / tex["file"], MAX_TEXTURE) if tex else None
        slot = texture_slot(key, pixels) if tex else -1
        scale = tex["scale"] if tex else [1.0, 1.0]
        offset = tex["offset"] if tex else [0.0, 0.0]
        colors = mat.get("colors", {})
        if mat["name"].startswith("cf_m_skin"):
            color = colors.get("_Color2", colors.get("_Color", [1.0, 1.0, 1.0, 1.0]))
        elif "eye translucency" in mat["shader"].lower():
            color = [1.0, 1.0, 1.0, 1.0]
        else:
            color = colors.get("_Color", [1.0, 1.0, 1.0, 1.0])
        material_rows.append(dict(name=mat["name"], texture=slot, two_sided=two_sided,
                                  cutoff=cutoff, color=[float(v) for v in color],
                                  uv=(scale[0], scale[1], offset[0], offset[1])))
        material_slot[position] = position

    out_dir.mkdir(parents=True, exist_ok=True)
    template = out_dir / "furuta-yuka.bytes"
    with template.open("wb") as f:
        f.write(struct.pack("<4s4i", b"YUK1", len(bone_rows), len(texture_images),
                            len(material_rows), len(parts)))
        for name, parent, translation, rotation, scale in bone_rows:
            write_name(f, name)
            f.write(struct.pack("<i10f", parent, *translation, *rotation, *scale))
        for pixels in texture_images:
            f.write(struct.pack("<BBi", 0, 0, len(pixels)))
            f.write(pixels)
        for row in material_rows:
            write_name(f, row["name"])
            f.write(struct.pack("<i?f4f4f", row["texture"], row["two_sided"], row["cutoff"],
                                *row["color"], *row["uv"]))
        for mesh, data in parts:
            write_name(f, mesh["name"])
            count = len(data["positions"])
            sections = []
            for indices in data["submeshes"]:
                material = mesh["materials"][0] if mesh["materials"] else 0
                sections.append((material_slot[material], indices.reshape(-1)))
            f.write(struct.pack("<ii", count, len(sections)))
            f.write(data["positions"].astype("<f4").tobytes())
            f.write(data["normals"].astype("<f4").tobytes())
            f.write(data["uv0"].astype("<f4").tobytes())
            f.write(data["uv1"].astype("<f4").tobytes())
            for material, indices in sections:
                f.write(struct.pack("<ii", material, indices.size))
                f.write(indices.astype("<i4").tobytes())

    # ---- YPS1 (bind pose + weights) ----
    pose = out_dir / "furuta-yuka.pose"
    skinned = [(mesh, data) for mesh, data in parts if data["bone_ids"] is not None]
    with pose.open("wb") as f:
        f.write(struct.pack("<4si", b"YPS1", len(skinned)))
        for mesh, data in skinned:
            write_name(f, mesh["name"])
            ids = data["bone_ids"]
            weights = data["weights"]
            used = np.unique(ids[weights > 0])
            used = [int(bone_index[int(gid)]) for gid in used]
            f.write(struct.pack("<ii", len(data["positions"]), len(used)))
            for slot, local in enumerate(used):
                f.write(struct.pack("<i", runtime_index[local]))
                inv = inverse_bind(worlds[local])
                f.write(inv.astype("<f4").tobytes())
            mapped = np.searchsorted(used, [bone_index[int(g)] for g in ids.ravel()]).reshape(ids.shape)
            packed = np.zeros(len(ids), dtype=np.dtype([("indices", "<i4", (4,)), ("values", "<f4", (4,))]))
            packed["indices"] = mapped
            packed["values"] = weights
            f.write(packed.tobytes())
            f.write(data["positions"].astype("<f4").tobytes())
            f.write(data["normals"].astype("<f4").tobytes())

    # ---- YSK1 skin maps (face then body) ----
    skin = out_dir / "furuta-yuka.skin"
    with skin.open("wb") as f:
        f.write(b"YSK1")
        for material_name in ("cf_m_skin_head_02", "cf_m_skin_body_00"):
            mat = next((m for m in manifest["materials"] if m["name"] == material_name), None)
            if mat is None:
                raise ValueError(f"Missing skin material {material_name}")
            for prop, srgb in zip(SKIN_PROPS, SKIN_SRGB):
                tex = mat["textures"].get(prop)
                pixels = png_bytes(bundle / tex["file"], MAX_SKIN) if tex else b""
                f.write(struct.pack("<?i", srgb, len(pixels)))
                f.write(pixels)

    return dict(bones=len(bone_rows), textures=len(texture_images), materials=len(material_rows),
                meshes=len(parts), posed=len(skinned),
                sizes={p.name: p.stat().st_size for p in (template, pose, skin)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    report = build(args.bundle, args.out)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
