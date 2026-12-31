"""SQLite persistence for conversations, settings, activity, notes and reminders."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ..config import Settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY, title TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS turns (
    id INTEGER PRIMARY KEY,
    conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    source TEXT NOT NULL, user_text TEXT NOT NULL, assistant_text TEXT NOT NULL,
    messages TEXT NOT NULL, created REAL NOT NULL);
CREATE INDEX IF NOT EXISTS turns_conversation ON turns(conversation_id, id);
CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY, tool TEXT NOT NULL, title TEXT NOT NULL, detail TEXT NOT NULL,
    status TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY, body TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS reminders (
    id INTEGER PRIMARY KEY, body TEXT NOT NULL, due REAL NOT NULL, fired REAL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS memories (id INTEGER PRIMARY KEY, fact TEXT NOT NULL UNIQUE, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS file_journal (id INTEGER PRIMARY KEY, moves TEXT NOT NULL, created REAL NOT NULL);
"""


class Store:
    def __init__(self, path: Path | str):
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA foreign_keys=ON")
            self._db.executescript(SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _run(self, sql: str, args: tuple = ()) -> int:
        with self._lock:
            cursor = self._db.execute(sql, args)
            return cursor.lastrowid if sql.lstrip()[:6].upper() == "INSERT" else cursor.rowcount

    def _all(self, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(row) for row in self._db.execute(sql, args)]

    # Settings ---------------------------------------------------------------
    def load_settings(self) -> Settings:
        values = {}
        for row in self._all("SELECT key, value FROM settings"):
            if row["key"] in Settings.model_fields:
                values[row["key"]] = json.loads(row["value"])
        while True:
            try:
                return Settings(**values)
            except ValidationError as error:
                # A setting saved by another version is dropped instead of blocking startup.
                bad = {str(item["loc"][0]) for item in error.errors() if item["loc"]}
                if not bad & values.keys():
                    return Settings()
                values = {k: v for k, v in values.items() if k not in bad}

    def save_settings(self, changes: dict[str, Any]) -> Settings:
        merged = Settings(**{**self.load_settings().model_dump(), **changes})
        for key in changes:
            self._run(
                "INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, json.dumps(getattr(merged, key)))
            )
        return merged

    # Conversations ----------------------------------------------------------
    def create_conversation(self, title: str) -> int:
        now = time.time()
        return self._run(
            "INSERT INTO conversations (title, created, updated) VALUES (?, ?, ?)", (title[:80], now, now)
        )

    def add_turn(self, conversation_id: int, source: str, user: str, assistant: str, messages: list) -> int:
        now = time.time()
        with self._lock:
            turn = self._run(
                "INSERT INTO turns (conversation_id, source, user_text, assistant_text, messages, created)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (conversation_id, source, user, assistant, json.dumps(messages), now),
            )
            self._run("UPDATE conversations SET updated = ? WHERE id = ?", (now, conversation_id))
        return turn

    def conversations(self, limit: int = 50) -> list[dict]:
        return self._all(
            "SELECT c.id, c.title, c.updated, COUNT(t.id) AS turns FROM conversations c"
            " LEFT JOIN turns t ON t.conversation_id = c.id GROUP BY c.id ORDER BY c.updated DESC LIMIT ?",
            (limit,),
        )

    def turns(self, conversation_id: int, limit: int = 200) -> list[dict]:
        rows = self._all(
            "SELECT id, source, user_text, assistant_text, messages, created FROM turns"
            " WHERE conversation_id = ? ORDER BY id DESC LIMIT ?",
            (conversation_id, limit),
        )
        for row in rows:
            row["messages"] = json.loads(row["messages"])
        return rows[::-1]

    def delete_conversation(self, conversation_id: int) -> bool:
        return self._run("DELETE FROM conversations WHERE id = ?", (conversation_id,)) > 0

    def recent_commands(self, limit: int = 20) -> list[dict]:
        return self._all(
            "SELECT id, user_text AS text, source, created FROM turns ORDER BY id DESC LIMIT ?", (limit,)
        )

    # Activity ---------------------------------------------------------------
    def log_activity(self, tool: str, title: str, detail: str, status: str) -> dict:
        now = time.time()
        row_id = self._run(
            "INSERT INTO activity (tool, title, detail, status, created) VALUES (?, ?, ?, ?, ?)",
            (tool, title[:200], detail[:500], status, now),
        )
        return {"id": row_id, "tool": tool, "title": title[:200], "detail": detail[:500], "status": status,
                "created": now}

    def activity(self, limit: int = 100) -> list[dict]:
        return self._all("SELECT * FROM activity ORDER BY id DESC LIMIT ?", (limit,))

    def clear_activity(self) -> None:
        self._run("DELETE FROM activity")

    # Notes ------------------------------------------------------------------
    def add_note(self, body: str) -> int:
        now = time.time()
        return self._run("INSERT INTO notes (body, created, updated) VALUES (?, ?, ?)", (body, now, now))

    def update_note(self, note_id: int, body: str) -> bool:
        return self._run("UPDATE notes SET body = ?, updated = ? WHERE id = ?", (body, time.time(), note_id)) > 0

    def notes(self, query: str = "", limit: int = 100) -> list[dict]:
        return self._all(
            "SELECT * FROM notes WHERE instr(lower(body), lower(?)) > 0 OR ? = '' ORDER BY updated DESC LIMIT ?",
            (query, query, limit),
        )

    def delete_note(self, note_id: int) -> bool:
        return self._run("DELETE FROM notes WHERE id = ?", (note_id,)) > 0

    # Reminders --------------------------------------------------------------
    def add_reminder(self, body: str, due: float) -> int:
        return self._run(
            "INSERT INTO reminders (body, due, created) VALUES (?, ?, ?)", (body, due, time.time())
        )

    def reminders(self, include_fired: bool = False) -> list[dict]:
        where = "" if include_fired else "WHERE fired IS NULL"
        return self._all(f"SELECT * FROM reminders {where} ORDER BY due LIMIT 200")

    def due_reminders(self) -> list[dict]:
        return self._all("SELECT * FROM reminders WHERE fired IS NULL AND due <= ? ORDER BY due", (time.time(),))

    def mark_fired(self, reminder_id: int) -> None:
        self._run("UPDATE reminders SET fired = ? WHERE id = ?", (time.time(), reminder_id))

    def delete_reminder(self, reminder_id: int) -> bool:
        return self._run("DELETE FROM reminders WHERE id = ?", (reminder_id,)) > 0

    # Long-term memory -------------------------------------------------------
    def remember(self, fact: str) -> None:
        self._run("INSERT OR IGNORE INTO memories (fact, created) VALUES (?, ?)", (fact, time.time()))

    def memories(self) -> list[dict]:
        return self._all("SELECT * FROM memories ORDER BY id DESC LIMIT 100")

    def forget(self, memory_id: int) -> bool:
        return self._run("DELETE FROM memories WHERE id = ?", (memory_id,)) > 0

    # Undo journal -----------------------------------------------------------
    def journal_moves(self, moves: list[tuple[str, str]]) -> None:
        self._run("INSERT INTO file_journal (moves, created) VALUES (?, ?)", (json.dumps(moves), time.time()))

    def last_moves(self) -> tuple[int, list[tuple[str, str]]] | None:
        rows = self._all("SELECT * FROM file_journal ORDER BY id DESC LIMIT 1")
        return (rows[0]["id"], [tuple(m) for m in json.loads(rows[0]["moves"])]) if rows else None

    def drop_moves(self, entry_id: int) -> None:
        self._run("DELETE FROM file_journal WHERE id = ?", (entry_id,))
