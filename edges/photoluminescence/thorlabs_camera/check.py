"""
Headless Thorlabs camera / SDK status check (no GUI).

Run::

    python -m thorlabs_camera.check

Or, after install::

    thorlabs-camera-check

Exit codes: 0 = SDK OK and at least one camera responding; 1 = failure
(SDK missing, no cameras, or error).
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any


def _serialize_info(info: dict[str, Any]) -> str:
    """JSON for stable, script-friendly output."""
    def default(o: Any) -> Any:
        if isinstance(o, tuple):
            return list(o)
        raise TypeError

    return json.dumps(info, indent=2, default=default)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check Thorlabs camera SDK (no GUI).")
    parser.add_argument(
        "--quiet",
        "-q",
        action="store_true",
        help="Only print errors (still uses exit code).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print device info as JSON.",
    )
    args = parser.parse_args(argv)

    from thorlabs_camera import camera_available, camera_device_info, camera_error

    if not args.quiet:
        print("thorlabs_camera SDK available:", camera_available)
        if not camera_available and camera_error:
            print("Error:", camera_error)

    info = camera_device_info()
    if args.json:
        print(_serialize_info(info))
    elif not args.quiet:
        for k in sorted(info.keys()):
            print(f"  {k}: {info[k]!r}")

    err = info.get("error")
    connected = bool(info.get("connected"))

    if not camera_available:
        if not args.quiet:
            print("\nResult: SDK not loaded.", file=sys.stderr)
        return 1
    if err and not connected:
        if not args.quiet:
            print(f"\nResult: {err}", file=sys.stderr)
        return 1
    if not connected:
        if not args.quiet:
            print("\nResult: camera not connected.", file=sys.stderr)
        return 1

    if not args.quiet:
        print("\nResult: OK (camera reachable).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


