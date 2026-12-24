"""Entry point for Jarvis AI Desktop Assistant.

Wires together configuration, logging, SQLite memory, confirmation gate,
tool registry, multi-provider LLM agent, voice pipeline, global hotkey,
system tray icon, and floating PyQt6 overlay.
"""

from __future__ import annotations

import sys
import threading

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QApplication

from config import Settings, load_settings
from core.confirmation import ConfirmationManager
from core.hotkey import HotkeyListener
from core.llm_agent import LLMAgent
from core.logger import get_logger, setup_logging
from core.memory import MemoryStore
from core.speech_to_text import SpeechToText
from core.text_to_speech import TextToSpeech
from core.wake_word import WakeWordListener
from tools import build_default_registry
from ui.dialogs import LogViewerDialog, SettingsDialog
from ui.overlay import JarvisOverlay
from ui.tray import JarvisTray


class JarvisController(QObject):
    """Thread-safe coordinator bridging background voice/agent threads with the Qt UI."""

    state_changed = pyqtSignal(str, str)  # (state, detail)
    message_added = pyqtSignal(str, str)  # (role, text)
    confirmation_requested = pyqtSignal(str, str, str)  # (req_id, action, description)
    confirmation_resolved = pyqtSignal()

    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self.settings = settings
        self.logger = get_logger("controller")

        # Core services
        self.memory = MemoryStore(settings.db_path, settings.preferences_json_path)
        self.confirmation = ConfirmationManager(timeout_seconds=settings.confirmation_timeout_seconds)
        self.registry = build_default_registry(settings, self.memory, self.confirmation)
        self.agent = LLMAgent(settings, self.memory, self.registry)
        self.stt = SpeechToText(settings, memory=self.memory)
        self.tts = TextToSpeech(settings)

        self._busy_lock = threading.Lock()
        self._cancel_listen_event = threading.Event()
        self._log_dialog: LogViewerDialog | None = None

        assistant_name = str(self.memory.get_preference("assistant_name", settings.assistant_name))

        # UI
        self.overlay = JarvisOverlay(
            assistant_name=assistant_name,
            model_label=settings.active_model_label,
            always_on_top=settings.overlay_always_on_top,
            opacity=settings.overlay_opacity,
            hotkey_hint=settings.push_to_talk_hotkey,
        )
        self.tray = JarvisTray(assistant_name=assistant_name, parent=self)

        # Voice listeners
        self.wake_word = WakeWordListener(
            settings, on_wake=self._on_wake_word, memory=self.memory
        )
        self.hotkey = HotkeyListener(
            hotkey=settings.push_to_talk_hotkey,
            callback=self._on_hotkey,
            enabled=settings.enable_hotkey,
        )

        # Wire confirmation callbacks -> Qt signals
        self.confirmation.set_handlers(
            on_request=lambda rid, act, desc: self.confirmation_requested.emit(rid, act, desc),
            on_resolved=lambda _rid, _approved: self.confirmation_resolved.emit(),
        )

        self._connect_signals()

    def _connect_signals(self) -> None:
        self.state_changed.connect(self.overlay.set_state)
        self.message_added.connect(self.overlay.add_message)
        self.confirmation_requested.connect(self.overlay.show_confirmation)
        self.confirmation_resolved.connect(self.overlay.hide_confirmation)

        self.overlay.text_submitted.connect(self.handle_text_command)
        self.overlay.mic_clicked.connect(self.handle_mic_trigger)
        self.overlay.tts_toggled.connect(self._set_tts_enabled)
        self.overlay.confirmation_responded.connect(self._on_ui_confirmation)
        self.overlay.open_logs_requested.connect(self.open_logs)
        self.overlay.open_settings_requested.connect(self.open_settings)
        self.overlay.hide_requested.connect(self.overlay.hide)

        self.tray.toggle_overlay_requested.connect(self.toggle_overlay)
        self.tray.listen_requested.connect(self.handle_mic_trigger)
        self.tray.mute_toggled.connect(self._set_tts_enabled)
        self.tray.open_logs_requested.connect(self.open_logs)
        self.tray.open_settings_requested.connect(self.open_settings)
        self.tray.clear_history_requested.connect(self.clear_history)
        self.tray.quit_requested.connect(self.shutdown)

    def start(self) -> None:
        self.tray.show()
        if not self.settings.start_hidden_in_tray:
            self.overlay.show()
        else:
            self.tray.notify(
                self.settings.assistant_name,
                f"Running in background. Press {self.settings.push_to_talk_hotkey.upper()} anytime.",
            )

        self.hotkey.start()
        self.wake_word.start()
        threading.Thread(target=self.tts._ensure_mixer, daemon=True).start()

        ok, msg = self.settings.validate_llm()
        if not ok:
            self.message_added.emit("assistant", f"Setup note: {msg}")
            self.state_changed.emit("error", "LLM API key missing — edit .env")
        self.logger.info("Jarvis started (%s).", self.settings.active_model_label)

    def toggle_overlay(self) -> None:
        if self.overlay.isVisible():
            self.overlay.hide()
        else:
            self.overlay.show()
            self.overlay.raise_()
            self.overlay.activateWindow()

    def _set_tts_enabled(self, enabled: bool) -> None:
        self.tts.set_enabled(enabled)
        muted = not enabled
        self.overlay.set_tts_muted(muted)
        self.tray.set_muted(muted)
        self.logger.info("Voice output %s.", "enabled" if enabled else "muted")

    def _on_ui_confirmation(self, approved: bool, request_id: str) -> None:
        self.confirmation.resolve(approved, request_id or None)

    def _on_wake_word(self, label: str) -> None:
        self.logger.info("Wake word trigger: %s", label)
        self.handle_mic_trigger(from_wake=True)

    def _on_hotkey(self) -> None:
        self.logger.info("Push-to-talk hotkey triggered.")
        self.handle_mic_trigger(from_wake=False)

    def handle_text_command(self, text: str) -> None:
        self.message_added.emit("user", text)

        # Allow typed confirmation ("yes"/"cancel") while a destructive action awaits approval
        handled, decision = self.confirmation.try_resolve_text(text)
        if handled:
            note = "Confirmed — proceeding." if decision else "Action cancelled."
            self.message_added.emit("assistant", note)
            return

        threading.Thread(
            target=self._process_command_worker,
            args=(text, "text"),
            daemon=True,
        ).start()

    def handle_mic_trigger(self, from_wake: bool = False) -> None:
        # Pressing mic while Jarvis is speaking interrupts playback immediately
        if self.tts.is_speaking:
            self.tts.stop()
            if not from_wake:
                return

        if not self._busy_lock.acquire(blocking=False):
            # If awaiting confirmation, allow speaking yes/no!
            if self.confirmation.has_pending:
                threading.Thread(
                    target=self._listen_for_confirmation_worker,
                    daemon=True,
                ).start()
            else:
                self.logger.debug("Controller busy; ignoring mic trigger.")
            return

        threading.Thread(
            target=self._voice_turn_worker,
            args=(from_wake,),
            daemon=True,
        ).start()

    def _listen_for_confirmation_worker(self) -> None:
        self.wake_word.pause()
        self.state_changed.emit("listening", "Say 'yes' to approve or 'cancel'...")
        transcript, err = self.stt.listen_and_transcribe()
        if err:
            self.logger.warning("Confirmation mic error: %s", err)
            return
        if transcript:
            self.message_added.emit("user", transcript)
            handled, decision = self.confirmation.try_resolve_text(transcript)
            if handled:
                self.message_added.emit(
                    "assistant",
                    "Confirmed — proceeding." if decision else "Cancelled.",
                )

    def _voice_turn_worker(self, from_wake: bool = False) -> None:
        import time

        def _show_level(rms: float) -> None:
            bars = "▁▂▃▄▅▆▇█"
            lvl = min(len(bars) - 1, int(rms * 220))
            meter = bars[: lvl + 1].ljust(5, "·")
            self.state_changed.emit("listening", f"Listening... {meter}")

        try:
            self.wake_word.pause()
            self._cancel_listen_event.clear()
            self.state_changed.emit("listening", "Speak now...")
            t0 = time.monotonic()
            transcript, err = self.stt.listen_and_transcribe(
                stop_event=self._cancel_listen_event,
                skip_calib=from_wake,
                on_level=_show_level,
            )
            self.logger.info("Voice turn STT phase: %.2fs", time.monotonic() - t0)
            if err:
                self.message_added.emit("assistant", err)
                self.state_changed.emit("error", err)
                return
            if not transcript:
                self.state_changed.emit(
                    "idle", "Didn't catch clear words — try speaking closer or check ⚙ Mic."
                )
                return

            self.message_added.emit("user", transcript)
            self._run_agent_and_speak(transcript, source="voice")
        finally:
            self.wake_word.resume()
            self._busy_lock.release()

    def _process_command_worker(self, text: str, source: str) -> None:
        if not self._busy_lock.acquire(blocking=False):
            self.message_added.emit("assistant", "Still working on your previous request...")
            return
        try:
            self.wake_word.pause()
            self._run_agent_and_speak(text, source=source)
        finally:
            self.wake_word.resume()
            self._busy_lock.release()

    def _run_agent_and_speak(self, text: str, source: str) -> None:
        import time

        self.state_changed.emit("thinking", "Thinking...")
        t0 = time.monotonic()
        reply = self.agent.run(
            text,
            source=source,
            on_status=lambda s: self.state_changed.emit("thinking", s),
        )
        self.logger.info("LLM reply phase: %.2fs", time.monotonic() - t0)
        self.message_added.emit("assistant", reply)

        if self.tts.enabled:
            voice = str(self.memory.get_preference("voice", self.settings.edge_tts_voice))
            self.state_changed.emit("speaking", "Speaking...")
            self.tts.speak(reply, voice=voice)

        self.state_changed.emit("idle", "")

    def open_logs(self) -> None:
        if self._log_dialog is None or not self._log_dialog.isVisible():
            self._log_dialog = LogViewerDialog(self.settings.logs_dir, parent=self.overlay)
        self._log_dialog.show()
        self._log_dialog.raise_()
        self._log_dialog.activateWindow()

    def open_settings(self) -> None:
        dlg = SettingsDialog(
            memory=self.memory,
            model_label=self.settings.active_model_label,
            wake_status=self.wake_word.status_message,
            hotkey=self.settings.push_to_talk_hotkey,
            parent=self.overlay,
        )
        dlg.preferences_saved.connect(self._apply_saved_preferences)
        dlg.exec()

    def _apply_saved_preferences(self) -> None:
        name = str(self.memory.get_preference("assistant_name", self.settings.assistant_name))
        self.overlay.title_label.setText(name)
        self.tray.tray.setToolTip(f"{name} AI Assistant")

    def clear_history(self) -> None:
        self.memory.clear_history()
        self.overlay.clear_transcript()

    def shutdown(self) -> None:
        self.logger.info("Shutting down Jarvis...")
        self.tts.stop()
        self.hotkey.stop()
        self.wake_word.stop()
        self.memory.close()
        self.tray.hide()
        app = QApplication.instance()
        if app is not None:
            app.quit()


def main() -> int:
    settings = load_settings()
    setup_logging(settings.logs_dir, settings.log_level)

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName(settings.assistant_name)

    controller = JarvisController(settings)
    controller.start()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
