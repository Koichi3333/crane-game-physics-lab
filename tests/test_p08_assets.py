"""P08 and Phase 2: rendered poses agree with physics poses.

* the MuJoCo <-> glTF conversion is checked on known coordinates and 90 degree rotations;
* every body node in the exported GLB sits at the physics body's initial pose;
* every collision geom exported from Blender has the physics geom's size and pose;
* the manifest lists exactly the physics bodies and geoms.

The asset tests read the committed files in assets/; when they fail after a
scenario change, rebuild with ``BLENDER=... scripts/build_assets.sh``.
"""

import json
import math
from pathlib import Path

import mujoco
import numpy as np
import pytest

from crane_sim.coords import (gltf_to_mj_quat, gltf_to_mj_vec, mj_to_gltf_quat, mj_to_gltf_vec,
                              quat_to_matrix_wxyz, same_rotation)
from crane_sim.gltf import GltfNodes, read_glb_json
from crane_sim.layout import MOVING_BODIES
from crane_sim.physics import PhysicsWorld
from crane_sim.scenario import Scenario

ROOT = Path(__file__).resolve().parents[1]
STAGES = ["bridge", "flat_grasp", "plush"]
FIXTURES = ROOT / "tests/fixtures/coord_cases.json"


# ------------------------------------------------------ coordinate conversion
def _axis_quat(axis, deg):
    a = math.radians(deg) / 2
    return [math.cos(a), *(math.sin(a) * np.asarray(axis, float))]


def test_p08_known_vectors():
    assert mj_to_gltf_vec([1, 0, 0]) == [1, 0, 0]   # right stays right
    assert mj_to_gltf_vec([0, 0, 1]) == [0, 1, 0]   # MuJoCo up -> glTF up
    assert mj_to_gltf_vec([0, 1, 0]) == [0, 0, -1]  # into the cabinet -> away from a +Z viewer
    assert mj_to_gltf_vec([0.1, 0.2, 0.3]) == [0.1, 0.3, -0.2]
    for v in ([0.1, -0.2, 0.3], [-1, 2, -3]):
        assert gltf_to_mj_vec(mj_to_gltf_vec(v)) == pytest.approx(v)


@pytest.mark.parametrize("axis", [(1, 0, 0), (0, 1, 0), (0, 0, 1)])
@pytest.mark.parametrize("deg", [90, -90, 180])
def test_p08_rotations_commute_with_conversion(axis, deg):
    """Rotating in MuJoCo then converting == converting then rotating in glTF."""
    q_mj = _axis_quat(axis, deg)
    q_gl = mj_to_gltf_quat(q_mj)  # xyzw
    R_gl = quat_to_matrix_wxyz([q_gl[3], *q_gl[:3]])
    R_mj = quat_to_matrix_wxyz(q_mj)
    for v in ([1, 0, 0], [0, 1, 0], [0, 0, 1], [0.3, -0.2, 0.5]):
        expected = mj_to_gltf_vec(R_mj @ np.asarray(v, float))
        got = R_gl @ np.asarray(mj_to_gltf_vec(v))
        np.testing.assert_allclose(got, expected, atol=1e-12)
    assert same_rotation(gltf_to_mj_quat(q_gl), q_mj)


def test_p08_yaw_90_box_example():
    """The bridge box is yawed 90 deg about MuJoCo Z; in glTF that is about +Y."""
    q_gl = mj_to_gltf_quat(_axis_quat((0, 0, 1), 90))
    np.testing.assert_allclose(q_gl, [0, math.sin(math.pi / 4), 0, math.cos(math.pi / 4)], atol=1e-12)


def test_p08_shared_fixtures_match():
    """The frontend's TypeScript conversion is tested against these same cases."""
    cases = json.loads(FIXTURES.read_text())
    assert len(cases["vectors"]) >= 6 and len(cases["quaternions"]) >= 9
    for c in cases["vectors"]:
        assert mj_to_gltf_vec(c["mj"]) == pytest.approx(c["gltf"])
    for c in cases["quaternions"]:
        assert mj_to_gltf_quat(c["mj_wxyz"]) == pytest.approx(c["gltf_xyzw"])


# --------------------------------------------------------------- the assets
@pytest.fixture(scope="module", params=STAGES)
def stage(request):
    name = request.param
    scenario = Scenario.load(ROOT / f"scenarios/{name}.yaml")
    folder = ROOT / "assets" / name
    return {
        "scenario": scenario,
        "physics": PhysicsWorld(scenario),
        "manifest": json.loads((folder / "manifest.json").read_text()),
        "visual": GltfNodes(read_glb_json(folder / "scene.glb")),
        "collision": GltfNodes(read_glb_json(folder / "collision.glb")),
    }


def test_manifest_matches_scenario_and_bodies(stage):
    s, man, ph = stage["scenario"], stage["manifest"], stage["physics"]
    assert man["scene"] == {"name": s.name, "version": s.version, "layout_version": 1}
    assert man["units"] == "m"
    expected = set(MOVING_BODIES) | set(ph.prize_ids)
    assert {b["id"] for b in man["bodies"]} == expected
    for b in man["bodies"]:
        assert b["node"] == f"BODY_{b['id']}"
        assert b["origin_offset"] == [0.0, 0.0, 0.0]
        assert b["visual_nodes"], f"{b['id']} has nothing to render"
    m = ph.model
    collision_geoms = {
        mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_GEOM, g)
        for g in range(m.ngeom) if m.geom_contype[g] or m.geom_conaffinity[g]
    }
    assert {g["geom"] for g in man["collision_geoms"]} == collision_geoms


def test_p08_body_nodes_sit_at_physics_poses(stage):
    ph, man = stage["physics"], stage["manifest"]
    d = ph.data
    for b in man["bodies"]:
        bid = mujoco.mj_name2id(ph.model, mujoco.mjtObj.mjOBJ_BODY, b["id"])
        for nodes in (stage["visual"], stage["collision"]):
            assert b["node"] in nodes
            assert nodes.parent_name(b["node"]) is None, "body nodes are top-level (world poses)"
            assert nodes.scale(b["node"]) == pytest.approx([1, 1, 1])
            np.testing.assert_allclose(gltf_to_mj_vec(nodes.translation(b["node"])), d.xpos[bid], atol=1e-5)
            assert same_rotation(gltf_to_mj_quat(nodes.rotation_xyzw(b["node"])), d.xquat[bid], tol=1e-6)


def test_every_visual_node_moves_with_a_body_or_is_static(stage):
    man, vis = stage["manifest"], stage["visual"]
    owners = ({man["static_node"]} | {b["node"] for b in man["bodies"]}
              | {t["node"] for t in man["prize_templates"]})
    for name in vis.by_name:
        if name.startswith("VIS_"):
            p = name
            while p is not None and p not in owners:
                p = vis.parent_name(p)
            assert p in owners, f"{name} is not under a body node"
    assert not any(n.startswith(("COL_", "JNT_")) for n in vis.by_name), "debug nodes leaked into scene.glb"


def test_collision_geoms_match_physics_sizes_and_poses(stage):
    ph, man, col = stage["physics"], stage["manifest"], stage["collision"]
    m = ph.model
    for g in man["collision_geoms"]:
        gid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_GEOM, g["geom"])
        node = g["node"]
        # local pose relative to the owning body (static geoms: world)
        np.testing.assert_allclose(gltf_to_mj_vec(col.translation(node)), m.geom_pos[gid], atol=1e-6)
        assert same_rotation(gltf_to_mj_quat(col.rotation_xyzw(node)), m.geom_quat[gid], tol=1e-6)
        # mesh extents in the geom frame
        lo, hi = col.mesh_bounds(node)
        half = np.abs(np.array(gltf_to_mj_vec([(h - l) / 2 for l, h in zip(lo, hi)])))
        size = m.geom_size[gid]
        expected = {
            "box": size,
            "plane": [size[0], size[1], 0.0],
            "sphere": [size[0]] * 3,
            "cylinder": [size[0], size[0], size[1]],
            "capsule": [size[0], size[0], size[1] + size[0]],
        }[g["type"]]
        # tessellated round shapes are inscribed: allow 2 % on curved extents
        np.testing.assert_allclose(half, expected, rtol=0.02, atol=1e-6, err_msg=node)


def test_lift_cable_stretch_is_declared(stage):
    stretch = stage["manifest"]["stretch"]
    assert stretch == [{"node": "VIS_LiftCable", "from_body": "carriage_y", "to_body": "claw_head",
                        "axis": "-Z of the from_body frame", "unit_length": 1.0}]
    assert stage["visual"].parent_name("VIS_LiftCable") == "BODY_carriage_y"


def test_drop_zone_site_matches_scenario(stage):
    dz = stage["scenario"].drop_zone
    site = next(s for s in stage["manifest"]["sites"] if s["node"] == "SITE_DropZone")
    np.testing.assert_allclose(site["center"], [sum(dz.x) / 2, sum(dz.y) / 2, dz.z_boundary / 2], atol=1e-6)
    np.testing.assert_allclose(site["half_size"], [(dz.x[1] - dz.x[0]) / 2, (dz.y[1] - dz.y[0]) / 2,
                                                   dz.z_boundary / 2], atol=1e-6)


def test_static_follow_nodes_exist_and_follow_static_geoms(stage):
    """Nodes that follow a tunable geom (bar gap, D16) exist and name static geoms."""
    man, m = stage["manifest"], stage["physics"].model
    static = {g["geom"] for g in man["collision_geoms"] if g["body"] == "world"}
    visual = set(man["static_visual_nodes"])
    for f in man["static_follow"]:
        assert f["geom"] in static and f["node"] in visual
        assert mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_GEOM, f["geom"]) >= 0
    if stage["scenario"].stage == "bridge":
        assert {f["geom"] for f in man["static_follow"]} == {"bar_front", "bar_back"}


def _geom_half_extents(gtype, size):
    return {
        "box": size,
        "plane": [size[0], size[1], 0.0],
        "sphere": [size[0]] * 3,
        "cylinder": [size[0], size[0], size[1]],
        "capsule": [size[0], size[0], size[1] + size[0]],
    }[gtype]


def test_plush_templates_match_physics(stage):
    """Every stage ships a template per plush kind (for plush dropped in at run time),
    and its collision shapes are the ones MuJoCo builds for that kind."""
    from crane_sim import plush
    from crane_sim.layout import plush_templates

    man, col, vis = stage["manifest"], stage["collision"], stage["visual"]
    expected = plush_templates()
    assert {t["kind"] for t in man["prize_templates"]} == set(plush.KINDS)
    for t in man["prize_templates"]:
        assert t["node"] == f"TPL_{t['kind']}" and t["node"] in vis and t["node"] in col
        assert t["visual_nodes"], t["kind"]
        geoms = {g["name"]: g for g in expected[t["kind"]]["geoms"]}
        assert {c["geom"] for c in t["collision"]} == set(geoms)
        for c in t["collision"]:
            g = geoms[c["geom"]]
            assert col.parent_name(c["node"]) == t["node"]
            np.testing.assert_allclose(gltf_to_mj_vec(col.translation(c["node"])), g["pos"], atol=1e-6)
            assert same_rotation(gltf_to_mj_quat(col.rotation_xyzw(c["node"])), g["quat_wxyz"], tol=1e-6)
            lo, hi = col.mesh_bounds(c["node"])
            half = np.abs(np.array(gltf_to_mj_vec([(h - l) / 2 for l, h in zip(lo, hi)])))
            np.testing.assert_allclose(half, _geom_half_extents(g["type"], g["size"]), rtol=0.02, atol=1e-6)


def test_plush_bodies_declare_their_kind(stage):
    kinds = {p.id: p.kind for p in stage["scenario"].prizes if p.shape == "plush"}
    for b in stage["manifest"]["bodies"]:
        assert b.get("kind") == kinds.get(b["id"])
