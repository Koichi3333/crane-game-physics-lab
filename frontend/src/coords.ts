/**
 * MuJoCo (right-handed, Z-up, quaternion w,x,y,z) -> glTF / Three.js
 * (right-handed, Y-up, quaternion x,y,z,w). Same rules as crane_sim/coords.py:
 * vector (x, y, z) -> (x, z, -y); a rotation keeps its angle and its axis is
 * mapped like a vector (R_gl = C R_mj C^-1). Checked against the shared
 * fixtures in tests/fixtures/coord_cases.json (P08).
 */
export type Vec3 = [number, number, number];
export type QuatWXYZ = [number, number, number, number];
export type QuatXYZW = [number, number, number, number];

export function mjToGltfVec(v: readonly number[]): Vec3 {
  return [v[0], v[2], -v[1]];
}

export function mjToGltfQuat(q: readonly number[]): QuatXYZW {
  const [w, x, y, z] = q;
  return [x, z, -y, w];
}

export function gltfToMjVec(v: readonly number[]): Vec3 {
  return [v[0], -v[2], v[1]];
}
