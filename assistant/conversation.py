"""A transparent local conversation layer for the dashboard MVP.

It deliberately does not impersonate an external LLM. It handles a small set
of useful local intents, asks before mutating data, and records text-only
conversation summaries in SQLite.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
import re
import threading
from typing import Any
from uuid import uuid4

from database.repository import (
    complete_task,
    create_task,
    list_open_tasks,
    list_recent_conversations,
    record_conversation,
)


@dataclass(frozen=True)
class PendingAction:
    """A reversible action preview that needs an explicit user confirmation."""

    action_id: str
    action_type: str
    title: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


class LocalConversationService:
    """Local intent handling for greeting, task preview, and status questions."""

    def __init__(self, database_path: str | Path) -> None:
        self._database_path = Path(database_path)
        self._pending_actions: dict[str, PendingAction] = {}
        self._lock = threading.RLock()

    def dashboard(self) -> dict[str, list[dict[str, Any]]]:
        """Return only the text data needed by the dashboard widgets."""

        return {
            "tasks": list_open_tasks(self._database_path),
            "conversations": list_recent_conversations(self._database_path),
        }

    def respond(self, text: str, *, source: str = "text") -> dict[str, Any]:
        """Record a user turn and return a concise, non-fabricated response."""

        message = _clean_text(text, maximum_length=500)
        if not message:
            raise ValueError("Message cannot be empty.")

        record_conversation(
            self._database_path, role="user", content=message, source=source
        )
        task_title = _task_candidate(message)
        pending_action: PendingAction | None = None

        if task_title:
            pending_action = PendingAction(
                action_id=uuid4().hex,
                action_type="create_task",
                title=task_title,
            )
            with self._lock:
                self._pending_actions[pending_action.action_id] = pending_action
            reply = f"我可以幫你新增「{task_title}」。要加入待辦嗎？"
        elif _contains_any(message, ("現在幾點", "時間", "幾點")):
            reply = f"現在時間是 {datetime.now().strftime('%H:%M')}。"
        elif _contains_any(message, ("待辦", "任務", "行程")):
            tasks = list_open_tasks(self._database_path, limit=3)
            if tasks:
                reply = "目前待辦有：" + "、".join(task["title"] for task in tasks) + "。"
            else:
                reply = "目前沒有待辦。你可以說「新增待辦：完成報告」。"
        elif _contains_any(message, ("你好", "嗨", "哈囉", "hello")):
            reply = "你好！我是你的熊熊魔鏡。你可以用語音或文字新增待辦。"
        else:
            reply = (
                f"我收到「{message}」。目前是本機對話模式；"
                "你可以說「新增待辦：完成報告」或詢問目前待辦。"
            )

        record_conversation(
            self._database_path, role="bear", content=reply, source="local"
        )
        return {
            "reply": reply,
            "pending_action": (
                pending_action.to_dict() if pending_action is not None else None
            ),
            **self.dashboard(),
        }

    def confirm(self, action_id: str, *, confirmed: bool) -> dict[str, Any]:
        """Apply or discard a pending local action after an explicit choice."""

        with self._lock:
            action = self._pending_actions.pop(action_id, None)
        if action is None:
            raise KeyError("Pending action was not found or has already been handled.")

        task: dict[str, Any] | None = None
        if confirmed and action.action_type == "create_task":
            task = create_task(self._database_path, title=action.title)
            reply = f"已新增待辦「{action.title}」。"
        else:
            reply = "好的，這個動作沒有執行。"

        record_conversation(
            self._database_path, role="bear", content=reply, source="local"
        )
        return {"reply": reply, "task": task, **self.dashboard()}

    def mark_task_complete(self, task_id: int) -> dict[str, Any]:
        """Complete an existing task from the dashboard checklist."""

        if not complete_task(self._database_path, task_id):
            raise KeyError("Task was not found or is already complete.")
        reply = "待辦已完成，做得好！"
        record_conversation(
            self._database_path, role="bear", content=reply, source="local"
        )
        return {"reply": reply, **self.dashboard()}


def _task_candidate(message: str) -> str | None:
    """Extract a human-readable task title only from explicit creation intents."""

    creation_markers = ("新增", "建立", "加入", "記下", "提醒我", "幫我記")
    if not _contains_any(message, creation_markers):
        return None

    candidate = message
    candidate = re.sub(r"^(請|幫我|可以|麻煩你|熊熊)?", "", candidate)
    candidate = re.sub(r"(新增|建立|加入|記下|提醒我|幫我記)", "", candidate, count=1)
    candidate = re.sub(r"^(一個)?(待辦|任務|提醒|行程)[:：\s]*", "", candidate)
    candidate = candidate.strip(" ：:，,。！？!?\t")
    if len(candidate) < 2:
        return None
    return candidate[:160]


def _contains_any(text: str, candidates: tuple[str, ...]) -> bool:
    normalized = text.lower()
    return any(candidate.lower() in normalized for candidate in candidates)


def _clean_text(value: str, *, maximum_length: int) -> str:
    return " ".join(value.split())[:maximum_length]
