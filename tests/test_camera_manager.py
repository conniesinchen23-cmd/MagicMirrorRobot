"""CameraManager tests using fakes only; no physical camera is opened."""

from __future__ import annotations

import time

import cv2
import numpy as np

from vision.camera import CameraManager, scan_cameras


class FakeCapture:
    def __init__(self) -> None:
        self.released = False

    def isOpened(self) -> bool:
        return not self.released

    def read(self):
        time.sleep(0.002)
        return True, np.zeros((480, 640, 3), dtype=np.uint8)

    def get(self, property_id: int) -> float:
        return 30.0 if property_id == cv2.CAP_PROP_FPS else 0.0

    def release(self) -> None:
        self.released = True


def test_camera_manager_initializes_without_physical_camera() -> None:
    manager = CameraManager(camera_indices=(), reconnect_interval_seconds=0.01)
    manager.start()
    try:
        assert manager.wait_until_initialized(timeout=0.5)
        status = manager.get_status()
        assert status["camera"] is False
        assert status["camera_index"] is None
    finally:
        manager.stop()


def test_camera_manager_exposes_frame_and_releases_fake_capture() -> None:
    captures: list[FakeCapture] = []

    def factory(index: int, backend: int) -> FakeCapture:
        del index, backend
        capture = FakeCapture()
        captures.append(capture)
        return capture

    manager = CameraManager(
        camera_indices=(2,),
        camera_index=2,
        camera_backend="ANY",
        reconnect_interval_seconds=0.01,
        capture_factory=factory,
    )
    manager.start()
    try:
        assert manager.wait_until_initialized(timeout=0.5)
        deadline = time.monotonic() + 0.5
        while manager.get_latest_frame() is None and time.monotonic() < deadline:
            time.sleep(0.01)

        status = manager.get_status()
        assert status["camera"] is True
        assert status["camera_index"] == 2
        assert status["camera_backend"] == "ANY"
        assert status["resolution"] == {"width": 640, "height": 480}
        assert manager.get_latest_frame() is not None
    finally:
        manager.stop()

    assert captures
    assert all(capture.released for capture in captures)


def test_scanner_releases_every_test_capture() -> None:
    captures: list[FakeCapture] = []

    def factory(index: int, backend: int) -> FakeCapture:
        del index, backend
        capture = FakeCapture()
        captures.append(capture)
        return capture

    results = scan_cameras((0,), capture_factory=factory, log_attempts=False)

    assert results
    assert all(result.usable for result in results)
    assert all(capture.released for capture in captures)
