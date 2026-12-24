"""Log viewer and preferences dialogs for Jarvis AI Desktop Assistant."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.logger import get_recent_logs, subscribe_logs, unsubscribe_logs
from core.memory import MemoryStore
from ui.theme import OVERLAY_QSS


class LogViewerDialog(QDialog):
    """Live-streaming log viewer displaying commands, tool executions, and errors."""

    _log_received = pyqtSignal(str, str, str)

    def __init__(self, logs_dir: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.logs_dir = logs_dir
        self.setWindowTitle("Jarvis — Live Log Viewer")
        self.resize(740, 440)
        self.setStyleSheet(OVERLAY_QSS)

        layout = QVBoxLayout(self)
        self.text_view = QPlainTextEdit()
        self.text_view.setObjectName("LogView")
        self.text_view.setReadOnly(True)
        layout.addWidget(self.text_view, stretch=1)

        btn_row = QHBoxLayout()
        open_file_btn = QPushButton("Open Log Folder")
        open_file_btn.setObjectName("IconBtn")
        open_file_btn.clicked.connect(self._open_log_folder)
        clear_btn = QPushButton("Clear View")
        clear_btn.setObjectName("IconBtn")
        clear_btn.clicked.connect(self.text_view.clear)
        close_btn = QPushButton("Close")
        close_btn.setObjectName("SendBtn")
        close_btn.clicked.connect(self.close)
        btn_row.addWidget(open_file_btn)
        btn_row.addWidget(clear_btn)
        btn_row.addStretch()
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        for ts, level, msg in get_recent_logs():
            self._append_line(ts, level, msg)

        self._log_received.connect(self._append_line)
        subscribe_logs(self._on_log_from_thread)

    def _on_log_from_thread(self, ts: str, level: str, msg: str) -> None:
        self._log_received.emit(ts, level, msg)

    def _append_line(self, ts: str, level: str, msg: str) -> None:
        self.text_view.appendPlainText(f"[{ts}] {level:<7} {msg}")

    def _open_log_folder(self) -> None:
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(self.logs_dir))  # type: ignore[attr-defined]

    def closeEvent(self, event) -> None:  # type: ignore[override]
        unsubscribe_logs(self._on_log_from_thread)
        super().closeEvent(event)


class SettingsDialog(QDialog):
    """Lightweight editor for saved user preferences stored in SQLite/JSON."""

    preferences_saved = pyqtSignal()

    def __init__(
        self,
        memory: MemoryStore,
        model_label: str,
        wake_status: str,
        hotkey: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.memory = memory
        self.setWindowTitle("Jarvis — Preferences")
        self.resize(500, 420)
        self.setStyleSheet(OVERLAY_QSS)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        prefs = memory.get_all_preferences()

        self.name_edit = QLineEdit(str(prefs.get("assistant_name", "Jarvis")))
        self.name_edit.setObjectName("CommandInput")
        form.addRow(QLabel("Assistant Name:"), self.name_edit)

        self.city_edit = QLineEdit(str(prefs.get("home_city", "Bengaluru")))
        self.city_edit.setObjectName("CommandInput")
        form.addRow(QLabel("Home City:"), self.city_edit)

        self.browser_combo = QComboBox()
        self.browser_combo.addItems(["default", "chrome", "edge", "firefox", "brave", "opera"])
        current_browser = str(prefs.get("preferred_browser", "default")).lower()
        idx = self.browser_combo.findText(current_browser)
        if idx >= 0:
            self.browser_combo.setCurrentIndex(idx)
        form.addRow(QLabel("Preferred Browser:"), self.browser_combo)

        self.voice_edit = QLineEdit(str(prefs.get("voice", "en-GB-RyanNeural")))
        self.voice_edit.setObjectName("CommandInput")
        form.addRow(QLabel("Edge TTS Voice:"), self.voice_edit)

        self.mic_combo = QComboBox()
        self.mic_combo.addItem("System Default", "")
        saved_mic = str(prefs.get("mic_device", "") or "")
        selected_idx = 0
        try:
            import sounddevice as sd

            for idx, dev in enumerate(sd.query_devices()):
                if dev["max_input_channels"] > 0:
                    host = sd.query_hostapis(dev["hostapi"])["name"]
                    label = f"[{idx}] {dev['name']} ({host})"
                    self.mic_combo.addItem(label, str(idx))
                    if saved_mic and (saved_mic == str(idx) or saved_mic.lower() in dev["name"].lower()):
                        selected_idx = self.mic_combo.count() - 1
        except Exception:
            pass
        self.mic_combo.setCurrentIndex(selected_idx)
        form.addRow(QLabel("Microphone:"), self.mic_combo)

        test_row = QHBoxLayout()
        self.test_mic_btn = QPushButton("Test Mic (2s)")
        self.test_mic_btn.setObjectName("IconBtn")
        self.test_mic_btn.clicked.connect(self._test_mic)
        self.mic_status_label = QLabel("")
        self.mic_status_label.setObjectName("SubtitleLabel")
        test_row.addWidget(self.test_mic_btn)
        test_row.addWidget(self.mic_status_label, stretch=1)
        form.addRow(QLabel(""), test_row)

        form.addRow(QLabel("Active LLM:"), QLabel(model_label))
        form.addRow(QLabel("Wake Word Status:"), QLabel(wake_status))
        form.addRow(QLabel("Push-to-Talk:"), QLabel(hotkey.upper()))

        layout.addLayout(form)

        note = QLabel(
            "Tip: Change LLM provider, API keys, or Whisper model inside `.env` and restart Jarvis."
        )
        note.setWordWrap(True)
        note.setObjectName("SubtitleLabel")
        layout.addWidget(note)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.setObjectName("IconBtn")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("Save Preferences")
        save_btn.setObjectName("SendBtn")
        save_btn.clicked.connect(self._save)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(save_btn)
        layout.addLayout(btn_row)

    def _test_mic(self) -> None:
        self.mic_status_label.setText("Listening 2s — speak now...")
        self.repaint()
        try:
            import numpy as np
            import sounddevice as sd

            data = self.mic_combo.currentData()
            dev_idx = int(data) if data not in (None, "") else None
            audio = sd.rec(int(2.0 * 16000), samplerate=16000, channels=1, dtype="float32", device=dev_idx)
            sd.wait()
            rms = float(np.sqrt(np.mean(audio**2)))
            peak = float(np.max(np.abs(audio)))
            verdict = "GOOD!" if rms >= 0.01 else ("QUIET — raise volume" if rms >= 0.002 else "SILENT/MUTED!")
            self.mic_status_label.setText(f"rms={rms:.4f}, peak={peak:.4f} → {verdict}")
        except Exception as exc:
            self.mic_status_label.setText(f"Error: {exc}")

    def _save(self) -> None:
        self.memory.set_preference("assistant_name", self.name_edit.text().strip() or "Jarvis")
        self.memory.set_preference("home_city", self.city_edit.text().strip() or "Bengaluru")
        self.memory.set_preference("preferred_browser", self.browser_combo.currentText())
        self.memory.set_preference("voice", self.voice_edit.text().strip() or "en-GB-RyanNeural")
        self.memory.set_preference("mic_device", str(self.mic_combo.currentData() or ""))
        self.preferences_saved.emit()
        self.accept()
