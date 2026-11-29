"""Run the game server: ``uv run python -m crane_backend [--host 127.0.0.1] [--port 8000]``.

Serves the WebSocket game protocol, the exported assets, and the built
frontend (``frontend/dist``) when it exists.
"""

import argparse

import uvicorn

from .server import create_app


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 only on a trusted network")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--time-scale", type=float, default=1.0, help="simulation speed factor (testing only)")
    args = ap.parse_args()
    uvicorn.run(create_app(time_scale=args.time_scale), host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
