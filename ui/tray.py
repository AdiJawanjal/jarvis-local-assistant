"""System tray icon and context menu for Jarvis AI Desktop Assistant."""

from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap, QRadialGradient
from PyQt6.QtWidgets import QMenu, QSystemTrayIcon


def _create_orb_icon(hex_color: str = "#38bdf8") -> QIcon:
    pixmap = QPixmap(64, 64)
    pixmap.fill(QColor(0, 0, 0, 0))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    base = QColor(hex_color)
    grad = QRadialGradient(32, 32, 28)
    core = QColor(base)
    core.setAlpha(255)
    mid = QColor(base)
    mid.setAlpha(150)
    edge = QColor(base)
    edge.setAlpha(0)
    grad.setColorAt(0.0, QColor("#e0f2fe"))
    grad.setColorAt(0.35, core)
    grad.setColorAt(0.75, mid)
    grad.setColorAt(1.0, edge)

    painter.setBrush(grad)
    painter.setPen(QColor(0, 0, 0, 0))
    painter.drawEllipse(4, 4, 56, 56)
    painter.end()
    return QIcon(pixmap)


class JarvisTray(QObject):
    """System tray icon with quick controls."""

    toggle_overlay_requested = pyqtSignal()
    listen_requested = pyqtSignal()
    mute_toggled = pyqtSignal(bool)  # True = voice enabled
    open_logs_requested = pyqtSignal()
    open_settings_requested = pyqtSignal()
    clear_history_requested = pyqtSignal()
    quit_requested = pyqtSignal()

    def __init__(self, assistant_name: str = "Jarvis", parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.tray = QSystemTrayIcon(_create_orb_icon(), self)
        self.tray.setToolTip(f"{assistant_name} AI Assistant")

        menu = QMenu()
        self.act_toggle = QAction("Show / Hide Overlay", menu)
        self.act_toggle.triggered.connect(self.toggle_overlay_requested.emit)
        menu.addAction(self.act_toggle)

        self.act_listen = QAction("Listen (Push-to-Talk)", menu)
        self.act_listen.triggered.connect(self.listen_requested.emit)
        menu.addAction(self.act_listen)

        self.act_mute = QAction("Mute Voice Output", menu)
        self.act_mute.setCheckable(True)
        self.act_mute.toggled.connect(lambda checked: self.mute_toggled.emit(not checked))
        menu.addAction(self.act_mute)

        menu.addSeparator()

        act_logs = QAction("Open Log Viewer", menu)
        act_logs.triggered.connect(self.open_logs_requested.emit)
        menu.addAction(act_logs)

        act_settings = QAction("Preferences...", menu)
        act_settings.triggered.connect(self.open_settings_requested.emit)
        menu.addAction(act_settings)

        act_clear = QAction("Clear Conversation History", menu)
        act_clear.triggered.connect(self.clear_history_requested.emit)
        menu.addAction(act_clear)

        menu.addSeparator()

        act_quit = QAction("Quit Jarvis", menu)
        act_quit.triggered.connect(self.quit_requested.emit)
        menu.addAction(act_quit)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_activated)

    def show(self) -> None:
        self.tray.show()

    def hide(self) -> None:
        self.tray.hide()

    def set_muted(self, muted: bool) -> None:
        self.act_mute.blockSignals(True)
        self.act_mute.setChecked(muted)
        self.act_mute.blockSignals(False)

    def notify(self, title: str, message: str) -> None:
        self.tray.showMessage(title, message, QSystemTrayIcon.MessageIcon.Information, 3000)

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in {
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        }:
            self.toggle_overlay_requested.emit()
