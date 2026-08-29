"""Standalone CameraManager preview test. Press q to close."""

from __future__ import annotations

import logging
import time

import cv2

from vision.camera import CameraManager


LOGGER = logging.getLogger(__name__)


def _wait_for_frame(manager: CameraManager, timeout: float = 3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        frame = manager.get_latest_frame()
        if frame is not None:
            return frame
        if not manager.is_running:
            return None
        time.sleep(0.03)
    return None


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")
    manager = CameraManager()
    manager.start()

    try:
        if not manager.wait_until_initialized(timeout=10.0):
            LOGGER.error("Camera initialization timed out.")
            return 1

        status = manager.get_status()
        if not status["camera"]:
            LOGGER.error("Camera unavailable: %s", status["error"])
            return 1

        resolution = status["resolution"]
        LOGGER.info("Camera index: %s", status["camera_index"])
        LOGGER.info("Backend: %s", status["camera_backend"])
        LOGGER.info(
            "Resolution: %sx%s",
            resolution["width"],
            resolution["height"],
        )
        LOGGER.info("FPS: %s", status["fps"] if status["fps"] is not None else "unknown")
        LOGGER.info("Camera preview started. Press q to close.")

        while True:
            frame = _wait_for_frame(manager, timeout=1.0)
            if frame is None:
                latest_status = manager.get_status()
                if not latest_status["camera"]:
                    LOGGER.warning("Camera went offline: %s", latest_status["error"])
                    return 1
                continue

            cv2.imshow("Magic Mirror - Camera Test", frame)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                return 0
    except cv2.error as exc:
        LOGGER.error("Unable to show camera preview: %s", exc)
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        manager.stop()
        try:
            cv2.destroyAllWindows()
        except cv2.error:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
