"""Small, explicit SQLite queries for the interactive Magic Mirror MVP."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any


def list_open_tasks(database_path: str | Path, *, limit: int = 5) -> list[dict[str, Any]]:
    """Return the nearest open tasks in a JSON-ready form."""

    with _connect(database_path) as connection:
        rows = connection.execute(
            """
            SELECT id, title, due_at, completed
            FROM tasks
            WHERE completed = 0
            ORDER BY due_at IS NULL, due_at ASC, id DESC
            LIMIT ?
            """,
            (_safe_limit(limit),),
        ).fetchall()
    return [_task_row(row) for row in rows]


def create_task(
    database_path: str | Path,
    *,
    title: str,
    due_at: str | None = None,
) -> dict[str, Any]:
    """Create a confirmed task and return the inserted record."""

    cleaned_title = " ".join(title.split())[:160]
    if not cleaned_title:
        raise ValueError("Task title cannot be empty.")

    with _connect(database_path) as connection:
        cursor = connection.execute(
            "INSERT INTO tasks (title, due_at) VALUES (?, ?)",
            (cleaned_title, due_at),
        )
        row = connection.execute(
            "SELECT id, title, due_at, completed FROM tasks WHERE id = ?",
            (cursor.lastrowid,),
        ).fetchone()

    if row is None:  # Defensive: a successful insert must be readable.
        raise RuntimeError("Created task could not be read back.")
    return _task_row(row)


def complete_task(database_path: str | Path, task_id: int) -> bool:
    """Mark a task complete. Return whether a pending task was changed."""

    with _connect(database_path) as connection:
        cursor = connection.execute(
            "UPDATE tasks SET completed = 1 WHERE id = ? AND completed = 0",
            (task_id,),
        )
    return cursor.rowcount == 1


def record_conversation(
    database_path: str | Path,
    *,
    role: str,
    content: str,
    source: str = "text",
) -> dict[str, Any]:
    """Persist a text-only conversation turn; camera and audio are never stored."""

    if role not in {"user", "bear", "system"}:
        raise ValueError("Conversation role is invalid.")
    cleaned_content = " ".join(content.split())[:500]
    if not cleaned_content:
        raise ValueError("Conversation content cannot be empty.")
    cleaned_source = " ".join(source.split())[:40] or "text"

    with _connect(database_path) as connection:
        cursor = connection.execute(
            """
            INSERT INTO conversation_messages (role, content, source)
            VALUES (?, ?, ?)
            """,
            (role, cleaned_content, cleaned_source),
        )
        row = connection.execute(
            """
            SELECT id, role, content, source, created_at
            FROM conversation_messages
            WHERE id = ?
            """,
            (cursor.lastrowid,),
        ).fetchone()

    if row is None:
        raise RuntimeError("Created conversation record could not be read back.")
    return _conversation_row(row)


def list_recent_conversations(
    database_path: str | Path, *, limit: int = 6
) -> list[dict[str, Any]]:
    """Return recent text-only turns in chronological display order."""

    with _connect(database_path) as connection:
        rows = connection.execute(
            """
            SELECT id, role, content, source, created_at
            FROM conversation_messages
            ORDER BY id DESC
            LIMIT ?
            """,
            (_safe_limit(limit),),
        ).fetchall()
    return [_conversation_row(row) for row in reversed(rows)]


def _connect(database_path: str | Path) -> sqlite3.Connection:
    connection = sqlite3.connect(Path(database_path))
    connection.row_factory = sqlite3.Row
    return connection


def _safe_limit(value: int) -> int:
    return max(1, min(int(value), 50))


def _task_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "title": str(row["title"]),
        "due_at": row["due_at"],
        "completed": bool(row["completed"]),
    }


def _conversation_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "role": str(row["role"]),
        "content": str(row["content"]),
        "source": str(row["source"]),
        "created_at": str(row["created_at"]),
    }
