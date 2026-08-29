"""Run the Magic Mirror FastAPI backend."""

from __future__ import annotations

import logging
import os
import platform
import sys

import cv2
import uvicorn

from backend.app import app


LOGGER = logging.getLogger("magic_mirror")


def configure_logging() -> None:
    """Configure readable console logging once for command-line entry points."""

    logging.basicConfig(
        level=os.getenv("MAGIC_MIRROR_LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    )


def get_server_settings() -> tuple[str, int]:
    """Return the configurable local host and port."""

    host = os.getenv("MAGIC_MIRROR_HOST", "127.0.0.1")
    raw_port = os.getenv("MAGIC_MIRROR_PORT", "8000")
    try:
        port = int(raw_port)
    except ValueError:
        LOGGER.warning("MAGIC_MIRROR_PORT=%r 不合法，改用 8000。", raw_port)
        port = 8000
    return host, port


def run_server(*, host: str | None = None, port: int | None = None) -> int:
    """Run Uvicorn and return a useful process exit code."""

    configure_logging()
    selected_host, selected_port = get_server_settings()
    host = host or selected_host
    port = port or selected_port
    url = f"http://{host}:{port}"

    LOGGER.info("Python version：%s", sys.version.split()[0])
    LOGGER.info("Operating system：%s", platform.platform())
    LOGGER.info("OpenCV version：%s", cv2.__version__)
    LOGGER.info("Magic Mirror Robot Assistant started")
    LOGGER.info(
        "Dashboard data sources enabled: Yahoo Finance/yfinance, TAIFEX OpenAPI fallback for TX, Open-Meteo, CNA RSS."
    )
    LOGGER.info("Dashboard data sources use no frontend API keys.")
    LOGGER.info("Open：%s", url)

    try:
        uvicorn.run(app, host=host, port=port, log_level="info")
    except KeyboardInterrupt:
        LOGGER.info("收到 KeyboardInterrupt，正在關閉 Magic Mirror Robot Assistant。")
        return 0
    except OSError as exc:
        LOGGER.error("無法啟動後端（可能是連接埠 %s 已被占用）：%s", port, exc)
        return 1
    except SystemExit as exc:
        code = int(exc.code) if isinstance(exc.code, int) else 1
        if code:
            LOGGER.error("後端無法啟動。請確認連接埠 %s 是否已被占用。", port)
        return code

    return 0


if __name__ == "__main__":
    raise SystemExit(run_server())
