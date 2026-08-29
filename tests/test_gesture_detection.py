"""Unit tests for non-identifying interaction-motion helpers."""

from vision.gesture_detection import _has_reversal


def test_reversal_requires_visible_change_in_direction() -> None:
    assert _has_reversal([0.32, 0.42, 0.31, 0.45, 0.33])
    assert not _has_reversal([0.32, 0.36, 0.41, 0.46, 0.5])


def test_reversal_ignores_tiny_sensor_jitter() -> None:
    assert not _has_reversal([0.4, 0.408, 0.401, 0.409, 0.402])
