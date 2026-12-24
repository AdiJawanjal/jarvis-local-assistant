"""Centralized configuration loader for Jarvis AI Desktop Assistant."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - optional at early import time
    load_dotenv = None


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
LOGS_DIR = BASE_DIR / "logs"
TEMP_AUDIO_DIR = DATA_DIR / "temp_audio"


def _load_env_file() -> None:
    env_path = BASE_DIR / ".env"
    if load_dotenv is not None and env_path.exists():
        load_dotenv(dotenv_path=env_path, override=False)


def _env_str(key: str, default: str = "") -> str:
    val = os.getenv(key)
    return val.strip() if val is not None and val.strip() != "" else default


def _env_bool(key: str, default: bool = False) -> bool:
    val = os.getenv(key)
    if val is None or val.strip() == "":
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(key: str, default: int) -> int:
    val = os.getenv(key)
    if val is None or val.strip() == "":
        return default
    try:
        return int(val.strip())
    except ValueError:
        return default


def _env_float(key: str, default: float) -> float:
    val = os.getenv(key)
    if val is None or val.strip() == "":
        return default
    try:
        return float(val.strip())
    except ValueError:
        return default


@dataclass
class Settings:
    """Application settings loaded from `.env` and environment variables."""

    # Paths
    base_dir: Path = BASE_DIR
    data_dir: Path = DATA_DIR
    logs_dir: Path = LOGS_DIR
    temp_audio_dir: Path = TEMP_AUDIO_DIR
    db_path: Path = DATA_DIR / "jarvis.db"
    preferences_json_path: Path = DATA_DIR / "preferences.json"
    notes_dir: Path = field(
        default_factory=lambda: Path.home() / "Documents" / "Jarvis Notes"
    )
    screenshots_dir: Path = field(
        default_factory=lambda: Path.home() / "Pictures" / "Jarvis Screenshots"
    )

    # Identity & preferences defaults
    assistant_name: str = "Jarvis"
    home_city: str = "Bengaluru"
    preferred_browser: str = "default"

    # LLM settings
    llm_provider: Literal["openai", "gemini", "ollama"] = "openai"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    openai_base_url: str = ""

    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"

    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2"

    llm_max_tool_iterations: int = 6
    llm_timeout_seconds: int = 45
    max_history_messages: int = 24

    # Wake word & hotkey
    enable_wake_word: bool = True
    wake_word_engine: Literal["openwakeword", "porcupine", "none"] = "openwakeword"
    wake_word_model: str = "hey_jarvis"
    wake_word_threshold: float = 0.5
    porcupine_access_key: str = ""

    enable_hotkey: bool = True
    push_to_talk_hotkey: str = "ctrl+space"

    # STT
    stt_engine: Literal["google_first", "faster_whisper", "speech_recognition", "auto"] = "google_first"
    stt_language: str = "en-IN"
    mic_device: str = ""  # Empty = OS default; or device index / name substring
    whisper_model_size: str = "base.en"
    whisper_device: str = "auto"
    whisper_compute_type: str = "int8"
    record_sample_rate: int = 16000
    record_silence_seconds: float = 0.8
    record_max_seconds: float = 12.0
    record_energy_threshold: float = 0.004

    # TTS
    tts_enabled: bool = True
    tts_engine: Literal["edge_tts", "pyttsx3", "auto"] = "auto"
    edge_tts_voice: str = "en-GB-RyanNeural"
    edge_tts_rate: str = "+10%"
    pyttsx3_rate: int = 195

    # Web search
    tavily_api_key: str = ""
    search_max_results: int = 5

    # UI
    start_hidden_in_tray: bool = False
    overlay_always_on_top: bool = True
    overlay_opacity: float = 0.95

    # Logging & safety
    log_level: str = "INFO"
    confirmation_timeout_seconds: int = 30

    def ensure_dirs(self) -> None:
        """Create required runtime directories if they do not exist."""
        for folder in (
            self.data_dir,
            self.logs_dir,
            self.temp_audio_dir,
        ):
            folder.mkdir(parents=True, exist_ok=True)
        for folder in (self.notes_dir, self.screenshots_dir):
            try:
                folder.mkdir(parents=True, exist_ok=True)
            except OSError:
                # Defer external user-folder creation until the tool actually runs
                pass

    @property
    def active_model_label(self) -> str:
        """Human-readable label for the currently configured LLM."""
        if self.llm_provider == "openai":
            return f"OpenAI / {self.openai_model}"
        if self.llm_provider == "gemini":
            return f"Gemini / {self.gemini_model}"
        return f"Ollama / {self.ollama_model}"

    def validate_llm(self) -> tuple[bool, str]:
        """Return (is_ready, message) for the configured LLM provider."""
        if self.llm_provider == "openai":
            if not self.openai_api_key or self.openai_api_key.startswith("your-"):
                return (
                    False,
                    "OPENAI_API_KEY is missing in .env. Switch LLM_PROVIDER to ollama or add your key.",
                )
            return True, "OpenAI configured"
        if self.llm_provider == "gemini":
            if not self.gemini_api_key or self.gemini_api_key.startswith("your-"):
                return (
                    False,
                    "GEMINI_API_KEY is missing in .env. Switch LLM_PROVIDER to ollama or add your key.",
                )
            return True, "Gemini configured"
        if self.llm_provider == "ollama":
            return True, f"Ollama endpoint: {self.ollama_base_url}"
        return False, f"Unknown LLM_PROVIDER: {self.llm_provider}"


def load_settings() -> Settings:
    """Load settings from `.env` and environment variables."""
    _load_env_file()

    notes_raw = _env_str("NOTES_DIR")
    screenshots_raw = _env_str("SCREENSHOTS_DIR")

    provider = _env_str("LLM_PROVIDER", "openai").lower()
    if provider not in {"openai", "gemini", "ollama"}:
        provider = "openai"

    wake_engine = _env_str("WAKE_WORD_ENGINE", "openwakeword").lower()
    if wake_engine not in {"openwakeword", "porcupine", "none"}:
        wake_engine = "openwakeword"

    stt_engine = _env_str("STT_ENGINE", "google_first").lower()
    if stt_engine not in {"google_first", "faster_whisper", "speech_recognition", "auto"}:
        stt_engine = "google_first"

    tts_engine = _env_str("TTS_ENGINE", "auto").lower()
    if tts_engine not in {"edge_tts", "pyttsx3", "auto"}:
        tts_engine = "auto"

    settings = Settings(
        notes_dir=Path(notes_raw).expanduser()
        if notes_raw
        else Path.home() / "Documents" / "Jarvis Notes",
        screenshots_dir=Path(screenshots_raw).expanduser()
        if screenshots_raw
        else Path.home() / "Pictures" / "Jarvis Screenshots",
        assistant_name=_env_str("ASSISTANT_NAME", "Jarvis"),
        home_city=_env_str("HOME_CITY", "Bengaluru"),
        preferred_browser=_env_str("PREFERRED_BROWSER", "default").lower(),
        llm_provider=provider,  # type: ignore[arg-type]
        openai_api_key=_env_str("OPENAI_API_KEY"),
        openai_model=_env_str("OPENAI_MODEL", "gpt-4o-mini"),
        openai_base_url=_env_str("OPENAI_BASE_URL"),
        gemini_api_key=_env_str("GEMINI_API_KEY"),
        gemini_model=_env_str("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        ollama_base_url=_env_str("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/"),
        ollama_model=_env_str("OLLAMA_MODEL", "llama3.2"),
        llm_max_tool_iterations=max(1, _env_int("LLM_MAX_TOOL_ITERATIONS", 6)),
        llm_timeout_seconds=max(5, _env_int("LLM_TIMEOUT_SECONDS", 45)),
        max_history_messages=max(4, _env_int("MAX_HISTORY_MESSAGES", 24)),
        enable_wake_word=_env_bool("ENABLE_WAKE_WORD", True),
        wake_word_engine=wake_engine,  # type: ignore[arg-type]
        wake_word_model=_env_str("WAKE_WORD_MODEL", "hey_jarvis"),
        wake_word_threshold=_env_float("WAKE_WORD_THRESHOLD", 0.5),
        porcupine_access_key=_env_str("PORCUPINE_ACCESS_KEY"),
        enable_hotkey=_env_bool("ENABLE_HOTKEY", True),
        push_to_talk_hotkey=_env_str("PUSH_TO_TALK_HOTKEY", "ctrl+space").lower(),
        stt_engine=stt_engine,  # type: ignore[arg-type]
        stt_language=_env_str("STT_LANGUAGE", "en-IN"),
        mic_device=_env_str("MIC_DEVICE", ""),
        whisper_model_size=_env_str("WHISPER_MODEL_SIZE", "base.en"),
        whisper_device=_env_str("WHISPER_DEVICE", "auto"),
        whisper_compute_type=_env_str("WHISPER_COMPUTE_TYPE", "int8"),
        record_sample_rate=_env_int("RECORD_SAMPLE_RATE", 16000),
        record_silence_seconds=_env_float("RECORD_SILENCE_SECONDS", 0.8),
        record_max_seconds=_env_float("RECORD_MAX_SECONDS", 12.0),
        record_energy_threshold=_env_float("RECORD_ENERGY_THRESHOLD", 0.004),
        tts_enabled=_env_bool("TTS_ENABLED", True),
        tts_engine=tts_engine,  # type: ignore[arg-type]
        edge_tts_voice=_env_str("EDGE_TTS_VOICE", "en-GB-RyanNeural"),
        edge_tts_rate=_env_str("EDGE_TTS_RATE", "+10%"),
        pyttsx3_rate=_env_int("PYTTSX3_RATE", 195),
        tavily_api_key=_env_str("TAVILY_API_KEY"),
        search_max_results=max(1, min(10, _env_int("SEARCH_MAX_RESULTS", 5))),
        start_hidden_in_tray=_env_bool("START_HIDDEN_IN_TRAY", False),
        overlay_always_on_top=_env_bool("OVERLAY_ALWAYS_ON_TOP", True),
        overlay_opacity=max(0.4, min(1.0, _env_float("OVERLAY_OPACITY", 0.95))),
        log_level=_env_str("LOG_LEVEL", "INFO").upper(),
        confirmation_timeout_seconds=max(10, _env_int("CONFIRMATION_TIMEOUT_SECONDS", 30)),
    )
    settings.ensure_dirs()
    return settings
