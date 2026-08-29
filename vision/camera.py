"""Cross-platform camera discovery and non-blocking background capture.

The module keeps hardware access in one place. It scans multiple camera
indices/backends, supports environment overrides, and reconnects after USB
hot-plug or a transient camera failure without blocking FastAPI requests.
"""

from __future__ import annotations

import logging
import os
import platform
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any, TypeAlias

import cv2

from .face_detection import FaceDetector


LOGGER = logging.getLogger(__name__)
DEFAULT_CAMERA_INDICES = tuple(range(6))
DEFAULT_RECONNECT_INTERVAL_SECONDS = 5.0
CaptureFactory: TypeAlias = Callable[[int, int], Any]


@dataclass(frozen=True)
class CameraBackend:
    """An OpenCV VideoCapture backend exposed with a stable display name."""

    name: str
    api_preference: int


@dataclass(frozen=True)
class CameraScanResult:
    """Result of one index/backend probe. Every probe releases its device."""

    index: int
    backend: str
    opened: bool
    frame_read: bool
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    error: str | None = None

    @property
    def usable(self) -> bool:
        """A valid camera must both open and return a non-empty frame."""

        return self.opened and self.frame_read


@dataclass(frozen=True)
class CameraProbeResult:
    """Short-lived camera availability check that always releases the device."""

    available: bool
    index: int | None
    backend: str | None = None
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    error: str | None = None


def _safe_backend_constant(name: str) -> int:
    """Get an OpenCV backend constant while retaining a safe CAP_ANY fallback."""

    return int(getattr(cv2, name, cv2.CAP_ANY))


def _known_backends() -> dict[str, CameraBackend]:
    """Return all supported override names, even when not native to this OS."""

    return {
        "DSHOW": CameraBackend("DSHOW", _safe_backend_constant("CAP_DSHOW")),
        "MSMF": CameraBackend("MSMF", _safe_backend_constant("CAP_MSMF")),
        "ANY": CameraBackend("ANY", int(cv2.CAP_ANY)),
        "AVFOUNDATION": CameraBackend(
            "AVFOUNDATION", _safe_backend_constant("CAP_AVFOUNDATION")
        ),
        "V4L2": CameraBackend("V4L2", _safe_backend_constant("CAP_V4L2")),
    }


def platform_backend_priority(system_name: str | None = None) -> tuple[CameraBackend, ...]:
    """Return native backend priority for the current operating system."""

    system = system_name or platform.system()
    known = _known_backends()
    if system == "Windows":
        return (known["DSHOW"], known["MSMF"], known["ANY"])
    if system == "Darwin":
        return (known["AVFOUNDATION"], known["ANY"])
    return (known["V4L2"], known["ANY"])


def _parse_camera_index(value: str | int | None) -> tuple[int | None, str | None]:
    if value is None or str(value).strip().lower() in {"", "auto"}:
        return None, None
    try:
        index = int(str(value).strip())
    except ValueError:
        return None, f"CAMERA_INDEX={value!r} 無效；請使用 auto 或非負整數。"
    if index < 0:
        return None, f"CAMERA_INDEX={value!r} 無效；索引不得小於 0。"
    return index, None


def _parse_camera_backend(value: str | None) -> tuple[CameraBackend | None, str | None]:
    if value is None or value.strip().lower() in {"", "auto"}:
        return None, None
    name = value.strip().upper()
    backend = _known_backends().get(name)
    if backend is None:
        allowed = ", ".join(_known_backends())
        return None, (
            f"CAMERA_BACKEND={value!r} 無效；請使用 auto、{allowed} 其中之一。"
        )
    return backend, None


def _normalise_indices(camera_indices: Iterable[int]) -> tuple[int, ...]:
    """Return de-duplicated, non-negative camera indices while preserving order."""

    result: list[int] = []
    for raw_index in camera_indices:
        index = int(raw_index)
        if index >= 0 and index not in result:
            result.append(index)
    return tuple(result)


def build_camera_candidates(
    camera_indices: Iterable[int] = DEFAULT_CAMERA_INDICES,
    *,
    camera_index: int | None = None,
    camera_backend: CameraBackend | None = None,
) -> tuple[tuple[int, CameraBackend], ...]:
    """Build a deterministic priority list for discovery.

    Auto mode follows index 0 DSHOW/MSMF, index 1 DSHOW/MSMF, and so on on
    Windows, followed by CAP_ANY fallbacks. A manual index or backend strictly
    limits probing to make configuration errors clear.
    """

    indices = (camera_index,) if camera_index is not None else _normalise_indices(camera_indices)
    if not indices:
        return ()

    if camera_backend is not None:
        return tuple((index, camera_backend) for index in indices)

    priority = platform_backend_priority()
    primary_backends = priority[:-1]
    any_backend = priority[-1]

    candidates: list[tuple[int, CameraBackend]] = []
    for index in indices:
        for backend in primary_backends:
            candidates.append((index, backend))
    for index in indices:
        candidates.append((index, any_backend))
    return tuple(candidates)


def _release_capture(capture: Any | None) -> None:
    if capture is None:
        return
    try:
        capture.release()
    except Exception as exc:
        LOGGER.warning("釋放攝影機時發生錯誤：%s", exc)


def _capture_property(capture: Any, property_id: int) -> float | None:
    try:
        value = float(capture.get(property_id))
    except Exception:
        return None
    return value if value > 0 else None


def _default_capture_factory(index: int, backend: int) -> Any:
    return cv2.VideoCapture(index, backend)


def _probe_candidate(
    index: int,
    backend: CameraBackend,
    *,
    capture_factory: CaptureFactory = _default_capture_factory,
    retain_capture: bool = False,
    log_attempts: bool = True,
) -> tuple[CameraScanResult, Any | None]:
    """Open one camera, read one frame, and optionally retain only a valid capture."""

    capture: Any | None = None
    keep_capture = False
    if log_attempts:
        LOGGER.info("Trying camera index %s with %s...", index, backend.name)

    try:
        capture = capture_factory(index, backend.api_preference)
        if capture is None or not capture.isOpened():
            message = f"Camera index {index} with {backend.name} failed to open."
            if log_attempts:
                LOGGER.info(message)
            return (
                CameraScanResult(
                    index=index,
                    backend=backend.name,
                    opened=False,
                    frame_read=False,
                    error=message,
                ),
                None,
            )

        if log_attempts:
            LOGGER.info("Camera index %s opened with %s. Testing frame...", index, backend.name)
        success, frame = capture.read()
        if not success or frame is None or getattr(frame, "size", 0) == 0:
            message = f"Camera {index} opened with {backend.name} but no frames were received."
            if log_attempts:
                LOGGER.warning(message)
            return (
                CameraScanResult(
                    index=index,
                    backend=backend.name,
                    opened=True,
                    frame_read=False,
                    error=message,
                ),
                None,
            )

        height, width = (int(frame.shape[0]), int(frame.shape[1]))
        fps = _capture_property(capture, cv2.CAP_PROP_FPS)
        if log_attempts:
            LOGGER.info(
                "Frame received successfully from index %s with %s: %sx%s @ %s FPS.",
                index,
                backend.name,
                width,
                height,
                f"{fps:.2f}" if fps is not None else "unknown",
            )
        result = CameraScanResult(
            index=index,
            backend=backend.name,
            opened=True,
            frame_read=True,
            width=width,
            height=height,
            fps=fps,
        )
        keep_capture = retain_capture
        return result, capture if keep_capture else None
    except cv2.error as exc:
        message = f"Camera index {index} with {backend.name} OpenCV error: {exc}"
        LOGGER.warning(message)
        return (
            CameraScanResult(
                index=index,
                backend=backend.name,
                opened=False,
                frame_read=False,
                error=message,
            ),
            None,
        )
    except Exception as exc:
        message = f"Camera index {index} with {backend.name} error: {exc}"
        LOGGER.warning(message)
        return (
            CameraScanResult(
                index=index,
                backend=backend.name,
                opened=False,
                frame_read=False,
                error=message,
            ),
            None,
        )
    finally:
        if not keep_capture:
            _release_capture(capture)


def scan_cameras(
    camera_indices: Iterable[int] = DEFAULT_CAMERA_INDICES,
    *,
    camera_index: str | int | None = "auto",
    camera_backend: str | None = "auto",
    capture_factory: CaptureFactory = _default_capture_factory,
    log_attempts: bool = True,
) -> list[CameraScanResult]:
    """Probe every requested camera/backend combination and release each one."""

    selected_index, index_error = _parse_camera_index(camera_index)
    selected_backend, backend_error = _parse_camera_backend(camera_backend)
    if index_error or backend_error:
        LOGGER.error("%s", index_error or backend_error)
        return []

    results: list[CameraScanResult] = []
    for index, backend in build_camera_candidates(
        camera_indices,
        camera_index=selected_index,
        camera_backend=selected_backend,
    ):
        result, _ = _probe_candidate(
            index,
            backend,
            capture_factory=capture_factory,
            retain_capture=False,
            log_attempts=log_attempts,
        )
        results.append(result)
    return results


def _open_first_available_with_details(
    camera_indices: Iterable[int] = DEFAULT_CAMERA_INDICES,
    *,
    camera_index: str | int | None = "auto",
    camera_backend: str | None = "auto",
    capture_factory: CaptureFactory = _default_capture_factory,
) -> tuple[Any | None, CameraScanResult | None, str | None]:
    """Open the first valid camera and retain it for a caller that owns cleanup."""

    selected_index, index_error = _parse_camera_index(camera_index)
    selected_backend, backend_error = _parse_camera_backend(camera_backend)
    configuration_error = index_error or backend_error
    if configuration_error:
        return None, None, configuration_error

    errors: list[str] = []
    candidates = build_camera_candidates(
        camera_indices,
        camera_index=selected_index,
        camera_backend=selected_backend,
    )
    if not candidates:
        return None, None, "沒有可測試的 camera index。"

    for index, backend in candidates:
        result, capture = _probe_candidate(
            index,
            backend,
            capture_factory=capture_factory,
            retain_capture=True,
        )
        if result.usable and capture is not None:
            return capture, result, None
        errors.append(result.error or f"Camera index {index} with {backend.name} failed.")

    detail = "；".join(errors)
    return None, None, f"No usable camera was detected. {detail}"


def open_first_available(
    camera_indices: Iterable[int] = DEFAULT_CAMERA_INDICES,
    *,
    camera_index: str | int | None = "auto",
    camera_backend: str | None = "auto",
) -> tuple[Any | None, int | None, str | None]:
    """Compatibility wrapper returning a capture, its index, and any error."""

    capture, result, error = _open_first_available_with_details(
        camera_indices,
        camera_index=camera_index,
        camera_backend=camera_backend,
    )
    return capture, result.index if result is not None else None, error


def probe_camera(
    camera_indices: Iterable[int] = DEFAULT_CAMERA_INDICES,
    *,
    camera_index: str | int | None = "auto",
    camera_backend: str | None = "auto",
) -> CameraProbeResult:
    """Check camera availability and release it before returning."""

    capture, result, error = _open_first_available_with_details(
        camera_indices,
        camera_index=camera_index,
        camera_backend=camera_backend,
    )
    if capture is None or result is None:
        return CameraProbeResult(available=False, index=None, error=error)

    _release_capture(capture)
    return CameraProbeResult(
        available=True,
        index=result.index,
        backend=result.backend,
        width=result.width,
        height=result.height,
        fps=result.fps,
    )


class CameraManager:
    """Own exactly one camera capture in a reconnecting background thread."""

    def __init__(
        self,
        detector: FaceDetector | None = None,
        *,
        camera_indices: Iterable[int] | None = None,
        camera_index: str | int | None = None,
        camera_backend: str | None = None,
        reconnect_interval_seconds: float = DEFAULT_RECONNECT_INTERVAL_SECONDS,
        capture_factory: CaptureFactory = _default_capture_factory,
    ) -> None:
        self._detector = detector
        self._camera_indices = _normalise_indices(
            DEFAULT_CAMERA_INDICES if camera_indices is None else camera_indices
        )
        index_source: str | int | None = (
            os.getenv("CAMERA_INDEX", "auto") if camera_index is None else camera_index
        )
        backend_source = (
            os.getenv("CAMERA_BACKEND", "auto")
            if camera_backend is None
            else camera_backend
        )
        self._configured_index, index_error = _parse_camera_index(index_source)
        self._configured_backend, backend_error = _parse_camera_backend(backend_source)
        self._configuration_error = index_error or backend_error
        self._reconnect_interval_seconds = max(0.1, float(reconnect_interval_seconds))
        self._capture_factory = capture_factory

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._initialized_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._capture: Any | None = None
        self._latest_frame: Any | None = None
        self._camera_online = False
        self._camera_index: int | None = None
        self._camera_backend: str | None = None
        self._frame_width: int | None = None
        self._frame_height: int | None = None
        self._fps: float | None = None
        self._face_count = 0
        self._last_error: str | None = self._configuration_error
        self._last_frame_time: float | None = None

    def start(self) -> None:
        """Start the camera worker once; repeated calls never duplicate capture."""

        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                LOGGER.info("CameraManager is already running; skipping duplicate start.")
                return

            self._stop_event.clear()
            self._initialized_event.clear()
            self._latest_frame = None
            self._camera_online = False
            self._camera_index = None
            self._camera_backend = None
            self._frame_width = None
            self._frame_height = None
            self._fps = None
            self._face_count = 0
            self._last_error = self._configuration_error
            self._last_frame_time = None
            self._thread = threading.Thread(
                target=self._capture_loop,
                name="magic-mirror-camera",
                daemon=True,
            )
            self._thread.start()
        LOGGER.info("CameraManager background thread started.")

    def wait_until_initialized(self, timeout: float = 2.0) -> bool:
        """Wait for the first discovery attempt, not for camera availability."""

        return self._initialized_event.wait(timeout)

    def stop(self, timeout: float = 2.0) -> None:
        """Stop the worker and release any active VideoCapture safely."""

        with self._lock:
            self._stop_event.set()
            capture = self._capture
            thread = self._thread

        _release_capture(capture)

        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=timeout)

        with self._lock:
            self._capture = None
            self._camera_online = False
            self._camera_index = None
            self._camera_backend = None
            self._face_count = 0
            self._thread = None
        LOGGER.info("CameraManager stopped and camera released.")

    def get_status(self) -> dict[str, Any]:
        """Return a thread-safe, JSON-ready status for the mirror UI."""

        with self._lock:
            return {
                "camera": self._camera_online,
                "camera_index": self._camera_index,
                "camera_backend": self._camera_backend,
                "face_detected": self._face_count > 0,
                "face_count": self._face_count,
                "user": None,
                "resolution": self._resolution(),
                "fps": self._fps,
                "error": self._last_error,
            }

    def get_debug_info(self) -> dict[str, Any]:
        """Return diagnostic state without exposing image frames over the API."""

        with self._lock:
            return {
                "opencv_version": cv2.__version__,
                "camera_online": self._camera_online,
                "camera_index": self._camera_index,
                "camera_backend": self._camera_backend,
                "resolution": self._resolution(),
                "fps": self._fps,
                "last_error": self._last_error,
                "last_frame_time": self._last_frame_time,
            }

    def get_latest_frame(self) -> Any | None:
        """Return a copy of the latest raw BGR frame for local preview tools."""

        with self._lock:
            return None if self._latest_frame is None else self._latest_frame.copy()

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    def _resolution(self) -> dict[str, int | None]:
        return {"width": self._frame_width, "height": self._frame_height}

    def _mark_offline(self, error: str | None) -> None:
        with self._lock:
            self._capture = None
            self._camera_online = False
            self._camera_index = None
            self._camera_backend = None
            self._frame_width = None
            self._frame_height = None
            self._fps = None
            self._latest_frame = None
            self._face_count = 0
            self._last_error = error

    def _mark_online(self, capture: Any, result: CameraScanResult) -> None:
        with self._lock:
            self._capture = capture
            self._camera_online = True
            self._camera_index = result.index
            self._camera_backend = result.backend
            self._frame_width = result.width
            self._frame_height = result.height
            self._fps = result.fps
            self._last_error = None

    def _discover_camera(self) -> tuple[Any | None, CameraScanResult | None, str | None]:
        return _open_first_available_with_details(
            self._camera_indices,
            camera_index=self._configured_index if self._configured_index is not None else "auto",
            camera_backend=(
                self._configured_backend.name
                if self._configured_backend is not None
                else "auto"
            ),
            capture_factory=self._capture_factory,
        )

    def _capture_loop(self) -> None:
        first_attempt = True

        while not self._stop_event.is_set():
            if self._configuration_error:
                LOGGER.error("%s", self._configuration_error)
                self._mark_offline(self._configuration_error)
                if first_attempt:
                    self._initialized_event.set()
                    first_attempt = False
                self._stop_event.wait(self._reconnect_interval_seconds)
                continue

            capture, result, error = self._discover_camera()
            if capture is None or result is None:
                message = error or "No usable camera was detected."
                LOGGER.warning("%s", message)
                self._mark_offline(message)
                if first_attempt:
                    self._initialized_event.set()
                    first_attempt = False
                self._stop_event.wait(self._reconnect_interval_seconds)
                continue

            self._mark_online(capture, result)
            LOGGER.info(
                "Camera ONLINE: index %s, backend %s.", result.index, result.backend
            )
            if first_attempt:
                self._initialized_event.set()
                first_attempt = False

            read_error = self._capture_frames(capture)
            _release_capture(capture)
            if self._stop_event.is_set():
                break

            message = read_error or "Camera disconnected; reconnecting."
            LOGGER.warning("%s", message)
            self._mark_offline(message)
            self._stop_event.wait(self._reconnect_interval_seconds)

        self._mark_offline(self._last_error)
        self._initialized_event.set()
        LOGGER.info("Camera capture loop ended.")

    def _capture_frames(self, capture: Any) -> str | None:
        consecutive_failures = 0
        while not self._stop_event.is_set():
            try:
                success, frame = capture.read()
            except cv2.error as exc:
                return f"Camera read OpenCV error: {exc}"
            except Exception as exc:
                return f"Camera read error: {exc}"

            if not success or frame is None or getattr(frame, "size", 0) == 0:
                consecutive_failures += 1
                if consecutive_failures >= 3:
                    return "Camera read failed three consecutive times; reconnecting."
                self._stop_event.wait(0.05)
                continue

            consecutive_failures = 0
            faces: list[Any] = []
            if self._detector is not None:
                try:
                    faces = self._detector.detect(frame)
                except Exception as exc:
                    LOGGER.exception("Face detection failed; camera capture continues: %s", exc)

            height, width = int(frame.shape[0]), int(frame.shape[1])
            with self._lock:
                self._latest_frame = frame
                self._frame_width = width
                self._frame_height = height
                self._fps = self._fps or _capture_property(capture, cv2.CAP_PROP_FPS)
                self._face_count = len(faces)
                self._camera_online = True
                self._last_error = None
                self._last_frame_time = time.time()
        return None
