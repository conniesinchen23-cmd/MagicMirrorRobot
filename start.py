"""Friendly startup command that validates the MVP before serving it."""

from __future__ import annotations

import importlib
import logging
import os
import socket
import sys
import threading
import webbrowser

from main import configure_logging, get_server_settings, run_server


LOGGER = logging.getLogger("magic_mirror.start")


def _dependencies_available() -> bool:
    missing: list[str] = []
    for module in ("fastapi", "uvicorn", "cv2", "dotenv"):
        try:
            importlib.import_module(module)
        except ImportError:
            missing.append(module)

    if missing:
        LOGGER.error(
            "缺少必要套件：%s。請使用目前虛擬環境執行 pip install -r requirements.txt。",
            ", ".join(missing),
        )
        return False
    return True


def _port_is_available(host: str, port: int) -> bool:
    """Check a local bind before Uvicorn starts, with no lasting socket effects."""

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((host, port))
        return True
    except OSError:
        return False


def _open_browser(url: str) -> None:
    try:
        if webbrowser.open(url):
            LOGGER.info("已嘗試在預設瀏覽器開啟 %s", url)
        else:
            LOGGER.warning("無法自動開啟瀏覽器，請手動前往 %s", url)
    except Exception as exc:
        LOGGER.warning("無法自動開啟瀏覽器，請手動前往 %s：%s", url, exc)


def main() -> int:
    configure_logging()

    if sys.version_info < (3, 11):
        LOGGER.error("需要 Python 3.11 以上；目前版本為 %s。", sys.version.split()[0])
        return 1
    LOGGER.info("Python version：%s", sys.version.split()[0])

    if not _dependencies_available():
        return 1

    import cv2

    LOGGER.info("OpenCV version：%s", cv2.__version__)
    camera_source = os.getenv("MAGIC_MIRROR_CAMERA_SOURCE", "browser").strip().lower()
    if camera_source == "browser":
        LOGGER.info("Camera source：browser WebRTC。啟動後將由 Chrome 請求相機權限。")
    else:
        from vision.camera import probe_camera

        probe = probe_camera()
        if probe.available:
            LOGGER.info(
                "Camera online（index %s, backend %s, %sx%s, FPS %s）。測試完成後已釋放裝置。",
                probe.index,
                probe.backend,
                probe.width,
                probe.height,
                probe.fps if probe.fps is not None else "unknown",
            )
        else:
            LOGGER.warning(
                "Camera offline。UI 與 API 仍會啟動；原因：%s",
                probe.error,
            )

    host, port = get_server_settings()
    url = f"http://{host}:{port}"
    if not _port_is_available(host, port):
        LOGGER.error(
            "無法啟動：%s 已被其他程式占用。請結束該程式，或設定 MAGIC_MIRROR_PORT。",
            url,
        )
        return 1

    # The background timer lets Uvicorn bind before the browser navigates.
    threading.Timer(1.2, _open_browser, args=(url,)).start()
    return run_server(host=host, port=port)


if __name__ == "__main__":
    raise SystemExit(main())
