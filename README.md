# Jarvis AI Desktop Assistant (Windows)

A modular, local-first AI desktop assistant built in Python for Windows that responds to both **voice** (continuous wake word `"Hey Jarvis"` or `Ctrl+Space` push-to-talk) and **text** commands through a sleek floating PyQt6 overlay and system tray app.

---

## Features

- **Voice & Text Interface**
  - Continuous wake-word detection via `openwakeword` (default: `hey_jarvis`) or optional `pvporcupine`.
  - Global push-to-talk hotkey (`Ctrl+Space`) fallback and clickable **Mic** button (also interrupts speaking).
  - Speech-to-Text via local `faster-whisper` with automatic fallback to `SpeechRecognition`.
  - Natural neural Text-to-Speech via `edge-tts` (`pygame` playback) with offline `pyttsx3` fallback.
  - Frameless, draggable PyQt6 floating overlay with pulsing state orb, live transcript, text input, system tray icon, live log viewer, and preferences dialog.

- **Agentic LLM Brain (Tool Calling)**
  - Swap seamlessly between **OpenAI** (`gpt-4o-mini`), **Google Gemini** (`gemini-2.5-flash`), or local **Ollama** (`llama3.2`) via `.env`.
  - Multi-step tool execution loop with graceful error handling when API keys are missing, internet is offline, or Ollama isn't running.

- **PC Automation & System Tools**
  - Smart app discovery (custom shortcuts, aliases, `PATH`, Registry `App Paths`, Start Menu `.lnk` shortcuts, Program Files) to open/close apps safely.
  - Open websites in your preferred browser (Chrome, Edge, Firefox, Brave, Opera, or system default).
  - Volume & mute (`pycaw` with media-key fallback), screen brightness, lock screen, screenshot capture, CPU/RAM/disk/battery status, media playback controls (play/pause, next, previous, stop).
  - File search across Desktop, Documents, and Downloads, open folders in Explorer, create/list quick Markdown notes.
  - **Confirmation gate** (clicked **Approve/Cancel** banner OR spoken/typed `"yes"` / `"cancel"`) before destructive actions: deleting files (uses Recycle Bin via `send2trash`) or shutting down/restarting/sleeping the PC.

- **Live Internet Access**
  - Web search via free DuckDuckGo (`ddgs`) or optional **Tavily API**.
  - Webpage reader/scraper (`httpx` + `beautifulsoup4`).
  - Keyless weather lookup (Open-Meteo) and Wikipedia summary lookup.

- **Memory & Context**
  - Local SQLite database (`data/jarvis.db`) storing short-term conversation history, cached search results (so `"open the first link"` works naturally!), command/tool audit log, and user preferences mirrored to `data/preferences.json`.
  - Custom app shortcuts and custom voice command macros (e.g., `"work mode"`, `"morning brief"`).

---

## Project Structure

```text
jarvis-assistant/
├── main.py                  # Entry point, Qt event loop & thread-safe controller
├── config.py                # Typed Settings loaded from .env
├── .env.example             # Environment template
├── requirements.txt         # Python dependencies
├── core/
│   ├── logger.py            # Rotating file + live UI broadcast logger
│   ├── memory.py            # SQLite memory, preferences JSON mirror & search cache
│   ├── confirmation.py      # Thread-safe UI + spoken confirmation gate
│   ├── llm_agent.py         # OpenAI / Gemini / Ollama tool-calling agent
│   ├── speech_to_text.py    # VAD mic recorder + faster-whisper / SpeechRecognition
│   ├── text_to_speech.py    # edge-tts + pygame with pyttsx3 offline fallback
│   ├── wake_word.py         # openwakeword / pvporcupine background listener
│   └── hotkey.py            # Global Ctrl+Space push-to-talk hotkey
├── tools/
│   ├── __init__.py          # ToolRegistry, JSON schemas & safe execution wrapper
│   ├── app_control.py       # Smart app discovery, open/close, browser & cached links
│   ├── system_control.py    # Volume, brightness, media, lock, screenshot, status, power
│   ├── web_search.py        # ddgs/Tavily search, URL reader, weather, Wikipedia
│   └── file_tools.py        # File search, open folder, quick notes, confirmed delete
├── ui/
│   ├── theme.py             # Glassmorphic dark QSS theme & state colors
│   ├── overlay.py           # Floating overlay with pulsing orb, transcript & input
│   ├── tray.py              # System tray icon & quick-action menu
│   └── dialogs.py           # Live Log Viewer & Preferences editor
└── tests/
    └── test_smoke.py        # Config, memory, confirmation & tool registry tests
```

---

## Step-by-Step Setup (Windows)

### 1. Install Python (3.10–3.12 recommended)
If Python is not yet installed on your PC:
```powershell
winget install -e --id Python.Python.3.12
```
Restart your terminal and confirm:
```powershell
python --version
```

### 2. Create a Virtual Environment & Install Dependencies
```powershell
cd path\to\jarvis-assistant
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

> **Tip:** If you only want text mode first, you can skip `openwakeword` and `faster-whisper` until you're ready for local voice. If `keyboard` global hotkey fails on some systems, try running PowerShell as Administrator or use the **Mic** button in the overlay.

### 3. Configure `.env`
Copy `.env.example` to `.env`:
```powershell
Copy-Item .env.example .env
```
Edit `.env` and choose your LLM provider:

- **OpenAI:**
  ```env
  LLM_PROVIDER=openai
  OPENAI_API_KEY=sk-...
  OPENAI_MODEL=gpt-4o-mini
  ```
- **Google Gemini:**
  ```env
  LLM_PROVIDER=gemini
  GEMINI_API_KEY=AIza...
  GEMINI_MODEL=gemini-2.5-flash
  ```
- **Local Ollama (100% free & offline LLM):**
  1. Install [Ollama](https://ollama.com/download) and pull a tool-calling model:
     ```powershell
     ollama pull llama3.2
     ```
  2. Set in `.env`:
     ```env
     LLM_PROVIDER=ollama
     OLLAMA_BASE_URL=http://localhost:11434
     OLLAMA_MODEL=llama3.2
     ```

### 4. Run Smoke Checks & Launch Jarvis
```powershell
python -m pytest tests/test_smoke.py -v   # or: python tests/test_smoke.py
python main.py
```

---

## Example Commands

- *"Hey Jarvis, open VS Code."*
- *"Search for the best laptops under 60k."* -> *"Open the first link."*
- *"What's the weather in Bengaluru?"*
- *"Turn the volume down and pause the music."*
- *"Take a screenshot and check my CPU and battery status."*
- *"Create a note called Project Ideas with add wake word tuning."*
- *"Find my resume pdf in Downloads."*
- *"Summarize https://example.com"*
- *"Work mode"* *(expands custom macro from memory)*
- *"Delete C:\path\to\old_file.txt"* *(triggers confirmation banner + voice prompt)*
- *"Shut down the PC"* *(triggers confirmation banner + voice prompt)*

---

## Logs & Data Locations

- **Rotating logs:** `logs/jarvis.log` (also viewable live via the **Log** button in the overlay)
- **Memory database:** `data/jarvis.db`
- **Editable preferences mirror:** `data/preferences.json`
- **Quick notes:** `~/Documents/Jarvis Notes/`
- **Screenshots:** `~/Pictures/Jarvis Screenshots/`

---

## Troubleshooting

- **Wake word model download fails on first launch:** Ensure internet access once so `openwakeword` downloads its small ONNX model, or set `ENABLE_WAKE_WORD=false` and use `Ctrl+Space`.
- **Microphone not detected:** Check Windows *Settings → Privacy & Security → Microphone* and ensure Python/Terminal has mic access.
- **Volume `set` fails:** Make sure `pycaw` and `comtypes` are installed. Up/down/mute still work via Windows virtual media keys.
- **Ollama not responding:** Start the Ollama app or run `ollama serve` in a separate terminal.
