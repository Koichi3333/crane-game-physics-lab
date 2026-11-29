#!/usr/bin/env bash
# Build Blender scenes and export GLB + manifest for every stage.
#
#   BLENDER=/path/to/blender scripts/build_assets.sh [--preview]
#
# Outputs: assets/<stage>/{scene.glb,collision.glb,manifest.json}
#          build/<stage>/{layout.json,scene.blend}   (intermediate, not tracked)
#          docs/figures/preview_<stage>.png           (with --preview)
set -euo pipefail
cd "$(dirname "$0")/.."
BLENDER="${BLENDER:-blender}"
command -v "$BLENDER" >/dev/null || { echo "Blender not found; set BLENDER=/path/to/blender (4.2 LTS)"; exit 1; }
for scenario in scenarios/*.yaml; do
  stage="$(basename "$scenario" .yaml)"
  mkdir -p "build/$stage" "assets/$stage"
  uv run --frozen python -m crane_sim export-layout --scenario "$scenario" --out "build/$stage/layout.json"
  "$BLENDER" -b --factory-startup --python-exit-code 1 --python blender/build_scene.py -- \
      "build/$stage/layout.json" "build/$stage/scene.blend" | grep -E "saved|rror" || true
  "$BLENDER" -b "build/$stage/scene.blend" --python-exit-code 1 --python blender/export_scene.py -- \
      --out "assets/$stage" | grep -E "exported|FAILED|rror"
  if [[ "${1:-}" == "--preview" ]]; then
    "$BLENDER" -b "build/$stage/scene.blend" --python-exit-code 1 --python blender/render_preview.py -- \
        "docs/figures/preview_$stage.png" --samples 32 --size 800x600 | grep -E "rendered|rror"
  fi
done
