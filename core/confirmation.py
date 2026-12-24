"""Thread-safe confirmation gate for destructive or sensitive actions."""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass
from typing import Callable

from core.logger import get_logger

logger = get_logger("confirmation")

YES_WORDS = {
    "yes",
    "yeah",
    "yep",
    "yup",
    "confirm",
    "confirmed",
    "approve",
    "approved",
    "proceed",
    "do it",
    "go ahead",
    "sure",
    "ok",
    "okay",
}
NO_WORDS = {
    "no",
    "nope",
    "nah",
    "cancel",
    "abort",
    "stop",
    "deny",
    "denied",
    "don't",
    "dont",
    "never mind",
    "nevermind",
}


def parse_spoken_confirmation(text: str) -> bool | None:
    """Interpret spoken/typed reply as True (approve), False (deny), or None (unclear)."""
    import re

    cleaned = re.sub(r"[^a-z0-9'\s]", " ", text.lower())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return None
    if cleaned in YES_WORDS:
        return True
    if cleaned in NO_WORDS:
        return False
    tokens = set(cleaned.split())
    if tokens & {"cancel", "abort", "deny", "stop"} or cleaned.startswith("no "):
        return False
    if tokens & {"confirm", "approve", "proceed"} or cleaned.startswith("yes "):
        return True
    return None


@dataclass
class PendingConfirmation:
    request_id: str
    action: str
    description: str
    event: threading.Event
    decision: bool | None = None


ConfirmationCallback = Callable[[str, str, str], None]  # (request_id, action, description)


class ConfirmationManager:
    """Coordinates user approval via UI buttons or spoken/typed confirmation."""

    def __init__(self, timeout_seconds: int = 30) -> None:
        self.timeout_seconds = timeout_seconds
        self._lock = threading.Lock()
        self._pending: PendingConfirmation | None = None
        self._on_request: ConfirmationCallback | None = None
        self._on_resolved: Callable[[str, bool], None] | None = None

    def set_handlers(
        self,
        on_request: ConfirmationCallback | None = None,
        on_resolved: Callable[[str, bool], None] | None = None,
    ) -> None:
        self._on_request = on_request
        self._on_resolved = on_resolved

    @property
    def has_pending(self) -> bool:
        with self._lock:
            return self._pending is not None

    @property
    def current_description(self) -> str | None:
        with self._lock:
            return self._pending.description if self._pending else None

    def request_confirmation(self, action: str, description: str) -> bool:
        """Block the calling worker thread until user approves, denies, or times out."""
        req = PendingConfirmation(
            request_id=str(uuid.uuid4())[:8],
            action=action,
            description=description,
            event=threading.Event(),
        )
        with self._lock:
            if self._pending is not None:
                logger.warning("Replacing stale pending confirmation: %s", self._pending.action)
                self._pending.decision = False
                self._pending.event.set()
            self._pending = req

        logger.warning("Confirmation requested [%s]: %s", action, description)
        if self._on_request:
            try:
                self._on_request(req.request_id, action, description)
            except Exception as exc:
                logger.error("Confirmation UI callback failed: %s", exc)
                # Fall back to safe denial if UI cannot ask user
                self.resolve(False, req.request_id)
                return False

        signaled = req.event.wait(timeout=self.timeout_seconds)
        approved = bool(signaled and req.decision is True)

        with self._lock:
            if self._pending and self._pending.request_id == req.request_id:
                self._pending = None

        if self._on_resolved:
            try:
                self._on_resolved(req.request_id, approved)
            except Exception:
                pass

        logger.info(
            "Confirmation resolved [%s]: %s",
            action,
            "APPROVED" if approved else ("DENIED" if signaled else "TIMED_OUT"),
        )
        return approved

    def resolve(self, approved: bool, request_id: str | None = None) -> bool:
        """Resolve the currently pending confirmation request."""
        with self._lock:
            if self._pending is None:
                return False
            if request_id and self._pending.request_id != request_id:
                return False
            self._pending.decision = approved
            self._pending.event.set()
            return True

    def try_resolve_text(self, text: str) -> tuple[bool, bool | None]:
        """If a confirmation is pending and text looks like yes/no, resolve it.

        Returns (was_handled, decision).
        """
        if not self.has_pending:
            return False, None
        decision = parse_spoken_confirmation(text)
        if decision is None:
            return False, None
        self.resolve(decision)
        return True, decision
