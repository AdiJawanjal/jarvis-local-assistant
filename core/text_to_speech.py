"""Natural Text-to-Speech (`edge-tts` + `pygame`) with offline `pyttsx3` fallback."""

from __future__ import annotations

import asyncio
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Callable

from config import Settings
from core.logger import get_logger

logger = get_logger("tts")


def clean_text_for_speech(text: str) -> str:
    """Strip markdown syntax, URLs, and code blocks so speech sounds natural."""
    cleaned = re.sub(r"```[\s\S]*?```", " code snippet omitted. ", text)
    cleaned = re.sub(r"`([^`]+)`", r"\1", cleaned)
    cleaned = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", cleaned)
    cleaned = re.sub(r"https?://\S+", "a link", cleaned)
    cleaned = re.sub(r"[*_#~>|]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


class TextToSpeech:
    """Speaks responses aloud with interrupt support and automatic offline fallback."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.enabled: bool = settings.tts_enabled
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._mixer_ready = False
        self._is_speaking = False

    @property
    def is_speaking(self) -> bool:
        return self._is_speaking

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled
        if not enabled:
            self.stop()

    def stop(self) -> None:
        """Interrupt any currently playing speech."""
        self._stop_event.set()
        if self._mixer_ready:
            try:
                import pygame

                if pygame.mixer.get_init():
                    pygame.mixer.music.stop()
            except Exception:
                pass

    def _ensure_mixer(self) -> bool:
        if self._mixer_ready:
            return True
        try:
            import pygame

            if not pygame.mixer.get_init():
                pygame.mixer.init()
            self._mixer_ready = True
            return True
        except Exception as exc:
            logger.warning("pygame mixer init failed (%s).", exc)
            return False

    def speak(
        self,
        text: str,
        voice: str | None = None,
        on_state: Callable[[bool], None] | None = None,
    ) -> None:
        """Synthesize and play text synchronously (call from a worker thread)."""
        if not self.enabled:
            return
        spoken = clean_text_for_speech(text)
        if not spoken:
            return

        with self._lock:
            self._stop_event.clear()
            self._is_speaking = True
            if on_state:
                on_state(True)
            try:
                engine = self.settings.tts_engine
                chosen_voice = voice or self.settings.edge_tts_voice
                success = False

                if engine in {"edge_tts", "auto"}:
                    success = self._speak_edge_tts(spoken, chosen_voice)
                    if not success and engine == "edge_tts":
                        logger.warning("edge-tts failed and no fallback requested.")

                if not success and engine in {"pyttsx3", "auto"} and not self._stop_event.is_set():
                    self._speak_pyttsx3(spoken)
            finally:
                self._is_speaking = False
                if on_state:
                    on_state(False)

    def _speak_edge_tts(self, text: str, voice: str) -> bool:
        try:
            import edge_tts
            import pygame
        except ImportError as exc:
            logger.debug("edge-tts/pygame unavailable: %s", exc)
            return False

        if not self._ensure_mixer():
            return False

        out_path: Path = self.settings.temp_audio_dir / f"tts_{uuid.uuid4().hex[:8]}.mp3"
        try:
            out_path.parent.mkdir(parents=True, exist_ok=True)

            async def _generate() -> None:
                communicate = edge_tts.Communicate(
                    text=text,
                    voice=voice,
                    rate=self.settings.edge_tts_rate,
                )
                await communicate.save(str(out_path))

            asyncio.run(_generate())
            if self._stop_event.is_set():
                return True

            pygame.mixer.music.load(str(out_path))
            pygame.mixer.music.play()
            while pygame.mixer.music.get_busy():
                if self._stop_event.is_set():
                    pygame.mixer.music.stop()
                    break
                time.sleep(0.05)
            pygame.mixer.music.unload()
            return True
        except Exception as exc:
            logger.warning("edge-tts failed (%s); falling back to pyttsx3.", exc)
            return False
        finally:
            try:
                if out_path.exists():
                    out_path.unlink()
            except OSError:
                pass

    def _speak_pyttsx3(self, text: str) -> None:
        try:
            import pyttsx3

            engine = pyttsx3.init()
            engine.setProperty("rate", self.settings.pyttsx3_rate)
            engine.say(text)
            engine.runAndWait()
            engine.stop()
        except Exception as exc:
            logger.error("pyttsx3 TTS failed: %s", exc)
