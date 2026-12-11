"""Build the preview mannequin (YUK1 + YPS1) straight from a self-contained GLB.

The stock pipeline (build_clothing_mannequin.py + build_pose_skin.py) needs an
HS2Next snapshot for the skeleton and per-mesh weights. A GLB exported from
HS2Next already carries all of it: node hierarchy, skin joints, inverse bind
matrices, JOINTS_0/WEIGHTS_0 and embedded textures. This script reads that and
writes the same two files the player loads.

Usage:
  python build_mannequin_from_glb.py <model.glb> <out_dir>
"""

import argparse
import io
import json
import struct
from pathlib import Path

import numpy as np
from PIL import Image

SCALE = 10.0          # glTF metres -> the centimetre-ish preview frame
FLIP_Z = True         # glTF has the character facing +Z, the preview faces -Z
MAX_TEXTURE = 2048


# ------------------------------------------------------------------ glb input
def load_glb(path):
    with path.open("rb") as handle:
        magic, version, _, json_size, kind = struct.unpack("<4sIII4s", handle.read(20))
        if (magic, version, kind) != (b"glTF", 2, b"JSON"):
            raise ValueError("Expected a binary glTF 2.0 file.")
        model = json.loads(handle.read(json_size))
        size, kind = struct.unpack("<I4s", handle.read(8))
        if kind != b"BIN\0":
            raise ValueError("Expected embedded model data.")
        return model, handle.read(size)


class Glb:
    def __init__(self, model, data):
        self.model = model
        self.data = data

    def accessor(self, index):
        model, data = self.model, self.data
        item = model["accessors"][index]
        view = model["bufferViews"][item["bufferView"]]
        offset = view.get("byteOffset", 0) + item.get("byteOffset", 0)
        count = item["count"]
        width = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}[item["type"]]
        dtype = {5126: "<f4", 5125: "<u4", 5123: "<u2", 5121: "u1"}[item["componentType"]]
        size = count * width * np.dtype(dtype).itemsize
        return np.frombuffer(data[offset:offset + size], dtype=dtype).reshape(count, width)

    def view(self, index):
        item = self.model["bufferViews"][index]
        offset = item.get("byteOffset", 0)
        return self.data[offset:offset + item["byteLength"]]

    @property
    def nodes(self):
        return self.model["nodes"]

    def parents(self):
        parents = {}
        for index, node in enumerate(self.nodes):
            for child in node.get("children", []):
                parents[child] = index
        return parents

    def local(self, index):
        node = self.nodes[index]
        matrix = np.eye(4)
        if "matrix" in node:
            return np.array(node["matrix"], dtype=np.float64).reshape(4, 4).T
        tx, ty, tz = node.get("translation", [0.0, 0.0, 0.0])
        x, y, z, w = node.get("rotation", [0.0, 0.0, 0.0, 1.0])
        scale = node.get("scale", [1.0, 1.0, 1.0])
        rot = np.array([
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ])
        matrix[:3, :3] = rot @ np.diag(scale)
        matrix[:3, 3] = [tx, ty, tz]
        return matrix

    def world(self, index):
        parents = self.parents()
        matrix = self.local(index)
        parent = parents.get(index)
        while parent is not None:
            matrix = self.local(parent) @ matrix
            parent = parents.get(parent)
        return matrix


# --------------------------------------------------------------- frame change
MIRROR = np.diag([1.0, 1.0, -1.0, 1.0])


def convert_point(points):
    out = np.array(points, dtype=np.float64, copy=True)
    out *= SCALE
    if FLIP_Z:
        out[..., 2] *= -1.0
    return out


def convert_direction(vectors):
    out = np.array(vectors, dtype=np.float64, copy=True)
    if FLIP_Z:
        out[..., 2] *= -1.0
    return out


def convert_matrix(matrix):
    if not FLIP_Z:
        return matrix.copy()
    return MIRROR @ matrix @ MIRROR


def decompose(matrix):
    """Return translation / quaternion / scale of a 4x4 matrix."""
    translation = matrix[:3, 3]
    scale = np.linalg.norm(matrix[:3, :3], axis=0)
    rotation = matrix[:3, :3] / np.where(scale == 0, 1, scale)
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


def write_string(handle, value):
    encoded = value.encode("utf8")
    handle.write(struct.pack("<i", len(encoded)))
    handle.write(encoded)


# ------------------------------------------------------------------- converter
def build(glb, output, pose_output):
    model = glb.model
    skin = model["skins"][0]
    joints = skin["joints"]
    parents = glb.parents()
    joint_index = {node: slot for slot, node in enumerate(joints)}

    # ---- skeleton ----
    bones = []
    for node in joints:
        parent_node = parents.get(node)
        while parent_node is not None and parent_node not in joint_index:
            parent_node = parents.get(parent_node)
        if parent_node is not None:
            local_world = np.linalg.inv(glb.world(parent_node)) @ glb.world(node)
        else:
            local_world = glb.world(node)
        translation, rotation, scale = decompose(local_world)
        translation = convert_point(translation)
        if FLIP_Z:
            rotation = np.array([-rotation[0], -rotation[1], rotation[2], rotation[3]])
        bones.append({
            "name": glb.nodes[node].get("name") or f"joint_{node}",
            "parent": joint_index.get(parent_node, -1),
            "position": translation,
            "rotation": rotation,
            "scale": scale,
        })

    # ---- meshes ----
    meshes = []
    for mesh in model["meshes"]:
        primitives = mesh["primitives"]
        attributes = primitives[0]["attributes"]
        count = model["accessors"][attributes["POSITION"]]["count"]
        positions = glb.accessor(attributes["POSITION"]).astype(np.float64)
        normals = glb.accessor(attributes["NORMAL"]).astype(np.float64)
        uv0 = glb.accessor(attributes["TEXCOORD_0"]).astype(np.float64).copy()
        uv1 = glb.accessor(attributes.get("TEXCOORD_1", attributes["TEXCOORD_0"])).astype(np.float64).copy()
        uv0[:, 1] = 1.0 - uv0[:, 1]
        uv1[:, 1] = 1.0 - uv1[:, 1]
        sections = []
        for part in primitives:
            indices = glb.accessor(part["indices"]).reshape(-1, 3)
            sections.append((part["material"], indices[:, [0, 2, 1]]))
        meshes.append({
            "name": mesh["name"],
            "positions": convert_point(positions),
            "normals": convert_direction(normals),
            "uv0": uv0,
            "uv1": uv1,
            "sections": sections,
        })

    # ---- skin weights for the .pose file ----
    ibm = glb.accessor(skin["inverseBindMatrices"]).reshape(-1, 4, 4).transpose(0, 2, 1)
    weight_sets = {}
    for source, mesh in zip(model["meshes"], meshes):
        part = source["primitives"][0]["attributes"]
        if "JOINTS_0" not in part:
            continue
        indices = glb.accessor(part["JOINTS_0"]).astype(np.int64)
        values = glb.accessor(part["WEIGHTS_0"]).astype(np.float64).copy()
        values = np.maximum(values, 0.0)
        total = values.sum(axis=1, keepdims=True)
        values = np.divide(values, total, out=np.zeros_like(values), where=total > 0)
        weight_sets[mesh["name"]] = (indices, values)

    # ---- textures ----
    used_textures = []
    for mesh in meshes:
        for _, _ in mesh["sections"]:
            pass
    material_ids = sorted({section[0] for mesh in meshes for section in mesh["sections"]})
    materials = []
    texture_ids = []
    for material_id in material_ids:
        material = model["materials"][material_id]
        pbr = material.get("pbrMetallicRoughness", {})
        texture = pbr.get("baseColorTexture")
        index = texture["index"] if texture else None
        if index is not None and index not in texture_ids:
            texture_ids.append(index)
        materials.append((material, index))

    textures = []
    for index in texture_ids:
        texture = model["textures"][index]
        image = model["images"][texture["source"]]
        sampler = model["samplers"][texture["sampler"]] if "sampler" in texture else {}
        png = Image.open(io.BytesIO(glb.view(image["bufferView"])))
        if max(png.size) > MAX_TEXTURE:
            png.thumbnail((MAX_TEXTURE, MAX_TEXTURE), Image.Resampling.LANCZOS)
        buffer = io.BytesIO()
        (png.convert("RGB") if png.mode not in ("RGBA", "P") else png).save(buffer, format="PNG")
        wrap = {10497: 0, 33071: 1, 33648: 2}
        textures.append((wrap.get(sampler.get("wrapS", 10497), 0), wrap.get(sampler.get("wrapT", 10497), 0), buffer.getvalue()))

    # ---- YUK1 ----
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("wb") as handle:
        handle.write(struct.pack("<4s4i", b"YUK1", len(bones), len(textures), len(materials), len(meshes)))
        for bone in bones:
            write_string(handle, bone["name"])
            handle.write(struct.pack("<i10f", bone["parent"], *bone["position"], *bone["rotation"], *bone["scale"]))
        for wrap_s, wrap_t, pixels in textures:
            handle.write(struct.pack("<BBi", wrap_s, wrap_t, len(pixels)))
            handle.write(pixels)
        for material, texture in materials:
            pbr = material.get("pbrMetallicRoughness", {})
            write_string(handle, material.get("name", ""))
            sw, sh, ox, oy = 1.0, 1.0, 0.0, 0.0
            if texture is not None:
                source = model["textures"][texture]
                transform = source.get("extensions", {}).get("KHR_texture_transform", {})
                sw, sh = transform.get("scale", [1.0, 1.0])
                ox, oy = transform.get("offset", [0.0, 0.0])
            color = pbr.get("baseColorFactor", [1.0, 1.0, 1.0, 1.0])
            cutoff = material.get("alphaCutoff", 0.5) if material.get("alphaMode") == "MASK" else -1.0
            handle.write(struct.pack("<i?9f", texture_ids.index(texture) if texture is not None else -1,
                                     material.get("doubleSided", False), cutoff,
                                     *color, sw, sh, ox, 1 - sh - oy))
        for mesh in meshes:
            write_string(handle, mesh["name"])
            handle.write(struct.pack("<ii", len(mesh["positions"]), len(mesh["sections"])))
            handle.write(mesh["positions"].astype("<f4").tobytes())
            handle.write(mesh["normals"].astype("<f4").tobytes())
            handle.write(mesh["uv0"].astype("<f4").tobytes())
            handle.write(mesh["uv1"].astype("<f4").tobytes())
            for material_id, triangles in mesh["sections"]:
                handle.write(struct.pack("<ii", material_ids.index(material_id), triangles.size))
                handle.write(triangles.astype("<u4").tobytes())

    # ---- YPS1 ----
    with pose_output.open("wb") as handle:
        names = [mesh["name"] for mesh in meshes if mesh["name"] in weight_sets]
        handle.write(struct.pack("<4si", b"YPS1", len(names)))
        for name in names:
            indices, values = weight_sets[name]
            count = len(indices)
            used = np.unique(indices[values > 0])
            bind = convert_matrix(ibm[used])
            handle.write(struct.pack("<i", len(name.encode("utf8"))))
            handle.write(name.encode("utf8"))
            handle.write(struct.pack("<ii", count, len(used)))
            for slot, joint in enumerate(used):
                handle.write(struct.pack("<i", slot))
                handle.write(bind[slot].astype("<f4").tobytes())
            packed = np.zeros(count, dtype=np.dtype([("indices", "<i4", (4,)), ("values", "<f4", (4,))]))
            packed["indices"] = np.searchsorted(used, indices)
            packed["values"] = values
            handle.write(packed.tobytes())
            # positions/normals in bind space: the GLB is already posed, and the
            # bind matrices reproduce that frame, so store the same vertices back.
            positions = meshes[names.index(name)]["positions"]
            normals = meshes[names.index(name)]["normals"]
            handle.write(positions.astype("<f4").tobytes())
            handle.write(normals.astype("<f4").tobytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("glb", type=Path)
    parser.add_argument("output", type=Path, help="Directory receiving furuta-yuka.bytes / .pose")
    args = parser.parse_args()
    model, data = load_glb(args.glb)
    glb = Glb(model, data)
    args.output.mkdir(parents=True, exist_ok=True)
    build(glb, args.output / "furuta-yuka.bytes", args.output / "furuta-yuka.pose")
    print("wrote", args.output / "furuta-yuka.bytes", (args.output / "furuta-yuka.bytes").stat().st_size)
    print("wrote", args.output / "furuta-yuka.pose", (args.output / "furuta-yuka.pose").stat().st_size)


if __name__ == "__main__":
    main()
