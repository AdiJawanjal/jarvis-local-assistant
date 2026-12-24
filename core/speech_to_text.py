"""Audio recording with silence detection + Speech-to-Text (`faster-whisper` / `SpeechRecognition`)."""

from __future__ import annotations

import io
import wave
from pathlib import Path
from typing import Any

from config import Settings
from core.logger import get_logger

logger = get_logger("stt")


def _pcm_to_wav_bytes(pcm_int16: bytes, sample_rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_int16)
    return buf.getvalue()


def resolve_input_device(spec: str | int | None) -> tuple[int | None, str]:
    """Resolve a mic device index or name substring to a sounddevice input index."""
    try:
        import sounddevice as sd
    except ImportError:
        return None, "default"

    devices = sd.query_devices()
    if spec is None or str(spec).strip() == "":
        default_in = sd.default.device[0]
        if isinstance(default_in, int) and 0 <= default_in < len(devices):
            return None, str(devices[default_in]["name"])
        return None, "default"

    text = str(spec).strip()
    if text.isdigit():
        idx = int(text)
        if 0 <= idx < len(devices) and devices[idx]["max_input_channels"] > 0:
            return idx, str(devices[idx]["name"])

    q = text.lower()
    for idx, dev in enumerate(devices):
        if dev["max_input_channels"] > 0 and q in str(dev["name"]).lower():
            return idx, str(dev["name"])

    return None, "default (fallback)"


class SpeechToText:
    """Records speech from the microphone and transcribes it to text."""

    def __init__(self, settings: Settings, memory: Any | None = None) -> None:
        self.settings = settings
        self.memory = memory
        self._whisper_model: Any = None
        self._whisper_failed = False

    def _current_mic_device(self) -> tuple[int | None, str]:
        spec = ""
        if self.memory is not None:
            spec = str(self.memory.get_preference("mic_device", "") or "")
        if not spec:
            spec = self.settings.mic_device
        return resolve_input_device(spec)

    def _load_whisper(self) -> Any:
        if self._whisper_model is not None or self._whisper_failed:
            return self._whisper_model
        try:
            from faster_whisper import WhisperModel

            device = self.settings.whisper_device
            if device == "auto":
                device = "cpu"
            logger.info(
                "Loading faster-whisper model '%s' on %s (%s)...",
                self.settings.whisper_model_size,
                device,
                self.settings.whisper_compute_type,
            )
            self._whisper_model = WhisperModel(
                self.settings.whisper_model_size,
                device=device,
                compute_type=self.settings.whisper_compute_type,
            )
            logger.info("faster-whisper ready.")
            return self._whisper_model
        except Exception as exc:
            self._whisper_failed = True
            logger.warning("faster-whisper unavailable (%s); will fall back to SpeechRecognition.", exc)
            return None

    def record_until_silence(
        self,
        stop_event: Any | None = None,
        skip_calib: bool = False,
        on_level: Any | None = None,
    ) -> tuple[bytes | None, str | None]:
        """Record mono 16kHz PCM audio until trailing silence or max duration.

        Uses 2-frame onset detection so single clicks/pops don't trigger a cutoff,
        trims leading/trailing dead zeros, and reports live RMS via `on_level`.
        Returns (wav_bytes, error_message).
        """
        try:
            import numpy as np
            import sounddevice as sd
        except ImportError:
            return None, "Audio packages (`sounddevice`, `numpy`) are not installed."

        sr = self.settings.record_sample_rate
        chunk_ms = 100
        chunk_samples = int(sr * chunk_ms / 1000)
        max_chunks = int(self.settings.record_max_seconds * 1000 / chunk_ms)
        silence_chunks_needed = max(4, int(self.settings.record_silence_seconds * 1000 / chunk_ms))
        base_threshold = self.settings.record_energy_threshold
        calib_chunks = 0 if skip_calib else 2  # Fast 0.2s ambient noise sample

        frames: list[np.ndarray] = []
        frame_rms: list[float] = []
        calib_rms: list[float] = []
        threshold = base_threshold
        heard_speech = False
        consecutive_active = 0
        total_active_chunks = 0
        silent_chunks = 0
        no_speech_timeout_chunks = int(5.0 * 1000 / chunk_ms)
        max_rms_seen = 0.0
        peak_seen = 0.0

        dev_idx, dev_name = self._current_mic_device()
        try:
            with sd.InputStream(
                samplerate=sr,
                channels=1,
                dtype="float32",
                blocksize=chunk_samples,
                device=dev_idx,
            ) as stream:
                for idx in range(max_chunks):
                    if stop_event is not None and stop_event.is_set():
                        break
                    data, _ = stream.read(chunk_samples)
                    chunk = data[:, 0].copy()
                    frames.append(chunk)
                    rms = float(np.sqrt(np.mean(np.square(chunk))))
                    peak = float(np.max(np.abs(chunk)))
                    frame_rms.append(rms)
                    max_rms_seen = max(max_rms_seen, rms)
                    peak_seen = max(peak_seen, peak)

                    if on_level is not None and idx % 2 == 0:
                        try:
                            on_level(rms)
                        except Exception:
                            pass

                    if idx < calib_chunks:
                        calib_rms.append(rms)
                        if idx == calib_chunks - 1:
                            noise_floor = float(np.median(calib_rms))
                            # Adaptive threshold so quiet laptop mics still trigger cleanly
                            threshold = max(0.0025, min(base_threshold, noise_floor * 3.0 + 0.002))
                            logger.debug(
                                "Mic calibrated [%s]: noise_floor=%.5f, threshold=%.5f",
                                dev_name,
                                noise_floor,
                                threshold,
                            )
                        continue

                    if rms >= threshold:
                        consecutive_active += 1
                        total_active_chunks += 1
                        silent_chunks = 0
                        # Require 2 consecutive active frames (~200ms) to ignore clicks/pops
                        if consecutive_active >= 2:
                            heard_speech = True
                    elif heard_speech:
                        consecutive_active = 0
                        silent_chunks += 1
                        # Give slightly more patience after a short burst so phrases aren't clipped
                        needed = silence_chunks_needed if total_active_chunks >= 5 else silence_chunks_needed + 4
                        if silent_chunks >= needed:
                            break
                    else:
                        consecutive_active = 0
                        if idx >= no_speech_timeout_chunks:
                            logger.info(
                                "No speech detected on '%s' (max_rms=%.5f, peak=%.5f, threshold=%.5f).",
                                dev_name,
                                max_rms_seen,
                                peak_seen,
                                threshold,
                            )
                            return None, (
                                f"Mic signal too quiet on '{dev_name}' (level={max_rms_seen:.4f}). "
                                "Pick another mic or check Windows mic volume in ⚙ Preferences."
                                if max_rms_seen < 0.002
                                else None
                            )
        except Exception as exc:
            logger.error("Microphone capture failed on '%s': %s", dev_name, exc)
            return None, f"Microphone unavailable ({dev_name}): {exc}"

        logger.info(
            "Captured %.1fs on '%s' (heard=%s, active_ms=%d, max_rms=%.5f, peak=%.5f, threshold=%.5f).",
            len(frames) * chunk_ms / 1000.0,
            dev_name,
            heard_speech,
            total_active_chunks * chunk_ms,
            max_rms_seen,
            peak_seen,
            threshold,
        )
        if not frames or not heard_speech or total_active_chunks < 2:
            return None, None

        # Trim leading/trailing dead silence while keeping a 200ms pad on both ends
        active_indices = [i for i, r in enumerate(frame_rms) if r >= threshold]
        if active_indices:
            start_i = max(0, active_indices[0] - 2)
            end_i = min(len(frames), active_indices[-1] + 3)
            frames = frames[start_i:end_i]

        audio = np.concatenate(frames)
        # Gentle gain normalization for quiet mics without amplifying background hiss wildly
        audio_peak = float(np.max(np.abs(audio)))
        if 0.008 < audio_peak < 0.55:
            gain = min(10.0, 0.65 / audio_peak)
            audio = np.clip(audio * gain, -1.0, 1.0)
        pcm = (np.clip(audio, -1.0, 1.0) * 32767.0).astype(np.int16).tobytes()
        wav_bytes = _pcm_to_wav_bytes(pcm, sr)
        try:
            self.settings.temp_audio_dir.mkdir(parents=True, exist_ok=True)
            (self.settings.temp_audio_dir / "last_capture.wav").write_bytes(wav_bytes)
        except OSError:
            pass
        return wav_bytes, None

    def listen_and_transcribe(
        self,
        stop_event: Any | None = None,
        skip_calib: bool = False,
        on_level: Any | None = None,
    ) -> tuple[str, str | None]:
        """Record one utterance and return (transcript, error_message)."""
        wav_bytes, rec_err = self.record_until_silence(
            stop_event=stop_event, skip_calib=skip_calib, on_level=on_level
        )
        if rec_err:
            return "", rec_err
        if not wav_bytes:
            return "", None
        return self.transcribe_wav_bytes(wav_bytes)

    def transcribe_wav_bytes(self, wav_bytes: bytes) -> tuple[str, str | None]:
        """Transcribe WAV bytes using the configured STT engine with automatic fallback."""
        engine = self.settings.stt_engine

        if engine in {"google_first", "speech_recognition"}:
            text, err = self._transcribe_sr(wav_bytes)
            if err is None:
                return text, None
            if engine == "speech_recognition":
                return "", err
            logger.info("Google STT unavailable (%s); falling back to local Whisper.", err)
            return self._transcribe_whisper(wav_bytes)

        if engine in {"faster_whisper", "auto"}:
            text, err = self._transcribe_whisper(wav_bytes)
            if err is None:
                return text, None
            if engine == "faster_whisper":
                return "", err
            logger.info("Falling back to SpeechRecognition after Whisper error: %s", err)

        return self._transcribe_sr(wav_bytes)

    def _transcribe_whisper(self, wav_bytes: bytes) -> tuple[str, str | None]:
        model = self._load_whisper()
        if model is None:
            return "", "faster-whisper is not available."

        try:
            import numpy as np

            # Decode WAV directly to float32 numpy array to bypass PyAV version issues
            with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
                raw_pcm = wf.readframes(wf.getnframes())
            audio_f32 = np.frombuffer(raw_pcm, dtype=np.int16).astype(np.float32) / 32768.0

            segments, _ = model.transcribe(
                audio_f32,
                beam_size=3,
                vad_filter=True,
                vad_parameters={"min_silence_duration_ms": 450, "threshold": 0.3},
                initial_prompt=(
                    "Hey Jarvis, Hello Jarvis. Open Chrome, VS Code, Notepad, YouTube. "
                    "What is the weather, volume up, volume down, pause music, search the web."
                ),
                language="en",
            )
            text = " ".join(seg.text.strip() for seg in segments).strip()
            logger.info("STT (whisper): %s", text)
            return text, None
        except Exception as exc:
            logger.error("Whisper transcription error: %s", exc)
            return "", f"Whisper failed: {exc}"

    def _transcribe_sr(self, wav_bytes: bytes) -> tuple[str, str | None]:
        try:
            import speech_recognition as sr
        except ImportError:
            return "", "SpeechRecognition is not installed."

        recognizer = sr.Recognizer()
        lang = getattr(self.settings, "stt_language", "en-IN") or "en-IN"
        try:
            with sr.AudioFile(io.BytesIO(wav_bytes)) as source:
                audio = recognizer.record(source)
            text = recognizer.recognize_google(audio, language=lang).strip()
            logger.info("STT (Google %s): %s", lang, text)
            return text, None
        except sr.UnknownValueError:
            logger.info("STT (Google %s): could not understand audio.", lang)
            return "", None
        except sr.RequestError as exc:
            return "", f"Online speech recognition unavailable (offline?): {exc}"
        except Exception as exc:
            return "", f"SpeechRecognition failed: {exc}"
