"""FastAPI application that serves both the API and the static mirror UI."""

from __future__ import annotations

import logging
import os
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, AsyncIterator, Literal

import cv2
import numpy as np
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from assistant.conversation import LocalConversationService
from backend.access import ACCESS_COOKIE_NAME, AccessCodeGate
from database.database import initialize_database
from services.market_service import MarketService
from services.news_service import NewsService
from services.weather_service import WeatherService
from vision.browser_camera import BrowserCameraManager
from vision.camera import CameraManager
from vision.face_detection import FaceDetector


LOGGER = logging.getLogger(__name__)
PROJECT_ROOT = Path(__file__).resolve().parents[1]
UI_DIRECTORY = PROJECT_ROOT / "ui"
MAX_BROWSER_FRAME_BYTES = 3 * 1024 * 1024
ACCESS_PUBLIC_PATHS = {
    "/access",
    "/api/access/status",
    "/api/access/login",
    "/api/access/logout",
    "/api/health",
    "/health",
}

load_dotenv(PROJECT_ROOT / ".env")


def _environment_flag(name: str, default: bool = True) -> bool:
    """Read a conventional boolean environment variable."""

    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() not in {"0", "false", "no", "off"}


def _camera_source(value: str | None) -> Literal["browser", "opencv"]:
    """Select browser capture by default, retaining OpenCV as an opt-in."""

    source = (value or "browser").strip().lower()
    if source == "opencv":
        return "opencv"
    if source != "browser":
        LOGGER.warning(
            "Unknown MAGIC_MIRROR_CAMERA_SOURCE=%r; using browser capture.", value
        )
    return "browser"


def _positive_integer_environment(name: str, default: int) -> int:
    """Read a positive integer setting without allowing a broken cookie lifetime."""

    value = os.getenv(name)
    if value is None:
        return default
    try:
        return max(60, int(value))
    except ValueError:
        LOGGER.warning("%s=%r is invalid; using %s.", name, value, default)
        return default


class BrowserCameraStateUpdate(BaseModel):
    """Safe, bounded browser camera lifecycle report."""

    state: Literal["requesting", "ready", "error", "stopped"]
    device_label: Annotated[str | None, Field(max_length=200)] = None
    error: Annotated[str | None, Field(max_length=500)] = None


class InteractionStateUpdate(BaseModel):
    """Explicit interaction state sent by the browser microphone/UI controls."""

    state: Literal[
        "idle",
        "aware",
        "greeting",
        "acknowledging",
        "listening",
        "thinking",
        "speaking",
        "paused",
    ]


class ConversationMessageRequest(BaseModel):
    """A text or browser-recognised voice turn for local processing."""

    text: Annotated[str, Field(min_length=1, max_length=500)]
    source: Literal["text", "voice"] = "text"


class ConversationConfirmationRequest(BaseModel):
    """Confirmation for a previewed local action."""

    action_id: Annotated[str, Field(min_length=8, max_length=64)]
    confirmed: bool


class AccessCodeLoginRequest(BaseModel):
    """An access-code submission; the code is never returned in an API response."""

    code: Annotated[str, Field(min_length=1, max_length=128)]


def create_app(
    start_camera: bool | None = None,
    *,
    camera_source: str | None = None,
    access_code: str | None = None,
    access_session_secret: str | None = None,
) -> FastAPI:
    """Create the application.

    Tests can pass start_camera=False so they never need a physical camera.
    """

    camera_enabled = (
        _environment_flag("MAGIC_MIRROR_ENABLE_CAMERA")
        if start_camera is None
        else start_camera
    )
    selected_camera_source = _camera_source(
        os.getenv("MAGIC_MIRROR_CAMERA_SOURCE")
        if camera_source is None
        else camera_source
    )
    configured_access_code = (
        os.getenv("MAGIC_MIRROR_ACCESS_CODE")
        if access_code is None
        else access_code
    )
    configured_session_secret = (
        os.getenv("MAGIC_MIRROR_ACCESS_SESSION_SECRET")
        if access_session_secret is None
        else access_session_secret
    )
    access_gate = AccessCodeGate(
        configured_access_code,
        session_secret=configured_session_secret,
        session_ttl_seconds=_positive_integer_environment(
            "MAGIC_MIRROR_ACCESS_SESSION_TTL_SECONDS", 12 * 60 * 60
        ),
    )
    access_cookie_secure = _environment_flag(
        "MAGIC_MIRROR_ACCESS_COOKIE_SECURE", default=False
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        database_path = initialize_database()
        app.state.database_path = database_path
        app.state.camera_manager = None
        app.state.camera_enabled = camera_enabled
        app.state.camera_source = selected_camera_source
        app.state.conversation_service = LocalConversationService(database_path)
        app.state.market_service = MarketService()
        app.state.weather_service = WeatherService()
        app.state.news_service = NewsService()

        manager: CameraManager | BrowserCameraManager | None = None
        if camera_enabled:
            detector: FaceDetector | None = None
            try:
                detector = FaceDetector()
            except Exception as exc:
                # Camera status can still be useful even if Haar Cascade is missing.
                LOGGER.error("FaceDetector 初始化失敗，將略過人臉偵測：%s", exc)

            manager = (
                BrowserCameraManager(detector=detector)
                if selected_camera_source == "browser"
                else CameraManager(detector=detector)
            )
            app.state.camera_manager = manager
            if selected_camera_source == "opencv":
                manager.start()
                LOGGER.info("OpenCV 攝影機初始化已交由背景執行緒處理。")
            else:
                LOGGER.info("等待瀏覽器 WebRTC 攝影機影像。")
        else:
            LOGGER.info("依設定略過攝影機初始化。")

        try:
            yield
        finally:
            if manager is not None:
                manager.stop()

    application = FastAPI(
        title="Magic Mirror Robot Assistant",
        version="0.1.0",
        lifespan=lifespan,
    )
    application.state.access_gate = access_gate
    application.state.access_cookie_secure = access_cookie_secure
    application.mount("/assets", StaticFiles(directory=UI_DIRECTORY), name="assets")

    @application.middleware("http")
    async def require_access_code(request: Request, call_next: object) -> object:
        """Keep all dashboard and API data behind the optional invitation code."""

        gate: AccessCodeGate = application.state.access_gate
        path = request.url.path
        if (
            not gate.enabled
            or path in ACCESS_PUBLIC_PATHS
            or path.startswith("/assets/")
            or gate.is_authorized(request.cookies.get(ACCESS_COOKIE_NAME))
        ):
            return await call_next(request)  # type: ignore[operator]

        if path.startswith("/api/"):
            return JSONResponse(
                status_code=401,
                content={"detail": "Access code required."},
            )
        return RedirectResponse(url="/access", status_code=303)

    def configured_access_gate() -> AccessCodeGate:
        return application.state.access_gate

    @application.get("/access", include_in_schema=False)
    def access_page():
        """Serve the access-code screen only when protection is configured."""

        if not configured_access_gate().enabled:
            return RedirectResponse(url="/", status_code=303)
        return FileResponse(UI_DIRECTORY / "access.html")

    @application.get("/api/access/status")
    def access_status(request: Request) -> dict[str, bool]:
        """Let the login screen know whether this server expects a code."""

        gate = configured_access_gate()
        return {
            "enabled": gate.enabled,
            "authorized": gate.is_authorized(request.cookies.get(ACCESS_COOKIE_NAME)),
        }

    @application.post("/api/access/login")
    def access_login(login: AccessCodeLoginRequest) -> JSONResponse:
        """Verify the invitation code and set a short-lived signed cookie."""

        gate = configured_access_gate()
        if gate.enabled and not gate.verify_code(login.code):
            raise HTTPException(status_code=401, detail="Access code is incorrect.")

        response = JSONResponse({"authorized": True})
        if gate.enabled:
            response.set_cookie(
                key=ACCESS_COOKIE_NAME,
                value=gate.issue_token(),
                max_age=gate.session_ttl_seconds,
                httponly=True,
                samesite="lax",
                secure=bool(application.state.access_cookie_secure),
                path="/",
            )
        return response

    @application.post("/api/access/logout")
    def access_logout() -> JSONResponse:
        """Clear the browser access session without retaining server-side state."""

        response = JSONResponse({"authorized": False})
        response.delete_cookie(key=ACCESS_COOKIE_NAME, path="/")
        return response

    @application.get("/", include_in_schema=False)
    def mirror_ui() -> FileResponse:
        # The HTML file chooses versioned CSS/JavaScript assets.  Do not let a
        # browser keep an older HTML shell after a dashboard layout update.
        return FileResponse(
            UI_DIRECTORY / "index.html",
            headers={"Cache-Control": "no-store, max-age=0"},
        )

    @application.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @application.get("/api/status")
    def status() -> dict[str, object]:
        manager: CameraManager | BrowserCameraManager | None = getattr(
            application.state, "camera_manager", None
        )
        if manager is not None:
            return manager.get_status()

        enabled = getattr(application.state, "camera_enabled", camera_enabled)
        source = getattr(application.state, "camera_source", selected_camera_source)
        error = None if enabled else "Camera disabled by MAGIC_MIRROR_ENABLE_CAMERA."
        return {
            "camera": False,
            "face_detected": False,
            "face_count": 0,
            "user": None,
            "camera_index": None,
            "camera_backend": None,
            "camera_source": source,
            "camera_device": None,
            "camera_state": "disabled" if not enabled else "not_initialized",
            "expression": "neutral",
            "gesture": None,
            "interaction_state": "paused" if not enabled else "idle",
            "resolution": {"width": None, "height": None},
            "fps": None,
            "error": error,
        }

    @application.get("/api/camera/debug")
    def camera_debug() -> dict[str, object]:
        manager: CameraManager | BrowserCameraManager | None = getattr(
            application.state, "camera_manager", None
        )
        if manager is not None:
            info = manager.get_debug_info()
            info.setdefault("opencv_version", cv2.__version__)
            return info

        enabled = getattr(application.state, "camera_enabled", camera_enabled)
        source = getattr(application.state, "camera_source", selected_camera_source)
        error = (
            "Camera manager is not initialized."
            if enabled
            else "Camera disabled by MAGIC_MIRROR_ENABLE_CAMERA."
        )
        return {
            "opencv_version": cv2.__version__,
            "camera_online": False,
            "camera_index": None,
            "camera_backend": None,
            "camera_source": source,
            "camera_device": None,
            "camera_state": "disabled" if not enabled else "not_initialized",
            "expression": "neutral",
            "gesture": None,
            "interaction_state": "paused" if not enabled else "idle",
            "resolution": {"width": None, "height": None},
            "fps": None,
            "last_error": error,
            "last_frame_time": None,
        }

    def browser_manager() -> BrowserCameraManager:
        manager = getattr(application.state, "camera_manager", None)
        if not isinstance(manager, BrowserCameraManager):
            raise HTTPException(
                status_code=409,
                detail="Browser camera capture is not enabled for this server.",
            )
        return manager

    def conversation_service() -> LocalConversationService:
        service = getattr(application.state, "conversation_service", None)
        if isinstance(service, LocalConversationService):
            return service

        database_path = getattr(application.state, "database_path", None)
        if database_path is None:
            database_path = initialize_database()
            application.state.database_path = database_path
        service = LocalConversationService(database_path)
        application.state.conversation_service = service
        return service

    def market_service() -> MarketService:
        """Return a lazily-created service for direct API tests too."""

        service = getattr(application.state, "market_service", None)
        if isinstance(service, MarketService):
            return service
        service = MarketService()
        application.state.market_service = service
        return service

    def weather_service() -> WeatherService:
        """Return the independent six-city weather service."""

        service = getattr(application.state, "weather_service", None)
        if isinstance(service, WeatherService):
            return service
        service = WeatherService()
        application.state.weather_service = service
        return service

    def news_service() -> NewsService:
        """Return the independent CNA RSS service."""

        service = getattr(application.state, "news_service", None)
        if isinstance(service, NewsService):
            return service
        service = NewsService()
        application.state.news_service = service
        return service

    @application.get("/api/dashboard")
    def dashboard() -> dict[str, object]:
        """Return local dashboard data; raw camera and audio are never stored."""

        return {
            **conversation_service().dashboard(),
            "weather": {
                "state": "independent_module",
                "label": "六都天氣獨立載入中",
            },
        }

    @application.get("/api/markets")
    async def markets() -> dict[str, object]:
        """Return cached latest-available market data without blocking FastAPI."""

        return await asyncio.to_thread(market_service().get_markets)

    @application.get("/api/weather")
    async def weather() -> dict[str, object]:
        """Return six-city Open-Meteo weather data with independent fallback."""

        return await asyncio.to_thread(weather_service().get_weather)

    @application.get("/api/news")
    async def news() -> dict[str, object]:
        """Return the newest CNA RSS titles for the scrolling ticker."""

        return await asyncio.to_thread(news_service().get_news)

    @application.get("/api/health")
    def api_health() -> dict[str, str]:
        """Component health without triggering live external-provider calls."""

        return {
            "server": "ok",
            "markets": market_service().health_state(),
            "weather": weather_service().health_state(),
            "news": news_service().health_state(),
            "taiex": market_service().health_state(),
            "tx_futures": market_service().health_state(),
        }

    @application.post("/api/interaction/state")
    def update_interaction_state(
        update: InteractionStateUpdate,
    ) -> dict[str, object]:
        """Synchronise explicit microphone and conversation states to the UI."""

        manager = browser_manager()
        manager.update_interaction_state(update.state)
        return manager.get_status()

    @application.post("/api/conversation/message")
    def conversation_message(
        request: ConversationMessageRequest,
    ) -> dict[str, object]:
        """Handle a text turn with local intent rules and action previews."""

        try:
            return conversation_service().respond(request.text, source=request.source)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @application.post("/api/conversation/confirm")
    def confirm_conversation_action(
        request: ConversationConfirmationRequest,
    ) -> dict[str, object]:
        """Require an explicit user decision before data is changed."""

        try:
            return conversation_service().confirm(
                request.action_id, confirmed=request.confirmed
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @application.post("/api/tasks/{task_id}/complete")
    def complete_dashboard_task(task_id: int) -> dict[str, object]:
        """Complete an existing task from its dashboard checkbox."""

        try:
            return conversation_service().mark_task_complete(task_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @application.post("/api/camera/browser-status")
    def update_browser_camera_status(
        update: BrowserCameraStateUpdate,
    ) -> dict[str, object]:
        """Receive browser permission and stream lifecycle state."""

        manager = browser_manager()
        manager.update_browser_state(
            update.state,
            device_label=update.device_label,
            error=update.error,
        )
        return manager.get_status()

    @application.post("/api/camera/frame")
    async def process_browser_camera_frame(request: Request) -> dict[str, object]:
        """Decode one browser JPEG frame and update face-detection status."""

        manager = browser_manager()
        content_type = request.headers.get("content-type", "").lower()
        if not content_type.startswith(("image/jpeg", "image/jpg")):
            raise HTTPException(
                status_code=415,
                detail="Send browser camera frames as image/jpeg.",
            )

        body = await request.body()
        if not body:
            raise HTTPException(status_code=400, detail="Camera frame is empty.")
        if len(body) > MAX_BROWSER_FRAME_BYTES:
            raise HTTPException(status_code=413, detail="Camera frame is too large.")

        encoded = np.frombuffer(body, dtype=np.uint8)
        frame = cv2.imdecode(encoded, cv2.IMREAD_COLOR)
        if frame is None or frame.size == 0:
            raise HTTPException(status_code=422, detail="Camera frame is not a valid JPEG.")

        return manager.process_frame(frame)

    return application


app = create_app()
