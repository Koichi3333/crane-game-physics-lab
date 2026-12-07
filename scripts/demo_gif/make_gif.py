"""Turn replay.mjs screenshots into a looping GIF at the simulation's own speed.

    uv run python scripts/demo_gif/make_gif.py FRAMES_DIR OUT.gif [--width 960] [--skip 13]
"""

from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image

FRAME_MS = 80  # record.py stores one frame per 80 ms of simulation


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("frames")
    ap.add_argument("out")
    ap.add_argument("--width", type=int, default=960)
    ap.add_argument("--skip", type=int, default=13, help="idle frames to drop from the start")
    ap.add_argument("--hold-ms", type=int, default=1500, help="pause on the last frame before looping")
    a = ap.parse_args()
    paths = sorted(Path(a.frames).glob("f*.png"))[a.skip:]
    frames = [Image.open(p).convert("RGB") for p in paths]
    h = round(frames[0].height * a.width / frames[0].width)
    frames = [f.resize((a.width, h), Image.LANCZOS) for f in frames]
    # one shared palette (no flicker) from the start, the middle and the end of the play
    ref = Image.new("RGB", (a.width, h * 3))
    for k, f in enumerate((frames[len(frames) // 5], frames[len(frames) * 3 // 5], frames[-30])):
        ref.paste(f, (0, h * k))
    palette = ref.quantize(colors=255, method=Image.Quantize.MEDIANCUT)
    q = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in frames]
    durations = [FRAME_MS] * len(q)
    durations[-1] = a.hold_ms
    q[0].save(a.out, save_all=True, append_images=q[1:], duration=durations, loop=0, optimize=True, disposal=1)
    print(f"{a.out}: {len(q)} frames, {Path(a.out).stat().st_size / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
