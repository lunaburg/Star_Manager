"""Build the preview mannequin and skin maps from its posed GLB and HS2Next snapshot."""

import argparse
import io
import json
import struct
from pathlib import Path

import numpy as np
from PIL import Image


def load_glb(path):
    with path.open("rb") as file:
        magic, version, _, json_size, kind = struct.unpack("<4sIII4s", file.read(20))
        if (magic, version, kind) != (b"glTF", 2, b"JSON"):
            raise ValueError("Expected a binary glTF 2.0 file.")
        model = json.loads(file.read(json_size))
        size, kind = struct.unpack("<I4s", file.read(8))
        if kind != b"BIN\0":
            raise ValueError("Expected embedded model data.")
        return model, file.read(size)


def write_string(output, value):
    encoded = value.encode("utf8")
    output.write(struct.pack("<i", len(encoded)))
    output.write(encoded)


def welded_edges(positions, triangles):
    _, representatives, groups = np.unique(np.round(positions, 6), axis=0,
                                            return_index=True, return_inverse=True)
    faces = groups[triangles]
    edges = np.vstack([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]])
    unique_edges, counts = np.unique(np.sort(edges, axis=1), axis=0, return_counts=True)
    return representatives, groups, unique_edges[counts == 1]


def join_neck(head, body):
    head_positions, head_normals, head_faces = head
    body_positions, body_normals, body_faces = body
    head_ids, head_groups, head_border = welded_edges(head_positions, head_faces)
    _, body_groups, body_border = welded_edges(body_positions, body_faces)
    candidates = np.unique(head_border)
    delta = head_positions[head_ids[candidates], None] - body_positions
    squared_distance = np.einsum("ijk,ijk->ij", delta, delta)
    nearest = squared_distance.argmin(axis=1)
    close = squared_distance[np.arange(len(nearest)), nearest] < (0.004 ** 2)
    head_ring = candidates[close]
    body_ring = nearest[close]
    if len(head_ring) != 28 or len(np.unique(body_groups[body_ring])) != len(head_ring):
        raise ValueError("Furuta Yuka must have a one-to-one, 28-vertex neck seam.")

    # The body has an inward-rolled lip under the head. Use its outer edge as
    # the seam and remove the overlapping lip before matching shading normals.
    old_rim = np.unique(body_border)
    if len(old_rim) != len(head_ring):
        raise ValueError("Unexpected body neck rim.")
    keep = ~np.isin(body_groups[body_faces], old_rim).any(axis=1)
    trimmed = body_faces[keep]
    _, _, trim_border = welded_edges(body_positions, trimmed)
    head_to_body = dict(zip(head_ring, body_groups[body_ring]))
    joined_edges = {tuple(sorted((head_to_body[a], head_to_body[b])))
                    for a, b in head_border if a in head_to_body and b in head_to_body}
    if joined_edges != {tuple(edge) for edge in trim_border}:
        raise ValueError("The trimmed body and the head must have matching neck edges.")

    for group, vertex in zip(head_ring, body_ring):
        head_aliases = head_groups == group
        body_aliases = body_groups == body_groups[vertex]
        head_positions[head_aliases] = body_positions[vertex]
        head_normals[head_aliases] = body_normals[vertex]
        body_normals[body_aliases] = body_normals[vertex]
    return trimmed


def build(model, data, bones, output):
    def view(index):
        item = model["bufferViews"][index]
        offset = item.get("byteOffset", 0)
        return data[offset:offset + item["byteLength"]]

    def accessor(index):
        item = model["accessors"][index]
        if item.get("byteOffset", 0) != 0:
            raise ValueError("Expected dedicated buffer views.")
        return view(item["bufferView"])

    excluded = {"bag", "o_gloves_sharpnails", "o_bra_a", "o_shorts_a"}
    meshes = [item for item in model["meshes"] if item["name"] not in excluded]
    skin_meshes = {}
    for name in ("o_head", "o_body_cf"):
        mesh = next(item for item in meshes if item["name"] == name)
        [part] = mesh["primitives"]
        attributes = part["attributes"]
        positions = np.frombuffer(accessor(attributes["POSITION"]), dtype="<f4").reshape(-1, 3).copy()
        normals = np.frombuffer(accessor(attributes["NORMAL"]), dtype="<f4").reshape(-1, 3).copy()
        faces = np.frombuffer(accessor(part["indices"]), dtype="<u4").reshape(-1, 3)
        skin_meshes[name] = (positions, normals, faces)
    body_positions, body_normals, _ = skin_meshes["o_body_cf"]
    trimmed = join_neck(skin_meshes["o_head"], skin_meshes["o_body_cf"])
    skin_meshes["o_body_cf"] = (body_positions, body_normals, trimmed)
    material_ids = sorted({part["material"] for mesh in meshes for part in mesh["primitives"]})
    materials = [model["materials"][index] for index in material_ids]
    # The full model retains high resolution normal maps. This preview uses base colour for the small viewport.
    textures = [item["pbrMetallicRoughness"].get("baseColorTexture") for item in materials]
    texture_ids = sorted({item["index"] for item in textures if item})
    output.write(struct.pack("<4siiii", b"YUK1", len(bones), len(texture_ids), len(materials), len(meshes)))
    for bone in bones:
        write_string(output, bone["name"])
        output.write(struct.pack("<i10f", bone["parent"], *bone["position"], *bone["rotation"], *bone["scale"]))

    wrap_mode = {10497: 0, 33071: 1, 33648: 2}
    alpha_textures = {texture["index"] for material, texture in zip(materials, textures)
                      if texture and material.get("alphaMode") == "MASK"}
    eyelash_textures = {texture["index"]: material["alphaCutoff"]
                       for material, texture in zip(materials, textures)
                       if texture and "eyelash" in material.get("extras", {}).get("sourceShader", "").lower()}
    for index in texture_ids:
        texture = model["textures"][index]
        image = model["images"][texture["source"]]
        sampler = model["samplers"][texture["sampler"]]
        pixels = view(image["bufferView"])
        png = Image.open(io.BytesIO(pixels))
        if index in eyelash_textures:
            # The GLB alpha contains the red-channel coverage from the original HS2 texture.
            # Preserve its resolution and bake the source cutoff for the blended material.
            coverage = np.array(png.convert("RGBA"))
            alpha = coverage[..., 3]
            alpha[alpha < eyelash_textures[index] * 255] = 0
            out = io.BytesIO()
            Image.fromarray(coverage).save(out, format="PNG")
            pixels = out.getvalue()
        elif index not in alpha_textures or max(png.size) > 1536:
            if index not in alpha_textures:
                png = png.convert("RGB")
            png.thumbnail((1536, 1536), Image.Resampling.LANCZOS)
            out = io.BytesIO()
            png.save(out, format="PNG")
            pixels = out.getvalue()
        output.write(struct.pack("<BBi", wrap_mode[sampler["wrapS"]], wrap_mode[sampler["wrapT"]], len(pixels)))
        output.write(pixels)

    for material, texture in zip(materials, textures):
        pbr = material["pbrMetallicRoughness"]
        write_string(output, material["name"])
        sw, sh, ox, oy = 1, 1, 0, 0
        if texture:
            transform = texture.get("extensions", {}).get("KHR_texture_transform", {})
            sw, sh = transform.get("scale", [1, 1])
            ox, oy = transform.get("offset", [0, 0])
        output.write(struct.pack("<i?9f", texture_ids.index(texture["index"]) if texture else -1,
            material.get("doubleSided", False),
            material.get("alphaCutoff", 0.5) if material.get("alphaMode") == "MASK" else -1,
            *pbr["baseColorFactor"], sw, sh, ox, 1 - sh - oy))

    for mesh in meshes:
        write_string(output, mesh["name"])
        parts = mesh["primitives"]
        attributes = parts[0]["attributes"]
        assert all(part["attributes"] == attributes for part in parts)
        count = model["accessors"][attributes["POSITION"]]["count"]
        output.write(struct.pack("<ii", count, len(parts)))
        skin = skin_meshes.get(mesh["name"])
        if skin:
            positions, normals, skin_faces = skin
        else:
            positions = np.frombuffer(accessor(attributes["POSITION"]), dtype="<f4").reshape(-1, 3).copy()
            normals = np.frombuffer(accessor(attributes["NORMAL"]), dtype="<f4").reshape(-1, 3).copy()
        positions *= [10, 10, -10]
        output.write(positions.tobytes())
        normals[:, 2] *= -1
        output.write(normals.tobytes())
        for field in ("TEXCOORD_0", "TEXCOORD_1"):
            uv = np.frombuffer(accessor(attributes.get(field, attributes["TEXCOORD_0"])), dtype="<f4")
            uv = uv.reshape(-1, 2).copy()
            uv[:, 1] = 1 - uv[:, 1]
            output.write(uv.tobytes())
        for part in parts:
            indices = skin_faces if skin else np.frombuffer(accessor(part["indices"]), dtype="<u4").reshape(-1, 3)
            triangles = indices[:, [0, 2, 1]]
            output.write(struct.pack("<ii", material_ids.index(part["material"]), triangles.size))
            output.write(triangles.tobytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("glb", type=Path)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    model, data = load_glb(args.glb)
    snapshot = json.loads(args.snapshot.read_text(encoding="utf8"))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("wb") as output:
        build(model, data, snapshot["bones"], output)
    with args.output.with_suffix(".skin").open("wb") as output:
        write_skin_maps(args.snapshot.parent, snapshot["materials"], output)


def write_skin_maps(folder, materials, output):
    output.write(b"YSK1")
    for name in ("cf_m_skin_head_02", "cf_m_skin_body_00"):
        material = next(item for item in materials if item["name"] == name)
        for property_name in ("_BumpMap", "_BumpMap2", "_OcclusionMap", "_DetailMainTex"):
            source = material["textures"][property_name]
            with Image.open(folder / source["file"]) as image:
                image.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
                buffer = io.BytesIO()
                image.save(buffer, format="PNG")
            data = buffer.getvalue()
            output.write(struct.pack("<?i", source["srgb"], len(data)))
            output.write(data)


if __name__ == "__main__":
    main()
