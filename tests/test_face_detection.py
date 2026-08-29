"""Unit test for the Haar Cascade detector only; it does not open a camera."""

from vision.face_detection import FaceDetector


def test_face_detector_initializes() -> None:
    detector = FaceDetector()

    assert detector.is_ready is True
    assert detector.cascade_path.is_file()
