"""Scan camera indices 0-5 across the native OpenCV backends.

Run on Windows:
    .venv\\Scripts\\python.exe scripts\\camera_scan.py
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from vision.camera import DEFAULT_CAMERA_INDICES, CameraScanResult, scan_cameras


def _print_result(result: CameraScanResult) -> None:
    outcome = "SUCCESS" if result.usable else "FAILED"
    print(f"Index {result.index} | {result.backend} | {outcome}")
    if result.usable:
        print(f"Resolution: {result.width}x{result.height}")
        fps = f"{result.fps:.2f}" if result.fps is not None else "unknown"
        print(f"FPS: {fps}")
    elif result.error:
        print(f"Reason: {result.error}")
    print()


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")
    print("Camera Scan")
    print("-" * 32)

    results = scan_cameras(DEFAULT_CAMERA_INDICES)
    for result in results:
        _print_result(result)

    recommended = next((result for result in results if result.usable), None)
    if recommended is None:
        print("No usable camera was detected.")
        return 1

    print("Recommended Camera:")
    print(f"Index: {recommended.index}")
    print(f"Backend: {recommended.backend}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
