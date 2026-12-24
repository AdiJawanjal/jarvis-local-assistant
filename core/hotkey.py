"""Global push-to-talk hotkey listener (default: Ctrl+Space)."""

from __future__ import annotations

import time
from typing import Callable

from core.logger import get_logger

logger = get_logger("hotkey")


class HotkeyListener:
    """Registers a system-wide push-to-talk hotkey with graceful fallback."""

    def __init__(
        self,
        hotkey: str,
        callback: Callable[[], None],
        enabled: bool = True,
        debounce_seconds: float = 1.0,
    ) -> None:
        self.hotkey = hotkey
        self.callback = callback
        self.enabled = enabled
        self.debounce_seconds = debounce_seconds
        self._last_trigger = 0.0
        self._registered = False
        self._handle = None

    @property
    def is_active(self) -> bool:
        return self._registered

    def start(self) -> bool:
        if not self.enabled or not self.hotkey:
            logger.info("Global hotkey disabled.")
            return False
        try:
            import keyboard

            self._handle = keyboard.add_hotkey(
                self.hotkey, self._on_press, suppress=False
            )
            self._registered = True
            logger.info("Registered global push-to-talk hotkey: %s", self.hotkey.upper())
            return True
        except ImportError:
            logger.warning("`keyboard` package not installed; global hotkey disabled.")
            return False
        except Exception as exc:
            logger.warning("Failed to register hotkey '%s': %s", self.hotkey, exc)
            return False

    def _on_press(self) -> None:
        now = time.monotonic()
        if now - self._last_trigger < self.debounce_seconds:
            return
        self._last_trigger = now
        try:
            self.callback()
        except Exception as exc:
            logger.error("Hotkey callback failed: %s", exc)

    def stop(self) -> None:
        if not self._registered:
            return
        try:
            import keyboard

            if self._handle is not None:
                keyboard.remove_hotkey(self._handle)
        except Exception:
            pass
        self._registered = False
