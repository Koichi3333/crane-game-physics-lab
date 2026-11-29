"""The Blender exporter rejects scenes that break the naming/scale rules (spec §6).

Needs Blender 4.2: set BLENDER=/path/to/blender or put ``blender`` on PATH;
skipped otherwise.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BLENDER = os.environ.get("BLENDER") or shutil.which("blender")
pytestmark = [pytest.mark.blender, pytest.mark.skipif(not BLENDER, reason="Blender not available")]

BAD_SCENE = '''
import bpy, bmesh
bpy.ops.wm.read_factory_settings(use_empty=True)
def mesh(name):
    me = bpy.data.meshes.new(name); bm = bmesh.new(); bmesh.ops.create_cube(bm, size=0.1); bm.to_mesh(me)
    ob = bpy.data.objects.new(name, me); bpy.context.scene.collection.objects.link(ob); return ob
root = bpy.data.objects.new("GRP_Scene", None); bpy.context.scene.collection.objects.link(root)
root["scene_name"] = "bad"; root["scene_version"] = 1
static = bpy.data.objects.new("GRP_Static", None); bpy.context.scene.collection.objects.link(static)
body = bpy.data.objects.new("BODY_prize_001", None); bpy.context.scene.collection.objects.link(body)
body["mj_body"] = "prize_001"
twin = bpy.data.objects.new("BODY_prize_twin", None); bpy.context.scene.collection.objects.link(twin)
twin["mj_body"] = "prize_001"                      # duplicate body id
a = mesh("VIS_Scaled"); a.parent = static; a.scale = (2, 1, 1)   # unapplied scale
b = mesh("VIS_Orphan")                              # not under a body or GRP_Static
c = mesh("Cube")                                    # unknown prefix
d = mesh("COL_bad"); d.parent = body; d["mj_geom"] = "g"; d["mj_type"] = "torus"   # unsupported shape
bpy.ops.wm.save_as_mainfile(filepath=OUT)
'''


def test_exporter_reports_every_rule_violation(tmp_path):
    blend = tmp_path / "bad.blend"
    script = tmp_path / "make_bad.py"
    script.write_text(f"OUT = {str(blend)!r}\n" + BAD_SCENE)
    subprocess.run([BLENDER, "-b", "--factory-startup", "--python-exit-code", "1", "--python", str(script)],
                   check=True, capture_output=True)
    out = subprocess.run(
        [BLENDER, "-b", str(blend), "--python-exit-code", "1", "--python", str(ROOT / "blender/export_scene.py"),
         "--", "--out", str(tmp_path / "out")],
        capture_output=True, text=True,
    )
    assert out.returncode != 0
    log = out.stdout
    assert "EXPORT FAILED" in log
    for expected in ("VIS_Scaled: unapplied scale", "VIS_Orphan: not parented", "Cube: unknown name prefix",
                     "duplicate body id prize_001", "COL_bad: unsupported collision shape"):
        assert expected in log, expected
    assert not (tmp_path / "out" / "scene.glb").exists()
