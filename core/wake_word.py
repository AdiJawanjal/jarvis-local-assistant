"""Continuous wake-word detection (`openwakeword` or optional `pvporcupine`)."""

from __future__ import annotations

import threading
import time
from typing import Callable

from config import Settings
from core.logger import get_logger

logger = get_logger("wake_word")

WakeCallback = Callable[[str], None]


class WakeWordListener:
    """Background microphone listener that fires `on_wake` when the wake phrase is detected."""

    def __init__(self, settings: Settings, on_wake: WakeCallback, memory=None) -> None:
        self.settings = settings
        self.on_wake = on_wake
        self.memory = memory
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()  # Set = paused
        self._mic_released = threading.Event()
        self._mic_released.set()
        self._available = False
        self._status_message = "Disabled"

    @property
    def status_message(self) -> str:
        return self._status_message

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def pause(self, wait_timeout: float = 0.3) -> None:
        """Temporarily suspend microphone reading during STT recording or TTS output."""
        self._pause_event.set()
        if self.is_running and wait_timeout > 0:
            self._mic_released.wait(timeout=wait_timeout)

    def resume(self) -> None:
        """Resume wake-word detection."""
        self._pause_event.clear()

    def start(self) -> None:
        if not self.settings.enable_wake_word or self.settings.wake_word_engine == "none":
            self._status_message = "Wake word disabled"
            logger.info("Wake word listener disabled by configuration.")
            return
        if self.is_running:
            return

        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop, name="JarvisWakeWord", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None

    def _run_loop(self) -> None:
        engine = self.settings.wake_word_engine
        if engine == "porcupine":
            self._run_porcupine()
        else:
            self._run_openwakeword()

    def _run_openwakeword(self) -> None:
        try:
            import numpy as np
            import sounddevice as sd
            from openwakeword.model import Model as OWWModel
        except ImportError as exc:
            self._status_message = f"Wake word unavailable (missing package): {exc}"
            logger.warning("openwakeword unavailable (%s). Use Ctrl+Space push-to-talk.", exc)
            return

        try:
            model_name = self.settings.wake_word_model
            try:
                oww = OWWModel(wakeword_models=[model_name], inference_framework="onnx")
            except Exception as load_exc:
                if "NO_SUCHFILE" in str(load_exc) or "doesn't exist" in str(load_exc):
                    logger.info("Downloading openwakeword model '%s'...", model_name)
                    from openwakeword.utils import download_models

                    download_models(model_names=[model_name])
                    oww = OWWModel(wakeword_models=[model_name], inference_framework="onnx")
                else:
                    raise
            self._available = True
            self._status_message = f"Listening for '{model_name}'"
            logger.info("openwakeword ready — listening for '%s' (threshold=%.2f)", model_name, self.settings.wake_word_threshold)
        except Exception as exc:
            self._status_message = f"Wake word model failed: {exc}"
            logger.warning("Failed to load openwakeword model (%s). Use push-to-talk.", exc)
            return

        sample_rate = 16000
        frame_samples = 1280  # 80ms chunks expected by openwakeword
        cooldown_until = 0.0

        while not self._stop_event.is_set():
            if self._pause_event.is_set():
                time.sleep(0.1)
                continue

            try:
                from core.speech_to_text import resolve_input_device

                mic_spec = ""
                if self.memory is not None:
                    mic_spec = str(self.memory.get_preference("mic_device", "") or "")
                if not mic_spec:
                    mic_spec = self.settings.mic_device
                dev_idx, _ = resolve_input_device(mic_spec)
                self._mic_released.clear()
                with sd.InputStream(
                    samplerate=sample_rate,
                    channels=1,
                    dtype="int16",
                    blocksize=frame_samples,
                    device=dev_idx,
                ) as stream:
                    while not self._stop_event.is_set() and not self._pause_event.is_set():
                        audio_chunk, _ = stream.read(frame_samples)
                        pcm = np.squeeze(audio_chunk)
                        scores = oww.predict(pcm)
                        now = time.monotonic()
                        if now < cooldown_until:
                            continue
                        for label, score in scores.items():
                            if score >= self.settings.wake_word_threshold:
                                logger.info("Wake word detected: %s (score=%.2f)", label, score)
                                cooldown_until = now + 2.5
                                self._pause_event.set()
                                oww.reset()
                                try:
                                    self.on_wake(label)
                                except Exception as cb_exc:
                                    logger.error("Wake callback failed: %s", cb_exc)
                                break
            except Exception as exc:
                self._status_message = f"Mic error: {exc}"
                logger.warning("Wake-word microphone error: %s. Retrying in 5s.", exc)
                time.sleep(5.0)
            finally:
                self._mic_released.set()

    def _run_porcupine(self) -> None:
        if not self.settings.porcupine_access_key:
            self._status_message = "Missing PORCUPINE_ACCESS_KEY"
            logger.warning("Porcupine selected but PORCUPINE_ACCESS_KEY is empty.")
            return
        try:
            import pvporcupine
            import sounddevice as sd
        except ImportError as exc:
            self._status_message = f"Porcupine unavailable: {exc}"
            logger.warning("pvporcupine not installed (%s).", exc)
            return

        porcupine = None
        try:
            porcupine = pvporcupine.create(
                access_key=self.settings.porcupine_access_key,
                keywords=["jarvis"],
            )
            self._available = True
            self._status_message = "Listening for 'Jarvis' (Porcupine)"
            logger.info("Porcupine wake-word listener ready.")

            while not self._stop_event.is_set():
                if self._pause_event.is_set():
                    time.sleep(0.1)
                    continue
                with sd.InputStream(
                    samplerate=porcupine.sample_rate,
                    channels=1,
                    dtype="int16",
                    blocksize=porcupine.frame_length,
                ) as stream:
                    while not self._stop_event.is_set() and not self._pause_event.is_set():
                        pcm_chunk, _ = stream.read(porcupine.frame_length)
                        result = porcupine.process(pcm_chunk[:, 0].tolist())
                        if result >= 0:
                            logger.info("Porcupine detected 'jarvis'!")
                            self.pause()
                            self.on_wake("jarvis")
                            break
        except Exception as exc:
            self._status_message = f"Porcupine error: {exc}"
            logger.error("Porcupine failed: %s", exc)
        finally:
            if porcupine is not None:
                porcupine.delete()
