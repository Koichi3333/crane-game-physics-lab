"""Coordinate conventions between MuJoCo/Blender and glTF/Three.js (spec §6).

* MuJoCo and Blender: right-handed, Z-up (X right, Y into the cabinet).
  Quaternions in MuJoCo are (w, x, y, z).
* glTF and Three.js: right-handed, Y-up. Quaternions are (x, y, z, w).

The basis change C maps a MuJoCo vector to glTF: (x, y, z) -> (x, z, -y).
Orientations transform as R_gl = C R_mj C^-1. In quaternion form that is the
rotation axis mapped by C with the same angle, because C is a proper rotation
(-90 deg about X).

The same functions exist in TypeScript (frontend) and are checked against the
shared fixtures in ``tests/fixtures/coord_cases.json``.
"""

from __future__ import annotations

from typing import Sequence

import numpy as np

#: basis change MuJoCo -> glTF
C = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, 1.0], [0.0, -1.0, 0.0]])


def mj_to_gltf_vec(v: Sequence[float]) -> list[float]:
    x, y, z = v
    return [float(x), float(z), float(-y)]


def gltf_to_mj_vec(v: Sequence[float]) -> list[float]:
    x, y, z = v
    return [float(x), float(-z), float(y)]


def mj_to_gltf_quat(q_wxyz: Sequence[float]) -> list[float]:
    """MuJoCo (w,x,y,z) -> glTF/Three.js (x,y,z,w) in the Y-up basis."""
    w, x, y, z = q_wxyz
    gx, gy, gz = mj_to_gltf_vec((x, y, z))
    return [gx, gy, gz, float(w)]


def gltf_to_mj_quat(q_xyzw: Sequence[float]) -> list[float]:
    x, y, z, w = q_xyzw
    mx, my, mz = gltf_to_mj_vec((x, y, z))
    return [float(w), mx, my, mz]


def quat_to_matrix_wxyz(q: Sequence[float]) -> np.ndarray:
    w, x, y, z = np.asarray(q, float) / np.linalg.norm(q)
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )


def same_rotation(q1_wxyz: Sequence[float], q2_wxyz: Sequence[float], tol: float = 1e-6) -> bool:
    """True if two quaternions describe the same rotation (q and -q are equal)."""
    return abs(abs(float(np.dot(q1_wxyz, q2_wxyz))) - 1.0) < tol
