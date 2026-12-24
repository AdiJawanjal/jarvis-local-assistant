"""Dark glassmorphic theme palette and QSS styles for Jarvis overlay."""

from __future__ import annotations

STATE_COLORS: dict[str, tuple[str, str]] = {
    # state -> (primary_hex, display_label)
    "idle": ("#38bdf8", "Standby"),
    "listening": ("#22c55e", "Listening"),
    "thinking": ("#f59e0b", "Thinking"),
    "speaking": ("#a855f7", "Speaking"),
    "confirming": ("#ef4444", "Confirmation Needed"),
    "error": ("#f43f5e", "Attention"),
}

OVERLAY_QSS = """
QWidget#OverlayRoot {
    background-color: rgba(12, 16, 26, 240);
    border: 1px solid rgba(56, 189, 248, 80);
    border-radius: 18px;
}

QLabel {
    color: #e2e8f0;
    font-family: "Segoe UI", "Inter", sans-serif;
    background: transparent;
}

QLabel#TitleLabel {
    font-size: 15px;
    font-weight: 700;
    color: #f8fafc;
    letter-spacing: 0.4px;
}

QLabel#SubtitleLabel {
    font-size: 11px;
    color: #94a3b8;
}

QLabel#StatusBadge {
    font-size: 11px;
    font-weight: 600;
    padding: 3px 9px;
    border-radius: 10px;
    background-color: rgba(56, 189, 248, 35);
    color: #7dd3fc;
}

QPushButton#IconBtn {
    background-color: rgba(30, 41, 59, 170);
    color: #cbd5e1;
    border: 1px solid rgba(148, 163, 184, 40);
    border-radius: 9px;
    padding: 4px 8px;
    font-size: 12px;
    min-width: 26px;
    min-height: 24px;
}

QPushButton#IconBtn:hover {
    background-color: rgba(56, 189, 248, 50);
    color: #f8fafc;
    border-color: rgba(56, 189, 248, 130);
}

QPushButton#IconBtn:checked {
    background-color: rgba(244, 63, 94, 80);
    color: #fecdd3;
    border-color: rgba(244, 63, 94, 150);
}

QScrollArea#TranscriptScroll {
    background: transparent;
    border: none;
}

QWidget#TranscriptContainer {
    background: transparent;
}

QScrollBar:vertical {
    background: transparent;
    width: 6px;
    margin: 2px;
}

QScrollBar::handle:vertical {
    background: rgba(148, 163, 184, 80);
    border-radius: 3px;
    min-height: 24px;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

QFrame#UserBubble {
    background-color: rgba(30, 58, 138, 160);
    border: 1px solid rgba(96, 165, 250, 75);
    border-radius: 12px;
}

QFrame#AssistantBubble {
    background-color: rgba(23, 32, 48, 200);
    border: 1px solid rgba(148, 163, 184, 45);
    border-radius: 12px;
}

QFrame#ConfirmBanner {
    background-color: rgba(127, 29, 29, 175);
    border: 1px solid rgba(248, 113, 113, 150);
    border-radius: 12px;
}

QPushButton#ApproveBtn {
    background-color: #16a34a;
    color: #ffffff;
    border: none;
    border-radius: 8px;
    padding: 6px 14px;
    font-weight: 600;
    font-size: 12px;
}

QPushButton#ApproveBtn:hover {
    background-color: #22c55e;
}

QPushButton#DenyBtn {
    background-color: #dc2626;
    color: #ffffff;
    border: none;
    border-radius: 8px;
    padding: 6px 14px;
    font-weight: 600;
    font-size: 12px;
}

QPushButton#DenyBtn:hover {
    background-color: #ef4444;
}

QLineEdit#CommandInput {
    background-color: rgba(15, 23, 42, 220);
    color: #f8fafc;
    border: 1px solid rgba(100, 116, 139, 95);
    border-radius: 12px;
    padding: 9px 12px;
    font-size: 13px;
    font-family: "Segoe UI", "Inter", sans-serif;
}

QLineEdit#CommandInput:focus {
    border: 1px solid #38bdf8;
}

QPushButton#MicBtn {
    background-color: rgba(56, 189, 248, 40);
    color: #7dd3fc;
    border: 1px solid rgba(56, 189, 248, 120);
    border-radius: 12px;
    padding: 8px 12px;
    font-size: 13px;
    font-weight: 600;
    min-width: 44px;
}

QPushButton#MicBtn:hover {
    background-color: rgba(56, 189, 248, 80);
    color: #ffffff;
}

QPushButton#SendBtn {
    background-color: #0284c7;
    color: #ffffff;
    border: none;
    border-radius: 12px;
    padding: 8px 14px;
    font-size: 13px;
    font-weight: 600;
}

QPushButton#SendBtn:hover {
    background-color: #0ea5e9;
}

QLabel#ActivityLabel {
    font-size: 11px;
    color: #94a3b8;
    font-style: italic;
}

QDialog {
    background-color: #0f172a;
    color: #e2e8f0;
}

QPlainTextEdit#LogView {
    background-color: #020617;
    color: #cbd5e1;
    border: 1px solid #1e293b;
    border-radius: 8px;
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 11.5px;
}
"""
