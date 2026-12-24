"""Sleek frameless floating overlay window with pulsing orb, transcript, and input."""

from __future__ import annotations

import math
from datetime import datetime

from PyQt6.QtCore import QPoint, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QGuiApplication, QMouseEvent, QPainter, QRadialGradient
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ui.theme import OVERLAY_QSS, STATE_COLORS


class StateOrbWidget(QWidget):
    """Animated glowing orb indicating Jarvis's current state."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(34, 34)
        self._state = "idle"
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(50)

    def set_state(self, state: str) -> None:
        self._state = state if state in STATE_COLORS else "idle"
        self.update()

    def _tick(self) -> None:
        speed = {
            "idle": 0.06,
            "listening": 0.22,
            "thinking": 0.16,
            "speaking": 0.25,
            "confirming": 0.30,
            "error": 0.12,
        }.get(self._state, 0.08)
        self._phase = (self._phase + speed) % (2 * math.pi)
        self.update()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        hex_color, _ = STATE_COLORS.get(self._state, STATE_COLORS["idle"])
        base = QColor(hex_color)
        pulse = (math.sin(self._phase) + 1.0) / 2.0

        cx, cy = self.width() / 2.0, self.height() / 2.0
        outer_r = 12.0 + pulse * (4.5 if self._state != "idle" else 2.0)

        glow = QRadialGradient(cx, cy, outer_r)
        c_core = QColor(base)
        c_core.setAlpha(235)
        c_mid = QColor(base)
        c_mid.setAlpha(110)
        c_edge = QColor(base)
        c_edge.setAlpha(0)
        glow.setColorAt(0.0, c_core)
        glow.setColorAt(0.55, c_mid)
        glow.setColorAt(1.0, c_edge)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(int(cx - outer_r), int(cy - outer_r), int(outer_r * 2), int(outer_r * 2))

        inner_r = 6.2 + pulse * 1.4
        painter.setBrush(QColor("#f8fafc") if self._state in {"listening", "speaking"} else base)
        painter.drawEllipse(int(cx - inner_r), int(cy - inner_r), int(inner_r * 2), int(inner_r * 2))


class JarvisOverlay(QWidget):
    """Always-on-top minimal floating desktop overlay."""

    text_submitted = pyqtSignal(str)
    mic_clicked = pyqtSignal()
    tts_toggled = pyqtSignal(bool)
    confirmation_responded = pyqtSignal(bool, str)
    open_logs_requested = pyqtSignal()
    open_settings_requested = pyqtSignal()
    hide_requested = pyqtSignal()

    def __init__(
        self,
        assistant_name: str = "Jarvis",
        model_label: str = "",
        always_on_top: bool = True,
        opacity: float = 0.95,
        hotkey_hint: str = "Ctrl+Space",
    ) -> None:
        super().__init__()
        self._drag_pos: QPoint | None = None
        self._pending_confirm_id = ""
        self._hotkey_hint = hotkey_hint

        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
        if always_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowOpacity(opacity)
        self.setFixedSize(410, 520)

        self._build_ui(assistant_name, model_label)
        self.position_bottom_right()
        self.add_message("assistant", f"Online and ready. Say \"Hey {assistant_name}\" or press {hotkey_hint.upper()}.")

    def _build_ui(self, assistant_name: str, model_label: str) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        root = QWidget(self)
        root.setObjectName("OverlayRoot")
        root.setStyleSheet(OVERLAY_QSS)
        outer.addWidget(root)

        layout = QVBoxLayout(root)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)

        # --- Header ---
        header = QHBoxLayout()
        header.setSpacing(8)

        self.orb = StateOrbWidget(root)
        header.addWidget(self.orb)

        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        self.title_label = QLabel(assistant_name)
        self.title_label.setObjectName("TitleLabel")
        self.model_label = QLabel(model_label)
        self.model_label.setObjectName("SubtitleLabel")
        title_col.addWidget(self.title_label)
        title_col.addWidget(self.model_label)
        header.addLayout(title_col)

        header.addStretch()

        self.status_badge = QLabel("Standby")
        self.status_badge.setObjectName("StatusBadge")
        header.addWidget(self.status_badge)

        self.mute_btn = QPushButton("🔊")
        self.mute_btn.setObjectName("IconBtn")
        self.mute_btn.setCheckable(True)
        self.mute_btn.setToolTip("Mute / Unmute voice output")
        self.mute_btn.toggled.connect(self._on_mute_toggled)
        header.addWidget(self.mute_btn)

        self.logs_btn = QPushButton("Log")
        self.logs_btn.setObjectName("IconBtn")
        self.logs_btn.setToolTip("Open live log viewer")
        self.logs_btn.clicked.connect(self.open_logs_requested.emit)
        header.addWidget(self.logs_btn)

        self.settings_btn = QPushButton("⚙")
        self.settings_btn.setObjectName("IconBtn")
        self.settings_btn.setToolTip("Preferences & status")
        self.settings_btn.clicked.connect(self.open_settings_requested.emit)
        header.addWidget(self.settings_btn)

        self.hide_btn = QPushButton("—")
        self.hide_btn.setObjectName("IconBtn")
        self.hide_btn.setToolTip("Hide to system tray")
        self.hide_btn.clicked.connect(self.hide_requested.emit)
        header.addWidget(self.hide_btn)

        layout.addLayout(header)

        # --- Transcript Scroll Area ---
        self.scroll = QScrollArea()
        self.scroll.setObjectName("TranscriptScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.transcript_container = QWidget()
        self.transcript_container.setObjectName("TranscriptContainer")
        self.transcript_layout = QVBoxLayout(self.transcript_container)
        self.transcript_layout.setContentsMargins(0, 4, 4, 4)
        self.transcript_layout.setSpacing(8)
        self.transcript_layout.addStretch()

        self.scroll.setWidget(self.transcript_container)
        layout.addWidget(self.scroll, stretch=1)

        # --- Confirmation Banner (hidden by default) ---
        self.confirm_banner = QFrame()
        self.confirm_banner.setObjectName("ConfirmBanner")
        self.confirm_banner.hide()
        cb_layout = QVBoxLayout(self.confirm_banner)
        cb_layout.setContentsMargins(10, 8, 10, 8)
        cb_layout.setSpacing(6)

        self.confirm_label = QLabel("")
        self.confirm_label.setWordWrap(True)
        self.confirm_label.setStyleSheet("color: #fecaca; font-size: 12px; font-weight: 600;")
        cb_layout.addWidget(self.confirm_label)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.deny_btn = QPushButton("Cancel")
        self.deny_btn.setObjectName("DenyBtn")
        self.deny_btn.clicked.connect(lambda: self._emit_confirm(False))
        self.approve_btn = QPushButton("Approve")
        self.approve_btn.setObjectName("ApproveBtn")
        self.approve_btn.clicked.connect(lambda: self._emit_confirm(True))
        btn_row.addWidget(self.deny_btn)
        btn_row.addWidget(self.approve_btn)
        cb_layout.addLayout(btn_row)
        layout.addWidget(self.confirm_banner)

        # --- Live activity ticker ---
        self.activity_label = QLabel(f"Push-to-talk: {self._hotkey_hint.upper()}")
        self.activity_label.setObjectName("ActivityLabel")
        layout.addWidget(self.activity_label)

        # --- Input Bar ---
        input_row = QHBoxLayout()
        input_row.setSpacing(6)

        self.input_box = QLineEdit()
        self.input_box.setObjectName("CommandInput")
        self.input_box.setPlaceholderText("Ask Jarvis or type a command...")
        self.input_box.returnPressed.connect(self._on_submit)
        input_row.addWidget(self.input_box, stretch=1)

        self.mic_btn = QPushButton("Mic")
        self.mic_btn.setObjectName("MicBtn")
        self.mic_btn.setToolTip(f"Listen ({self._hotkey_hint.upper()}) or stop speaking")
        self.mic_btn.clicked.connect(self.mic_clicked.emit)
        input_row.addWidget(self.mic_btn)

        self.send_btn = QPushButton("Send")
        self.send_btn.setObjectName("SendBtn")
        self.send_btn.clicked.connect(self._on_submit)
        input_row.addWidget(self.send_btn)

        layout.addLayout(input_row)

    def position_bottom_right(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if not screen:
            return
        geo = screen.availableGeometry()
        x = geo.right() - self.width() - 24
        y = geo.bottom() - self.height() - 24
        self.move(x, y)

    # ------------------------------------------------------------------
    # Public update methods (called on UI thread)
    # ------------------------------------------------------------------
    def set_state(self, state: str, detail: str = "") -> None:
        hex_color, label = STATE_COLORS.get(state, STATE_COLORS["idle"])
        self.orb.set_state(state)
        self.status_badge.setText(label)
        c = QColor(hex_color)
        self.status_badge.setStyleSheet(
            f"font-size: 11px; font-weight: 600; padding: 3px 9px; border-radius: 10px; "
            f"background-color: rgba({c.red()}, {c.green()}, {c.blue()}, 45); color: {hex_color};"
        )
        if detail:
            self.activity_label.setText(detail)
        elif state == "idle":
            self.activity_label.setText(f"Push-to-talk: {self._hotkey_hint.upper()}")

    def set_model_label(self, label: str) -> None:
        self.model_label.setText(label)

    def set_tts_muted(self, muted: bool) -> None:
        self.mute_btn.blockSignals(True)
        self.mute_btn.setChecked(muted)
        self.mute_btn.setText("🔇" if muted else "🔊")
        self.mute_btn.blockSignals(False)

    def add_message(self, role: str, text: str) -> None:
        bubble = QFrame()
        bubble.setObjectName("UserBubble" if role == "user" else "AssistantBubble")
        bubble.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        b_layout = QVBoxLayout(bubble)
        b_layout.setContentsMargins(10, 7, 10, 7)
        b_layout.setSpacing(2)

        meta = QLabel(
            f"{'You' if role == 'user' else self.title_label.text()} · {datetime.now().strftime('%H:%M')}"
        )
        meta.setStyleSheet("color: #94a3b8; font-size: 10px; font-weight: 600;")
        b_layout.addWidget(meta)

        body = QLabel(text)
        body.setWordWrap(True)
        body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        body.setStyleSheet("color: #f1f5f9; font-size: 12.5px;")
        b_layout.addWidget(body)

        # Insert before the trailing stretch item
        insert_idx = max(0, self.transcript_layout.count() - 1)
        self.transcript_layout.insertWidget(insert_idx, bubble)

        # Trim very long transcript views to keep UI snappy
        while self.transcript_layout.count() > 60:
            item = self.transcript_layout.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()

        QTimer.singleShot(40, self._scroll_to_bottom)

    def clear_transcript(self) -> None:
        while self.transcript_layout.count() > 1:
            item = self.transcript_layout.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()
        self.add_message("assistant", "Conversation history cleared.")

    def show_confirmation(self, request_id: str, action: str, description: str) -> None:
        self._pending_confirm_id = request_id
        self.confirm_label.setText(f"⚠ {description}\n(Say 'yes'/'cancel' or click below)")
        self.confirm_banner.show()
        self.show()
        self.raise_()
        self.set_state("confirming", f"Awaiting approval for {action}...")

    def hide_confirmation(self) -> None:
        self._pending_confirm_id = ""
        self.confirm_banner.hide()

    # ------------------------------------------------------------------
    # Internal slots & window dragging
    # ------------------------------------------------------------------
    def _scroll_to_bottom(self) -> None:
        bar = self.scroll.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _on_submit(self) -> None:
        text = self.input_box.text().strip()
        if not text:
            return
        self.input_box.clear()
        self.text_submitted.emit(text)

    def _on_mute_toggled(self, checked: bool) -> None:
        self.mute_btn.setText("🔇" if checked else "🔊")
        self.tts_toggled.emit(not checked)  # True = voice enabled

    def _emit_confirm(self, approved: bool) -> None:
        req_id = self._pending_confirm_id
        self.hide_confirmation()
        self.confirmation_responded.emit(approved, req_id)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if self._drag_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        self._drag_pos = None
