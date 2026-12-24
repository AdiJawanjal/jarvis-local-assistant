"""SQLite-backed conversation history, user preferences, search cache, and audit log."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Any

from core.logger import get_logger

logger = get_logger("memory")

DEFAULT_PREFERENCES: dict[str, Any] = {
    "assistant_name": "Jarvis",
    "home_city": "Bengaluru",
    "preferred_browser": "default",
    "voice": "en-GB-RyanNeural",
    "custom_app_shortcuts": {
        "code": "code",
        "vs code": "code",
        "vscode": "code",
        "notepad": "notepad.exe",
        "calc": "calc.exe",
        "calculator": "calc.exe",
        "terminal": "wt.exe",
        "explorer": "explorer.exe",
    },
    "custom_voice_commands": {
        "work mode": "Open VS Code and open https://github.com",
        "morning brief": "Check the weather in my home city and search top news headlines today",
    },
}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class MemoryStore:
    """Thread-safe local SQLite memory with JSON preferences mirror."""

    def __init__(self, db_path: Path, preferences_json_path: Path | None = None) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.preferences_json_path = preferences_json_path
        self._lock = Lock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()
        self._seed_defaults()

    def _init_schema(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            cur.executescript(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    metadata TEXT DEFAULT '{}',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS preferences (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS search_cache (
                    position INTEGER PRIMARY KEY,
                    title TEXT NOT NULL,
                    url TEXT NOT NULL,
                    snippet TEXT DEFAULT '',
                    query TEXT DEFAULT '',
                    cached_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS command_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source TEXT NOT NULL,
                    command TEXT NOT NULL,
                    tool_name TEXT,
                    arguments TEXT,
                    result TEXT,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    def _seed_defaults(self) -> None:
        """Seed default preferences and merge any values from preferences.json."""
        existing = self.get_all_preferences()
        changed = False
        for key, value in DEFAULT_PREFERENCES.items():
            if key not in existing:
                self._set_pref_unlocked(key, value)
                changed = True

        if self.preferences_json_path and self.preferences_json_path.exists():
            try:
                loaded = json.loads(self.preferences_json_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    for key, value in loaded.items():
                        if key not in existing:
                            self._set_pref_unlocked(key, value)
                            changed = True
            except Exception as exc:
                logger.warning("Failed reading preferences.json: %s", exc)

        if changed:
            self._export_preferences_json()

    # ------------------------------------------------------------------
    # Conversation history
    # ------------------------------------------------------------------
    def add_message(
        self, role: str, content: str, metadata: dict[str, Any] | None = None
    ) -> None:
        meta_json = json.dumps(metadata or {}, ensure_ascii=False)
        with self._lock:
            self._conn.execute(
                "INSERT INTO messages (role, content, metadata, created_at) VALUES (?, ?, ?, ?)",
                (role, content, meta_json, _utc_now_iso()),
            )
            self._conn.commit()

    def get_recent_messages(self, limit: int = 24) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT role, content, metadata, created_at
                FROM messages
                ORDER BY id DESC
                LIMIT ?
                """,
                (max(1, limit),),
            ).fetchall()
        rows.reverse()
        result: list[dict[str, Any]] = []
        for row in rows:
            try:
                meta = json.loads(row["metadata"] or "{}")
            except json.JSONDecodeError:
                meta = {}
            result.append(
                {
                    "role": row["role"],
                    "content": row["content"],
                    "metadata": meta,
                    "created_at": row["created_at"],
                }
            )
        return result

    def clear_history(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM messages")
            self._conn.commit()
        logger.info("Conversation history cleared.")

    # ------------------------------------------------------------------
    # Preferences
    # ------------------------------------------------------------------
    def _set_pref_unlocked(self, key: str, value: Any) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO preferences (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
                """,
                (key, json.dumps(value, ensure_ascii=False), _utc_now_iso()),
            )
            self._conn.commit()

    def set_preference(self, key: str, value: Any) -> None:
        self._set_pref_unlocked(key, value)
        self._export_preferences_json()
        logger.info("Preference updated: %s", key)

    def get_preference(self, key: str, default: Any = None) -> Any:
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM preferences WHERE key = ?", (key,)
            ).fetchone()
        if row is None:
            return default
        try:
            return json.loads(row["value"])
        except json.JSONDecodeError:
            return row["value"]

    def get_all_preferences(self) -> dict[str, Any]:
        with self._lock:
            rows = self._conn.execute("SELECT key, value FROM preferences").fetchall()
        prefs: dict[str, Any] = {}
        for row in rows:
            try:
                prefs[row["key"]] = json.loads(row["value"])
            except json.JSONDecodeError:
                prefs[row["key"]] = row["value"]
        return prefs

    def add_app_shortcut(self, alias: str, target: str) -> None:
        shortcuts = self.get_preference("custom_app_shortcuts", {})
        if not isinstance(shortcuts, dict):
            shortcuts = {}
        shortcuts[alias.strip().lower()] = target.strip()
        self.set_preference("custom_app_shortcuts", shortcuts)

    def add_custom_command(self, trigger: str, instruction: str) -> None:
        commands = self.get_preference("custom_voice_commands", {})
        if not isinstance(commands, dict):
            commands = {}
        commands[trigger.strip().lower()] = instruction.strip()
        self.set_preference("custom_voice_commands", commands)

    def resolve_custom_command(self, user_text: str) -> str | None:
        commands = self.get_preference("custom_voice_commands", {})
        if not isinstance(commands, dict):
            return None
        normalized = user_text.strip().lower().rstrip(".!?")
        return commands.get(normalized)

    def _export_preferences_json(self) -> None:
        if not self.preferences_json_path:
            return
        try:
            self.preferences_json_path.parent.mkdir(parents=True, exist_ok=True)
            prefs = self.get_all_preferences()
            self.preferences_json_path.write_text(
                json.dumps(prefs, indent=2, ensure_ascii=False), encoding="utf-8"
            )
        except Exception as exc:
            logger.warning("Failed exporting preferences.json: %s", exc)

    # ------------------------------------------------------------------
    # Search results cache (for "open the first link", etc.)
    # ------------------------------------------------------------------
    def cache_search_results(self, query: str, results: list[dict[str, Any]]) -> None:
        now = _utc_now_iso()
        with self._lock:
            self._conn.execute("DELETE FROM search_cache")
            for idx, item in enumerate(results, start=1):
                self._conn.execute(
                    """
                    INSERT INTO search_cache (position, title, url, snippet, query, cached_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        idx,
                        str(item.get("title", "")),
                        str(item.get("url", "")),
                        str(item.get("snippet", "")),
                        query,
                        now,
                    ),
                )
            self._conn.commit()

    def get_search_result(self, position: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT position, title, url, snippet, query FROM search_cache WHERE position = ?",
                (position,),
            ).fetchone()
        return dict(row) if row else None

    def get_all_search_results(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT position, title, url, snippet, query FROM search_cache ORDER BY position ASC"
            ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Audit log
    # ------------------------------------------------------------------
    def log_command(
        self,
        source: str,
        command: str,
        status: str = "ok",
        tool_name: str | None = None,
        arguments: dict[str, Any] | None = None,
        result: str | None = None,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO command_log (source, command, tool_name, arguments, result, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    source,
                    command[:1000],
                    tool_name,
                    json.dumps(arguments, ensure_ascii=False)[:1000] if arguments else None,
                    (result or "")[:2000],
                    status,
                    _utc_now_iso(),
                ),
            )
            self._conn.commit()

    def get_recent_command_logs(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT source, command, tool_name, arguments, result, status, created_at
                FROM command_log
                ORDER BY id DESC
                LIMIT ?
                """,
                (max(1, limit),),
            ).fetchall()
        return [dict(r) for r in rows]

    def close(self) -> None:
        with self._lock:
            self._conn.close()
