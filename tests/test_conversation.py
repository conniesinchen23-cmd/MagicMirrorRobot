"""Tests for the explicit local conversation and task-confirmation flow."""

from pathlib import Path

from assistant.conversation import LocalConversationService
from database.database import initialize_database


def _service(tmp_path: Path) -> LocalConversationService:
    return LocalConversationService(initialize_database(tmp_path / "mirror.db"))


def test_task_is_only_created_after_explicit_confirmation(tmp_path: Path) -> None:
    service = _service(tmp_path)

    preview = service.respond("新增待辦：完成論文摘要")

    assert preview["pending_action"] is not None
    assert preview["tasks"] == []
    assert "完成論文摘要" in preview["reply"]

    confirmed = service.confirm(preview["pending_action"]["action_id"], confirmed=True)

    assert confirmed["task"] is not None
    assert confirmed["task"]["title"] == "完成論文摘要"
    assert [task["title"] for task in confirmed["tasks"]] == ["完成論文摘要"]


def test_conversation_history_is_text_only_and_task_can_be_completed(tmp_path: Path) -> None:
    service = _service(tmp_path)
    preview = service.respond("新增待辦：準備明天簡報", source="voice")
    confirmed = service.confirm(preview["pending_action"]["action_id"], confirmed=True)
    task_id = confirmed["task"]["id"]

    completed = service.mark_task_complete(task_id)
    dashboard = service.dashboard()

    assert completed["tasks"] == []
    assert dashboard["tasks"] == []
    assert [message["role"] for message in dashboard["conversations"]] == [
        "user",
        "bear",
        "bear",
        "bear",
    ]
    assert dashboard["conversations"][0]["source"] == "voice"
