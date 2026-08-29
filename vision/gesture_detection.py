"""Lightweight, privacy-preserving facial expression and gesture heuristics.

This MVP recognises only visible interaction signals (smile, nod, shake) to
drive the mascot. It does not infer a person's emotional state or identity.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
import shutil
import tempfile
import time
from typing import Any

import cv2

from .face_detection import FaceBox


@dataclass(frozen=True)
class GestureObservation:
    """One best-effort visual interaction observation."""

    expression: str = "neutral"
    gesture: str | None = None


class FaceGestureTracker:
    """Detect non-identifying interaction cues from face boxes over time."""

    def __init__(
        self,
        *,
        time_source: Callable[[], float] = time.monotonic,
        gesture_cooldown_seconds: float = 2.2,
    ) -> None:
        self._time_source = time_source
        self._gesture_cooldown_seconds = max(0.5, gesture_cooldown_seconds)
        self._positions: deque[tuple[float, float, float]] = deque(maxlen=12)
        self._last_gesture_time = float("-inf")
        self._smile_classifier = self._load_smile_classifier()

    def analyze(
        self, frame: Any, faces: Sequence[FaceBox]
    ) -> GestureObservation:
        """Return a smile/nod/shake event without retaining image data."""

        if frame is None or getattr(frame, "size", 0) == 0 or not faces:
            self._positions.clear()
            return GestureObservation()

        x, y, width, height = max(faces, key=lambda box: box[2] * box[3])
        frame_height, frame_width = int(frame.shape[0]), int(frame.shape[1])
        now = self._time_source()
        center_x = (x + width / 2) / max(frame_width, 1)
        center_y = (y + height / 2) / max(frame_height, 1)
        self._positions.append((now, center_x, center_y))

        expression = "smile" if self._has_smile(frame, (x, y, width, height)) else "neutral"
        gesture = self._detect_gesture(now)
        return GestureObservation(expression=expression, gesture=gesture)

    def _has_smile(self, frame: Any, face: FaceBox) -> bool:
        if self._smile_classifier is None:
            return False

        x, y, width, height = face
        try:
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            lower_face = gray[
                y + int(height * 0.42) : y + height,
                x : x + width,
            ]
            if lower_face.size == 0:
                return False
            smiles = self._smile_classifier.detectMultiScale(
                lower_face,
                scaleFactor=1.7,
                minNeighbors=18,
                minSize=(max(20, width // 5), max(12, height // 12)),
            )
            return len(smiles) > 0
        except cv2.error:
            return False

    def _detect_gesture(self, now: float) -> str | None:
        if now - self._last_gesture_time < self._gesture_cooldown_seconds:
            return None

        window = [point for point in self._positions if now - point[0] <= 2.8]
        if len(window) < 5:
            return None

        x_values = [point[1] for point in window]
        y_values = [point[2] for point in window]
        if _has_reversal(x_values) and max(x_values) - min(x_values) >= 0.11:
            self._last_gesture_time = now
            return "shake"
        if _has_reversal(y_values) and max(y_values) - min(y_values) >= 0.10:
            self._last_gesture_time = now
            return "nod"
        return None

    @staticmethod
    def _load_smile_classifier() -> Any | None:
        cascade_path = Path(cv2.data.haarcascades) / "haarcascade_smile.xml"
        if not cascade_path.is_file():
            return None
        load_path = cascade_path
        if not str(cascade_path).isascii():
            # Windows OpenCV builds can fail to open XML cascades through this
            # project's Unicode directory path. Stage this optional detector
            # in the same ASCII temp area used by the face detector.
            try:
                safe_directory = Path(tempfile.gettempdir()) / "MagicMirrorRobot" / "cascades"
                safe_directory.mkdir(parents=True, exist_ok=True)
                target = safe_directory / f"{cascade_path.stem}-{cascade_path.stat().st_size}{cascade_path.suffix}"
                if not target.is_file() or target.stat().st_size != cascade_path.stat().st_size:
                    shutil.copy2(cascade_path, target)
                load_path = target
            except OSError:
                return None
        classifier = cv2.CascadeClassifier(str(load_path))
        return None if classifier.empty() else classifier


def _has_reversal(values: Sequence[float], *, minimum_delta: float = 0.018) -> bool:
    """Identify an intentional left-right or up-down direction reversal."""

    directions: list[int] = []
    for previous, current in zip(values, values[1:]):
        delta = current - previous
        if abs(delta) < minimum_delta:
            continue
        direction = 1 if delta > 0 else -1
        if not directions or directions[-1] != direction:
            directions.append(direction)
    return len(directions) >= 3
