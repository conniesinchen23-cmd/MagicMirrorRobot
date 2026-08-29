"""Tests for the optional shared-link access-code boundary."""

import asyncio
from pathlib import Path

import httpx

from assistant.conversation import LocalConversationService
from backend.access import AccessCodeGate
from backend.app import create_app
from database.database import initialize_database


def test_access_gate_signs_and_expires_short_lived_tokens() -> None:
    clock = [10_000.0]
    gate = AccessCodeGate(
        "share-forest-owl",
        session_secret="session-secret-for-tests",
        session_ttl_seconds=60,
        time_source=lambda: clock[0],
    )

    assert gate.verify_code("share-forest-owl")
    assert not gate.verify_code("wrong-code")
    token = gate.issue_token()
    assert gate.is_authorized(token)
    assert not gate.is_authorized(f"{token}x")

    clock[0] += 61
    assert not gate.is_authorized(token)


def test_access_code_protects_dashboard_until_browser_logs_in(tmp_path: Path) -> None:
    app = create_app(
        start_camera=False,
        access_code="share-forest-owl",
        access_session_secret="session-secret-for-tests",
    )
    database_path = initialize_database(tmp_path / "mirror.db")
    app.state.database_path = database_path
    app.state.conversation_service = LocalConversationService(database_path)

    async def verify_flow() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
            follow_redirects=False,
        ) as client:
            assert (await client.get("/")).status_code == 303
            assert (await client.get("/api/dashboard")).status_code == 401
            assert (await client.get("/health")).status_code == 200

            rejected = await client.post(
                "/api/access/login", json={"code": "wrong-code"}
            )
            assert rejected.status_code == 401

            accepted = await client.post(
                "/api/access/login", json={"code": "share-forest-owl"}
            )
            assert accepted.status_code == 200
            assert "httponly" in accepted.headers["set-cookie"].lower()
            assert (await client.get("/api/dashboard")).status_code == 200
            assert (await client.get("/")).status_code == 200

            logged_out = await client.post("/api/access/logout")
            assert logged_out.status_code == 200
            assert (await client.get("/api/dashboard")).status_code == 401

    asyncio.run(verify_flow())
