"""Computer-vision components for Magic Mirror Robot."""

from .camera import CameraManager, CameraScanResult, probe_camera, scan_cameras
from .face_detection import FaceDetector
from .gesture_detection import FaceGestureTracker, GestureObservation

__all__ = [
    "CameraManager",
    "CameraScanResult",
    "FaceDetector",
    "FaceGestureTracker",
    "GestureObservation",
    "probe_camera",
    "scan_cameras",
]
