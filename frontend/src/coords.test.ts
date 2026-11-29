import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { Quaternion, Vector3 } from "three";
import { gltfToMjVec, mjToGltfQuat, mjToGltfVec } from "./coords";

// Same fixtures as tests/test_p08_assets.py (Python): one conversion contract.
const cases = JSON.parse(
  readFileSync(fileURLToPath(new URL("../../tests/fixtures/coord_cases.json", import.meta.url)), "utf8"),
) as { vectors: { mj: number[]; gltf: number[] }[]; quaternions: { label: string; mj_wxyz: number[]; gltf_xyzw: number[] }[] };

describe("P08 coordinate conversion", () => {
  it("maps fixture vectors", () => {
    for (const c of cases.vectors) {
      mjToGltfVec(c.mj).forEach((v, i) => expect(v).toBeCloseTo(c.gltf[i], 12));
      gltfToMjVec(c.gltf).forEach((v, i) => expect(v).toBeCloseTo(c.mj[i], 12));
    }
  });

  it("maps fixture quaternions", () => {
    for (const c of cases.quaternions) {
      mjToGltfQuat(c.mj_wxyz).forEach((v, i) => expect(v, c.label).toBeCloseTo(c.gltf_xyzw[i], 12));
    }
  });

  it("rotating then converting equals converting then rotating (90 degree cases, Three.js math)", () => {
    for (const c of cases.quaternions) {
      const [w, x, y, z] = c.mj_wxyz;
      const qGl = new Quaternion(...mjToGltfQuat(c.mj_wxyz));
      for (const v of [[1, 0, 0], [0, 1, 0], [0, 0, 1], [0.3, -0.2, 0.5]]) {
        // rotate in MuJoCo frame using three's math on raw components, then convert
        const rotatedMj = new Vector3(...v).applyQuaternion(new Quaternion(x, y, z, w));
        const expected = mjToGltfVec([rotatedMj.x, rotatedMj.y, rotatedMj.z]);
        const got = new Vector3(...mjToGltfVec(v)).applyQuaternion(qGl);
        expect(got.x).toBeCloseTo(expected[0], 12);
        expect(got.y).toBeCloseTo(expected[1], 12);
        expect(got.z).toBeCloseTo(expected[2], 12);
      }
    }
  });
});
