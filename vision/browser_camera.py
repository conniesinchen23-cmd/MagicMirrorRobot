"""Browser-fed camera state and server-side face detection.

Modern Windows cameras can be available to Chromium/WebRTC while refusing
OpenCV's legacy numeric ``VideoCapture`` interfaces. This manager accepts a
JPEG frame captured by the browser, keeps only transient in-memory state, and
uses the existing :class:`FaceDetector` on the decoded BGR frame.
"""

from __future__ import annotations

import threading
import time
from typing import Any

from .face_detection import FaceDetector
from .gesture_detection import FaceGestureTracker


DEFAULT_FRAME_STALE_AFTER_SECONDS = 5.0


class BrowserCameraManager:
    """Track browser camera frames without opening a native ``VideoCapture``.

    Frames are processed in memory only. They are neither written to disk nor
    returned through the API, which keeps the mirror's privacy boundary simple.
    """

    def __init__(
        self,
        detector: FaceDetector | None = None,
        *,
        gesture_tracker: FaceGestureTracker | None = None,
        stale_after_seconds: float = DEFAULT_FRAME_STALE_AFTER_SECONDS,
    ) -> None:
        self._detector = detector
        self._gesture_tracker = gesture_tracker or FaceGestureTracker()
        self._stale_after_seconds = max(1.0, float(stale_after_seconds))
        self._lock = threading.RLock()
        self._camera_device: str | None = None
        self._camera_state = "waiting_for_permission"
        self._last_error: str | None = None
        self._last_frame_time: float | None = None
        self._last_frame_monotonic: float | None = None
        self._frame_width: int | None = None
        self._frame_height: int | None = None
        self._fps: float | None = None
        self._face_count = 0
        self._expression = "neutral"
        self._gesture: str | None = None
        self._gesture_expires_at = 0.0
        self._interaction_state = "idle"

    def update_browser_state(
        self,
        state: str,
        *,
        device_label: str | None = None,
        error: str | None = None,
    ) -> None:
        """Record client-side permission, lifecycle, or capture errors."""

        with self._lock:
            cleaned_label = _clean_text(device_label, maximum_length=200)
            if cleaned_label:
                self._camera_device = cleaned_label

            if state == "error":
                self._camera_state = "error"
                self._last_error = (
                    _clean_text(error, maximum_length=500)
                    or "Browser camera access failed."
                )
                self._face_count = 0
                self._expression = "neutral"
                self._gesture = None
                self._interaction_state = "paused"
            elif state == "stopped":
                self._camera_state = "stopped"
                self._face_count = 0
                self._expression = "neutral"
                self._gesture = None
                self._interaction_state = "idle"
            elif state in {"ready", "requesting"}:
                self._camera_state = state
                self._last_error = None

    def update_interaction_state(self, state: str) -> None:
        """Accept an explicit browser interaction state such as listening."""

        allowed_states = {
            "idle",
            "aware",
            "greeting",
            "acknowledging",
            "listening",
            "thinking",
            "speaking",
            "paused",
        }
        if state not in allowed_states:
            raise ValueError(f"Unsupported interaction state: {state}")
        with self._lock:
            self._interaction_state = state

    def process_frame(self, frame: Any) -> dict[str, object]:
        """Run face detection for one browser frame and update live status."""

        if frame is None or getattr(frame, "size", 0) == 0:
            raise ValueError("Browser frame is empty.")

        faces: list[Any] = []
        detector_error: str | None = None
        if self._detector is not None:
            try:
                faces = self._detector.detect(frame)
            except Exception as exc:  # Keep a live camera usable if detection fails.
                detector_error = f"Face detection failed: {exc}"

        observation = self._gesture_tracker.analyze(frame, faces)
        face_count = len(faces)

        now_monotonic = time.monotonic()
        height, width = int(frame.shape[0]), int(frame.shape[1])
        with self._lock:
            if self._last_frame_monotonic is not None:
                elapsed = now_monotonic - self._last_frame_monotonic
                if elapsed > 0:
                    self._fps = round(1.0 / elapsed, 2)
            self._last_frame_monotonic = now_monotonic
            self._last_frame_time = time.time()
            self._frame_width = width
            self._frame_height = height
            self._face_count = face_count
            self._expression = observation.expression if face_count else "neutral"
            if observation.gesture:
                self._gesture = observation.gesture
                self._gesture_expires_at = now_monotonic + 2.0
            elif now_monotonic >= self._gesture_expires_at:
                self._gesture = None

            if self._interaction_state not in {"listening", "thinking", "speaking", "paused"}:
                self._interaction_state = self._derive_interaction_state(
                    face_count=face_count,
                    expression=self._expression,
                    gesture=self._gesture,
                )
            self._camera_state = "streaming"
            self._last_error = detector_error

        return self.get_status()

    def get_status(self) -> dict[str, object]:
        """Return a JSON-ready status, treating a stale stream as offline."""

        with self._lock:
            online = self._is_online_locked()
            error = self._status_error_locked(online)
            gesture = self._gesture if time.monotonic() < self._gesture_expires_at else None
            return {
                "camera": online,
                "camera_index": None,
                "camera_backend": "WEBRTC",
                "camera_source": "browser",
                "camera_device": self._camera_device,
                "camera_state": self._camera_state,
                "face_detected": online and self._face_count > 0,
                "face_count": self._face_count if online else 0,
                "expression": self._expression if online else "neutral",
                "gesture": gesture if online else None,
                "interaction_state": self._interaction_state,
                "user": None,
                "resolution": {
                    "width": self._frame_width,
                    "height": self._frame_height,
                },
                "fps": self._fps,
                "error": error,
            }

    def get_debug_info(self) -> dict[str, object]:
        """Return diagnostics without exposing captured images."""

        with self._lock:
            online = self._is_online_locked()
            gesture = self._gesture if time.monotonic() < self._gesture_expires_at else None
            return {
                "camera_online": online,
                "camera_source": "browser",
                "camera_backend": "WEBRTC",
                "camera_device": self._camera_device,
                "camera_state": self._camera_state,
                "expression": self._expression if online else "neutral",
                "gesture": gesture if online else None,
                "interaction_state": self._interaction_state,
                "camera_index": None,
                "resolution": {
                    "width": self._frame_width,
                    "height": self._frame_height,
                },
                "fps": self._fps,
                "last_error": self._status_error_locked(online),
                "last_frame_time": self._last_frame_time,
            }

    def stop(self) -> None:
        """Clear the active UI state during application shutdown."""

        self.update_browser_state("stopped")

    def _is_online_locked(self) -> bool:
        if self._last_frame_monotonic is None:
            return False
        return time.monotonic() - self._last_frame_monotonic <= self._stale_after_seconds

    def _status_error_locked(self, online: bool) -> str | None:
        if self._last_error:
            return self._last_error
        if self._camera_state == "streaming" and not online:
            return "Browser camera stream timed out; refresh the mirror page to reconnect."
        return None

    @staticmethod
    def _derive_interaction_state(
        *, face_count: int, expression: str, gesture: str | None
    ) -> str:
        if not face_count:
            return "idle"
        if gesture:
            return "acknowledging"
        if expression == "smile":
            return "greeting"
        return "aware"


def _clean_text(value: str | None, *, maximum_length: int) -> str | None:
    """Normalize untrusted browser-provided text for diagnostic fields."""

    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.split())[:maximum_length]
    return cleaned or None
