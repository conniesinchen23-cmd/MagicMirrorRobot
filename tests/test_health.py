"""API health-check tests that never require camera hardware."""

import asyncio
from pathlib import Path

import cv2
import httpx
import numpy as np

from assistant.conversation import LocalConversationService
from backend.app import create_app
from database.database import initialize_database
from vision.browser_camera import BrowserCameraManager


class _MockCameraManager:
    def get_status(self) -> dict[str, object]:
        return {
            "camera": True,
            "camera_index": 2,
            "camera_backend": "MSMF",
            "face_detected": False,
            "face_count": 0,
            "user": None,
            "resolution": {"width": 1280, "height": 720},
            "fps": 30.0,
            "error": None,
        }

    def get_debug_info(self) -> dict[str, object]:
        return {
            "opencv_version": "test",
            "camera_online": True,
            "camera_index": 2,
            "camera_backend": "MSMF",
            "resolution": {"width": 1280, "height": 720},
            "fps": 30.0,
            "last_error": None,
            "last_frame_time": 1.0,
        }


def _request(
    app: object,
    method: str,
    path: str,
    **kwargs: object,
) -> httpx.Response:
    async def request() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            return await client.request(method, path, **kwargs)

    return asyncio.run(request())


def _get(app: object, path: str) -> httpx.Response:
    return _request(app, "GET", path)


def test_health_returns_ok() -> None:
    app = create_app(start_camera=False, access_code="")
    response = _get(app, "/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_api_health_reports_components_without_triggering_provider_requests() -> None:
    app = create_app(start_camera=False, access_code="")

    response = _get(app, "/api/health")

    assert response.status_code == 200
    assert response.json()["server"] == "ok"
    assert set(response.json()) == {
        "server",
        "markets",
        "weather",
        "news",
        "taiex",
        "tx_futures",
    }


def test_status_is_safe_when_camera_is_disabled() -> None:
    app = create_app(start_camera=False, access_code="")
    response = _get(app, "/api/status")

    assert response.status_code == 200
    assert response.json()["camera"] is False
    assert response.json()["user"] is None
    assert response.json()["camera_backend"] is None


def test_status_and_debug_use_mocked_camera_manager() -> None:
    app = create_app(start_camera=False, access_code="")
    app.state.camera_manager = _MockCameraManager()

    status_response = _get(app, "/api/status")
    debug_response = _get(app, "/api/camera/debug")

    assert status_response.status_code == 200
    assert status_response.json()["camera"] is True
    assert status_response.json()["camera_index"] == 2
    assert status_response.json()["camera_backend"] == "MSMF"
    assert debug_response.status_code == 200
    assert debug_response.json()["camera_online"] is True


class _BrowserFaceDetector:
    def detect(self, frame: object) -> list[tuple[int, int, int, int]]:
        return [(0, 0, 50, 50)]


def test_browser_frame_endpoint_updates_face_status() -> None:
    app = create_app(start_camera=False, access_code="")
    app.state.camera_manager = BrowserCameraManager(detector=_BrowserFaceDetector())
    frame = np.zeros((48, 64, 3), dtype=np.uint8)
    encoded_ok, encoded = cv2.imencode(".jpg", frame)
    assert encoded_ok

    response = _request(
        app,
        "POST",
        "/api/camera/frame",
        content=encoded.tobytes(),
        headers={"Content-Type": "image/jpeg"},
    )

    assert response.status_code == 200
    assert response.json()["camera"] is True
    assert response.json()["face_detected"] is True
    assert response.json()["face_count"] == 1


def test_browser_status_endpoint_records_selected_device() -> None:
    app = create_app(start_camera=False, access_code="")
    app.state.camera_manager = BrowserCameraManager()

    response = _request(
        app,
        "POST",
        "/api/camera/browser-status",
        json={"state": "ready", "device_label": "Intel(R) ARL AVStream Camera"},
    )

    assert response.status_code == 200
    assert response.json()["camera_state"] == "ready"
    assert response.json()["camera_device"] == "Intel(R) ARL AVStream Camera"


def test_browser_frame_endpoint_rejects_non_jpeg() -> None:
    app = create_app(start_camera=False, access_code="")
    app.state.camera_manager = BrowserCameraManager()

    response = _request(
        app,
        "POST",
        "/api/camera/frame",
        content=b"not a jpeg",
        headers={"Content-Type": "text/plain"},
    )

    assert response.status_code == 415


def test_dashboard_message_and_confirmation_endpoints(tmp_path: Path) -> None:
    app = create_app(start_camera=False, access_code="")
    database_path = initialize_database(tmp_path / "mirror.db")
    app.state.database_path = database_path
    app.state.conversation_service = LocalConversationService(database_path)

    dashboard = _get(app, "/api/dashboard")
    message = _request(
        app,
        "POST",
        "/api/conversation/message",
        json={"text": "新增待辦：測試互動儀表板", "source": "text"},
    )

    assert dashboard.status_code == 200
    assert dashboard.json()["weather"]["state"] == "independent_module"
    assert message.status_code == 200
    action = message.json()["pending_action"]
    assert action["title"] == "測試互動儀表板"

    confirmation = _request(
        app,
        "POST",
        "/api/conversation/confirm",
        json={"action_id": action["action_id"], "confirmed": True},
    )

    assert confirmation.status_code == 200
    assert confirmation.json()["tasks"][0]["title"] == "測試互動儀表板"
