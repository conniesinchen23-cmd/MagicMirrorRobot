"""OpenCV Haar Cascade face detection for the Phase 1 MVP.

The class deliberately exposes a small interface so it can later be replaced by
MediaPipe, YOLO, or InsightFace without changing camera or API code.
"""

from __future__ import annotations

import logging
from pathlib import Path
import shutil
import tempfile
from typing import Any, TypeAlias

import cv2


LOGGER = logging.getLogger(__name__)

FaceBox: TypeAlias = tuple[int, int, int, int]


class FaceDetector:
    """Detect one or more faces using OpenCV's bundled Haar Cascade."""

    def __init__(
        self,
        cascade_path: str | Path | None = None,
        *,
        scale_factor: float = 1.1,
        min_neighbors: int = 5,
        min_size: tuple[int, int] = (48, 48),
    ) -> None:
        default_path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
        self.cascade_path = Path(cascade_path) if cascade_path else default_path
        self.scale_factor = scale_factor
        self.min_neighbors = min_neighbors
        self.min_size = min_size

        if not self.cascade_path.is_file():
            raise FileNotFoundError(
                "找不到 OpenCV Haar Cascade 檔案："
                f"{self.cascade_path}. 請重新安裝 opencv-python。"
            )

        self.load_path = self.cascade_path
        if not str(self.cascade_path).isascii():
            # Some Windows OpenCV builds cannot read XML cascade files from a
            # Unicode path. This project's Chinese parent folder is a realistic
            # example, so proactively stage the small XML in an ASCII temp folder.
            self.load_path = self._stage_cascade_in_ascii_temp_directory()

        self._classifier = cv2.CascadeClassifier(str(self.load_path))
        if self._classifier.empty():
            # Some Windows OpenCV builds cannot read XML cascade files from a
            # Unicode path. If an ASCII-path load also fails, retry through the
            # same staging path before returning a clear initialization error.
            self.load_path = self._stage_cascade_in_ascii_temp_directory()
            self._classifier = cv2.CascadeClassifier(str(self.load_path))

        if self._classifier.empty():
            raise RuntimeError(
                f"無法載入 Haar Cascade：{self.cascade_path}. "
                "請確認 opencv-python 安裝完整。"
            )

        LOGGER.info("FaceDetector 已載入 Haar Cascade：%s", self.load_path)

    def _stage_cascade_in_ascii_temp_directory(self) -> Path:
        """Copy the cascade to an ASCII path for affected Windows OpenCV builds."""

        source_stat = self.cascade_path.stat()
        safe_directory = Path(tempfile.gettempdir()) / "MagicMirrorRobot" / "cascades"
        safe_directory.mkdir(parents=True, exist_ok=True)
        target = safe_directory / (
            f"{self.cascade_path.stem}-{source_stat.st_size}{self.cascade_path.suffix}"
        )
        try:
            if not target.is_file() or target.stat().st_size != source_stat.st_size:
                shutil.copy2(self.cascade_path, target)
        except OSError as exc:
            raise RuntimeError(
                "OpenCV 無法從 Unicode 路徑載入 Haar Cascade，且無法建立暫存副本："
                f"{exc}"
            ) from exc

        LOGGER.info("使用 ASCII 暫存 Cascade 副本以相容 OpenCV：%s", target)
        return target

    @property
    def is_ready(self) -> bool:
        """Return whether the underlying classifier loaded successfully."""

        return not self._classifier.empty()

    def detect(self, frame: Any) -> list[FaceBox]:
        """Return bounding boxes for all detected faces in a BGR frame."""

        if frame is None or getattr(frame, "size", 0) == 0:
            return []

        try:
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            detected = self._classifier.detectMultiScale(
                gray,
                scaleFactor=self.scale_factor,
                minNeighbors=self.min_neighbors,
                minSize=self.min_size,
            )
        except cv2.error as exc:
            LOGGER.warning("人臉偵測時發生 OpenCV 錯誤：%s", exc)
            return []

        return [tuple(int(value) for value in box) for box in detected]

    def count_faces(self, frame: Any) -> int:
        """Return the current number of detected faces."""

        return len(self.detect(frame))

    def annotate(
        self, frame: Any, faces: list[FaceBox] | None = None
    ) -> tuple[Any, int]:
        """Draw face bounding boxes and return the annotated frame and count."""

        if frame is None:
            return frame, 0

        boxes = self.detect(frame) if faces is None else faces
        annotated = frame.copy()

        for x, y, width, height in boxes:
            cv2.rectangle(annotated, (x, y), (x + width, y + height), (0, 255, 0), 2)
            label_y = max(25, y - 10)
            cv2.putText(
                annotated,
                "User detected",
                (x, label_y),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.65,
                (0, 255, 0),
                2,
                cv2.LINE_AA,
            )

        return annotated, len(boxes)

    def detect_and_annotate(self, frame: Any) -> tuple[Any, int]:
        """Detect faces, draw boxes, and return the annotated frame and count."""

        faces = self.detect(frame)
        return self.annotate(frame, faces)
