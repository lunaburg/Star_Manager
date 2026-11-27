"""Build the female pose preview skin from the standing mannequin and its Unity skin export."""

import argparse
import struct
from pathlib import Path

import numpy as np


BONE = np.dtype([("index", "<i4"), ("bindpose", "<f4", (4, 4))])
WEIGHT = np.dtype([("indices", "<i4", (4,)), ("values", "<f4", (4,))])


def take(stream, layout):
    return struct.unpack(layout, stream.read(struct.calcsize(layout)))


def name(stream):
    length, = take(stream, "<i")
    return stream.read(length).decode("utf8")


def local_matrix(values):
    tx, ty, tz, x, y, z, w, sx, sy, sz = values
    matrix = np.eye(4)
    matrix[:3, :3] = np.array([
        [1 - 2 * (y*y + z*z), 2 * (x*y - z*w), 2 * (x*z + y*w)],
        [2 * (x*y + z*w), 1 - 2 * (x*x + z*z), 2 * (y*z - x*w)],
        [2 * (x*z - y*w), 2 * (y*z + x*w), 1 - 2 * (x*x + y*y)],
    ]) * [sx, sy, sz]
    matrix[:3, 3] = [tx, ty, tz]
    return matrix


def read_mannequin(stream):
    magic, bone_count, textures, materials, mesh_count = take(stream, "<4s4i")
    if magic != b"YUK1":
        raise ValueError("Invalid standing mannequin.")
    bones = []
    for _ in range(bone_count):
        name(stream)
        parent, *trs = take(stream, "<i10f")
        matrix = local_matrix(trs)
        bones.append(matrix if parent < 0 else bones[parent] @ matrix)
    for _ in range(textures):
        _, _, size = take(stream, "<BBi")
        stream.seek(size, 1)
    for _ in range(materials):
        name(stream)
        stream.seek(struct.calcsize("<i?9f"), 1)
    meshes = {}
    for _ in range(mesh_count):
        mesh = name(stream)
        count, sections = take(stream, "<2i")
        vectors = np.frombuffer(stream.read(count * 24), dtype="<f4").reshape(2, count, 3)
        meshes[mesh] = vectors
        stream.seek(count * 16, 1)
        for _ in range(sections):
            _, index_count = take(stream, "<2i")
            stream.seek(index_count * 4, 1)
    return np.asarray(bones), meshes


def write_skin(stream, mesh, vectors, rig, source):
    with source.open("rb") as raw:
        vertices, bone_count = take(raw, "<2i")
        bones = np.frombuffer(raw.read(bone_count * BONE.itemsize), dtype=BONE)
        weights = np.frombuffer(raw.read(), dtype=WEIGHT).copy()
    if vertices != len(vectors[0]) or len(weights) != vertices:
        raise ValueError(f"Vertex count mismatch in {mesh}.")
    indices, values = weights["indices"], weights["values"]
    if not np.isfinite(values).all():
        raise ValueError(f"Invalid skin weights in {mesh}.")
    np.maximum(values, 0, out=values)
    active = values > 0
    if not np.all(active.any(axis=1)):
        raise ValueError(f"Invalid skin weights in {mesh}.")
    if np.any(indices[active] < 0) or np.any(indices[active] >= bone_count):
        raise ValueError(f"Invalid bone indices in {mesh}.")
    indices[~active] = 0
    used = np.unique(indices[active])
    mapped = bones["index"][used]
    if np.any(mapped < 0) or np.any(mapped >= len(rig)):
        raise ValueError(f"Weighted bones are missing from the mannequin in {mesh}.")
    indices[:] = np.searchsorted(used, np.where(active, indices, used[0]))
    values /= values.sum(axis=1, keepdims=True)
    matrices = rig[mapped] @ bones["bindpose"][used]
    blended = np.einsum("vw,vwij->vij", values, matrices[indices])
    inverse = np.linalg.inv(blended[:, :3, :3])
    positions = np.einsum("vij,vj->vi", inverse, vectors[0] - blended[:, :3, 3])
    normals = np.einsum("vij,vj->vi", inverse, vectors[1])
    lengths = np.linalg.norm(normals, axis=1, keepdims=True)
    normals /= np.where(lengths > 0, lengths, 1)
    encoded_name = mesh.encode("utf8")
    stream.write(struct.pack("<i", len(encoded_name)))
    stream.write(encoded_name)
    stream.write(struct.pack("<ii", vertices, len(used)))
    stream.write(bones[used].tobytes())
    stream.write(weights.tobytes())
    stream.write(positions.astype("<f4").tobytes())
    stream.write(normals.astype("<f4").tobytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mannequin", type=Path)
    parser.add_argument("export", type=Path, help="Directory containing the HS2Next *.weights files")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with args.mannequin.open("rb") as source:
        rig, meshes = read_mannequin(source)
    with args.output.open("wb") as output:
        output.write(struct.pack("<4si", b"YPS1", len(meshes)))
        for mesh, vectors in meshes.items():
            write_skin(output, mesh, vectors, rig, args.export / f"{mesh}.weights")


if __name__ == "__main__":
    main()
