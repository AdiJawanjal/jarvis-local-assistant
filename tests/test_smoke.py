"""Basic smoke tests for Jarvis configuration, memory, confirmation, and tool registry."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import Settings, load_settings
from core.confirmation import ConfirmationManager, parse_spoken_confirmation
from core.memory import MemoryStore
from core.text_to_speech import clean_text_for_speech
from tools import build_default_registry


class JarvisSmokeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        tmp_path = Path(self._tmp.name)
        self.settings = Settings(
            base_dir=tmp_path,
            data_dir=tmp_path / "data",
            logs_dir=tmp_path / "logs",
            temp_audio_dir=tmp_path / "temp_audio",
            db_path=tmp_path / "data" / "jarvis.db",
            preferences_json_path=tmp_path / "data" / "preferences.json",
            notes_dir=tmp_path / "notes",
            screenshots_dir=tmp_path / "screenshots",
        )
        self.settings.ensure_dirs()
        self.memory = MemoryStore(self.settings.db_path, self.settings.preferences_json_path)
        self.confirmation = ConfirmationManager(timeout_seconds=5)
        self.registry = build_default_registry(self.settings, self.memory, self.confirmation)

    def tearDown(self) -> None:
        self.memory.close()
        self._tmp.cleanup()

    def test_settings_loader(self) -> None:
        import os
        from unittest.mock import patch

        with patch.dict(
            os.environ,
            {
                "NOTES_DIR": str(self.settings.notes_dir),
                "SCREENSHOTS_DIR": str(self.settings.screenshots_dir),
            },
        ):
            s = load_settings()
        self.assertIn(s.llm_provider, {"openai", "gemini", "ollama"})
        self.assertTrue(s.logs_dir.exists())

    def test_memory_history_and_preferences(self) -> None:
        self.memory.add_message("user", "Hello Jarvis")
        self.memory.add_message("assistant", "Hello!")
        msgs = self.memory.get_recent_messages(limit=5)
        self.assertEqual(len(msgs), 2)
        self.assertEqual(msgs[0]["content"], "Hello Jarvis")

        self.memory.set_preference("home_city", "Mumbai")
        self.assertEqual(self.memory.get_preference("home_city"), "Mumbai")
        self.assertTrue(self.settings.preferences_json_path.exists())

        self.memory.add_custom_command("focus mode", "Open VS Code")
        self.assertEqual(self.memory.resolve_custom_command("Focus Mode!"), "Open VS Code")

    def test_search_cache(self) -> None:
        self.memory.cache_search_results(
            "laptops",
            [{"title": "Best Laptop 1", "url": "https://example.com/1", "snippet": "Great"}],
        )
        first = self.memory.get_search_result(1)
        self.assertIsNotNone(first)
        self.assertEqual(first["url"], "https://example.com/1")

    def test_confirmation_parsing_and_gate(self) -> None:
        self.assertTrue(parse_spoken_confirmation("Yes, go ahead"))
        self.assertFalse(parse_spoken_confirmation("cancel"))
        self.assertIsNone(parse_spoken_confirmation("what time is it"))

        result_holder: list[bool] = []

        def worker() -> None:
            result_holder.append(
                self.confirmation.request_confirmation("delete_file", "Delete test.txt?")
            )

        t = threading.Thread(target=worker)
        t.start()
        deadline = time.monotonic() + 2.0
        while not self.confirmation.has_pending and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(self.confirmation.has_pending)
        handled, decision = self.confirmation.try_resolve_text("yes")
        t.join(timeout=2)
        self.assertTrue(handled)
        self.assertTrue(decision)
        self.assertEqual(result_holder, [True])

    def test_registry_and_note_tool(self) -> None:
        names = set(self.registry.names())
        for expected in {
            "open_app",
            "close_app",
            "open_website",
            "open_search_result",
            "set_volume",
            "set_brightness",
            "media_control",
            "lock_screen",
            "take_screenshot",
            "get_system_status",
            "power_control",
            "web_search",
            "read_webpage",
            "get_weather",
            "wiki_lookup",
            "search_files",
            "open_folder",
            "create_note",
            "list_notes",
            "delete_file",
            "save_preference",
        }:
            self.assertIn(expected, names)

        raw = self.registry.execute(
            "create_note", {"title": "Smoke Test", "content": "Hello from Jarvis"}
        )
        data = json.loads(raw)
        self.assertTrue(data["ok"])
        self.assertTrue(Path(data["path"]).exists())

    def test_clean_text_for_speech(self) -> None:
        cleaned = clean_text_for_speech("Check **this** [link](https://example.com) and `code`.")
        self.assertNotIn("**", cleaned)
        self.assertNotIn("https://", cleaned)
        self.assertIn("link", cleaned)


if __name__ == "__main__":
    unittest.main()
