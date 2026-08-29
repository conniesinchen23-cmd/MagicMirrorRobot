"""Tests for browser-provided camera frames; no physical camera is opened."""

import numpy as np

from vision.browser_camera import BrowserCameraManager


class _FaceDetector:
    def detect(self, frame: object) -> list[tuple[int, int, int, int]]:
        return [(10, 12, 48, 48)]


def test_browser_camera_frame_updates_camera_and_face_status() -> None:
    manager = BrowserCameraManager(detector=_FaceDetector())
    manager.update_browser_state("ready", device_label="Intel Camera")

    status = manager.process_frame(np.zeros((240, 320, 3), dtype=np.uint8))

    assert status["camera"] is True
    assert status["camera_source"] == "browser"
    assert status["camera_backend"] == "WEBRTC"
    assert status["camera_device"] == "Intel Camera"
    assert status["face_detected"] is True
    assert status["face_count"] == 1
    assert status["resolution"] == {"width": 320, "height": 240}


def test_browser_camera_reports_permission_error() -> None:
    manager = BrowserCameraManager()
    manager.update_browser_state("error", error="Permission denied")

    status = manager.get_status()

    assert status["camera"] is False
    assert status["camera_state"] == "error"
    assert status["error"] == "Permission denied"
