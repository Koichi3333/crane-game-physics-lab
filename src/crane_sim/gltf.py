"""Minimal GLB reader: enough to check exported assets against the physics model."""

from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import Any

GLB_MAGIC = 0x46546C67  # "glTF"
CHUNK_JSON = 0x4E4F534A


def read_glb_json(path: str | Path) -> dict[str, Any]:
    data = Path(path).read_bytes()
    magic, version, length = struct.unpack_from("<III", data, 0)
    if magic != GLB_MAGIC or version != 2:
        raise ValueError(f"{path}: not a glTF 2.0 binary")
    if length != len(data):
        raise ValueError(f"{path}: truncated ({len(data)} of {length} bytes)")
    chunk_len, chunk_type = struct.unpack_from("<II", data, 12)
    if chunk_type != CHUNK_JSON:
        raise ValueError(f"{path}: first chunk is not JSON")
    return json.loads(data[20:20 + chunk_len])


class GltfNodes:
    """Name-indexed access to node transforms (local, in glTF axes)."""

    def __init__(self, doc: dict[str, Any]):
        self.doc = doc
        self.nodes = doc.get("nodes", [])
        self.by_name = {n.get("name"): i for i, n in enumerate(self.nodes)}
        self.parent: dict[int, int] = {}
        for i, n in enumerate(self.nodes):
            for c in n.get("children", []):
                self.parent[c] = i

    def __contains__(self, name: str) -> bool:
        return name in self.by_name

    def node(self, name: str) -> dict[str, Any]:
        return self.nodes[self.by_name[name]]

    def parent_name(self, name: str) -> str | None:
        p = self.parent.get(self.by_name[name])
        return None if p is None else self.nodes[p].get("name")

    def translation(self, name: str) -> list[float]:
        return list(self.node(name).get("translation", [0.0, 0.0, 0.0]))

    def rotation_xyzw(self, name: str) -> list[float]:
        return list(self.node(name).get("rotation", [0.0, 0.0, 0.0, 1.0]))

    def scale(self, name: str) -> list[float]:
        return list(self.node(name).get("scale", [1.0, 1.0, 1.0]))

    def mesh_bounds(self, name: str) -> tuple[list[float], list[float]]:
        """Union of POSITION accessor min/max of the node's mesh (node-local, glTF axes)."""
        mesh = self.doc["meshes"][self.node(name)["mesh"]]
        lo, hi = [float("inf")] * 3, [float("-inf")] * 3
        for prim in mesh["primitives"]:
            acc = self.doc["accessors"][prim["attributes"]["POSITION"]]
            lo = [min(a, b) for a, b in zip(lo, acc["min"])]
            hi = [max(a, b) for a, b in zip(hi, acc["max"])]
        return lo, hi
