"""Standalone face-detection preview using the production CameraManager."""

from __future__ import annotations

import logging
import time

import cv2

from vision.camera import CameraManager
from vision.face_detection import FaceDetector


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
    try:
        detector = FaceDetector()
    except Exception as exc:
        LOGGER.error("FaceDetector could not initialize: %s", exc)
        return 1

    # Detection is performed below so the preview keeps its explicit boxes.
    manager = CameraManager(detector=None)
    manager.start()

    try:
        if not manager.wait_until_initialized(timeout=10.0):
            LOGGER.error("Camera initialization timed out.")
            return 1

        status = manager.get_status()
        if not status["camera"]:
            LOGGER.error("Camera unavailable: %s", status["error"])
            return 1

        LOGGER.info(
            "Camera index %s with %s. Press q to close.",
            status["camera_index"],
            status["camera_backend"],
        )
        previous_count: int | None = None
        while True:
            frame = _wait_for_frame(manager, timeout=1.0)
            if frame is None:
                latest_status = manager.get_status()
                if not latest_status["camera"]:
                    LOGGER.warning("Camera went offline: %s", latest_status["error"])
                    return 1
                continue

            annotated, face_count = detector.detect_and_annotate(frame)
            if face_count != previous_count:
                print(f"Faces detected: {face_count}")
                previous_count = face_count

            cv2.putText(
                annotated,
                f"Faces detected: {face_count}",
                (20, 35),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.8,
                (0, 255, 0),
                2,
                cv2.LINE_AA,
            )
            cv2.imshow("Magic Mirror - Face Detection Test", annotated)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                return 0
    except cv2.error as exc:
        LOGGER.error("Face detection preview OpenCV error: %s", exc)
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
