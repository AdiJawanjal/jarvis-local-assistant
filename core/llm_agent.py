"""Unified multi-provider LLM agent with structured tool/function calling.

Supports:
- OpenAI (`openai` SDK, including custom OpenAI-compatible base URLs)
- Google Gemini (`google-genai` SDK)
- Local Ollama (native `/api/chat` REST endpoint via `httpx`)
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Callable

import httpx

from config import Settings
from core.logger import get_logger
from core.memory import MemoryStore
from tools import ToolRegistry

logger = get_logger("agent")

StatusCallback = Callable[[str], None]  # Optional UI status updates (e.g., "Calling web_search...")


class LLMAgent:
    """Agentic brain managing conversation context, system prompt, and tool loops."""

    def __init__(
        self,
        settings: Settings,
        memory: MemoryStore,
        registry: ToolRegistry,
    ) -> None:
        self.settings = settings
        self.memory = memory
        self.registry = registry
        # Cached SDK clients reuse HTTP/TLS connections for much faster replies
        self._openai_client: Any = None
        self._gemini_client: Any = None
        self._gemini_tools: Any = None

    def build_system_prompt(self) -> str:
        prefs = self.memory.get_all_preferences()
        name = prefs.get("assistant_name", self.settings.assistant_name)
        home_city = prefs.get("home_city", self.settings.home_city)
        browser = prefs.get("preferred_browser", self.settings.preferred_browser)
        now_str = datetime.now().strftime("%A, %B %d, %Y %I:%M %p")

        search_cache = self.memory.get_all_search_results()
        search_block = ""
        if search_cache:
            lines = [f"  {r['position']}. {r['title']} ({r['url']})" for r in search_cache[:5]]
            search_block = (
                "\nMost recent web search results (for follow-up commands like 'open the first link'):\n"
                + "\n".join(lines)
                + "\n"
            )

        return (
            f"You are {name}, a fast, helpful, witty local AI desktop assistant running on Windows.\n"
            f"Current local date & time: {now_str}\n"
            f"User home city: {home_city}\n"
            f"User preferred browser: {browser}\n"
            f"{search_block}\n"
            "Rules:\n"
            "1. Use the provided tools whenever the user asks to open/close apps, browse websites, "
            "adjust volume/brightness, take screenshots, check PC status, control media, search/read the web, "
            "check weather/Wikipedia, manage files/notes, or update preferences.\n"
            "2. Keep responses concise and natural for spoken voice output (1-3 crisp sentences when possible). "
            "Avoid markdown tables, raw URLs, or excessive bullet lists unless specifically asked.\n"
            "3. For destructive actions (deleting files, shutdown/restart/sleep), call the tool directly — "
            "the built-in confirmation gate will ask the user before executing.\n"
            "4. Never fabricate live data or claim an action succeeded if the tool returned an error.\n"
            "5. If a tool fails due to offline internet, missing app, or cancelled confirmation, explain briefly and politely.\n"
            "6. If the user's message looks like a garbled/nonsensical single-word voice mishearing (e.g., 'Opposed?' with no question), "
            "do NOT call web_search — politely ask them to repeat it."
        )

    def run(
        self,
        user_input: str,
        source: str = "text",
        on_status: StatusCallback | None = None,
    ) -> str:
        """Process a user command through the configured LLM with tool execution."""
        raw_text = user_input.strip()
        if not raw_text:
            return ""

        # Expand custom voice macro commands saved in memory
        expanded = self.memory.resolve_custom_command(raw_text)
        effective_input = expanded if expanded else raw_text
        if expanded:
            logger.info("Expanded custom command '%s' -> '%s'", raw_text, expanded)

        self.memory.add_message("user", raw_text, {"source": source})
        self.memory.log_command(source=source, command=raw_text, status="received")

        ready, reason = self.settings.validate_llm()
        if not ready:
            logger.warning("LLM not configured: %s", reason)
            self.memory.add_message("assistant", reason, {"error": True})
            return reason

        history = self.memory.get_recent_messages(limit=self.settings.max_history_messages)
        # Ensure the latest user turn uses the expanded text if a macro matched
        if history and expanded:
            history[-1]["content"] = effective_input

        try:
            provider = self.settings.llm_provider
            if provider == "openai":
                reply = self._run_openai(history, on_status)
            elif provider == "gemini":
                reply = self._run_gemini(history, on_status)
            elif provider == "ollama":
                reply = self._run_ollama(history, on_status)
            else:
                reply = f"Unsupported LLM provider: {provider}"
        except httpx.ConnectError:
            if self.settings.llm_provider == "ollama":
                reply = (
                    f"I couldn't reach Ollama at {self.settings.ollama_base_url}. "
                    "Make sure Ollama is running (`ollama serve`)."
                )
            else:
                reply = "I couldn't connect to the AI service. Please check your internet connection."
            logger.error("Connection error in LLM agent (%s)", self.settings.llm_provider)
        except Exception as exc:
            logger.exception("LLM agent failed (%s)", self.settings.llm_provider)
            reply = f"Sorry, I hit an error while thinking: {exc}"

        reply = reply.strip() or "Done."
        self.memory.add_message("assistant", reply, {"provider": self.settings.llm_provider})
        return reply

    # ------------------------------------------------------------------
    # OpenAI (and OpenAI-compatible endpoints)
    # ------------------------------------------------------------------
    def _run_openai(
        self,
        history: list[dict[str, Any]],
        on_status: StatusCallback | None,
    ) -> str:
        try:
            from openai import OpenAI
        except ImportError:
            return "The `openai` package is not installed. Run `pip install openai`."

        if self._openai_client is None:
            client_kwargs: dict[str, Any] = {
                "api_key": self.settings.openai_api_key,
                "timeout": float(self.settings.llm_timeout_seconds),
            }
            if self.settings.openai_base_url:
                client_kwargs["base_url"] = self.settings.openai_base_url
            self._openai_client = OpenAI(**client_kwargs)
        client = self._openai_client

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self.build_system_prompt()}
        ]
        for msg in history:
            if msg["role"] in {"user", "assistant"}:
                messages.append({"role": msg["role"], "content": msg["content"]})

        tools = self.registry.openai_schemas()

        for _ in range(self.settings.llm_max_tool_iterations):
            resp = client.chat.completions.create(
                model=self.settings.openai_model,
                messages=messages,
                tools=tools,
                tool_choice="auto",
                temperature=0.4,
            )
            choice = resp.choices[0].message
            if not choice.tool_calls:
                return choice.content or ""

            messages.append(
                {
                    "role": "assistant",
                    "content": choice.content or "",
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.function.name,
                                "arguments": tc.function.arguments,
                            },
                        }
                        for tc in choice.tool_calls
                    ],
                }
            )

            for tc in choice.tool_calls:
                fn_name = tc.function.name
                try:
                    fn_args = json.loads(tc.function.arguments or "{}")
                except json.JSONDecodeError:
                    fn_args = {}
                if on_status:
                    on_status(f"Running {fn_name}...")
                result_str = self.registry.execute(fn_name, fn_args, source="openai")
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": result_str,
                    }
                )

        return "I completed several steps, let me know if you need anything else."

    # ------------------------------------------------------------------
    # Google Gemini (`google-genai` SDK)
    # ------------------------------------------------------------------
    def _run_gemini(
        self,
        history: list[dict[str, Any]],
        on_status: StatusCallback | None,
    ) -> str:
        try:
            from google import genai
            from google.genai import types
        except ImportError:
            return "The `google-genai` package is not installed. Run `pip install google-genai`."

        if self._gemini_client is None:
            self._gemini_client = genai.Client(api_key=self.settings.gemini_api_key)
            declarations = [
                types.FunctionDeclaration(
                    name=t.name,
                    description=t.description,
                    parameters=t.parameters,
                )
                for t in self.registry.definitions()
            ]
            self._gemini_tools = [types.Tool(function_declarations=declarations)]

        client = self._gemini_client
        tool_config = self._gemini_tools

        contents: list[Any] = []
        for msg in history:
            role = "user" if msg["role"] == "user" else "model"
            contents.append(
                types.Content(
                    role=role,
                    parts=[types.Part.from_text(text=msg["content"])],
                )
            )

        config = types.GenerateContentConfig(
            system_instruction=self.build_system_prompt(),
            tools=tool_config,
            temperature=0.4,
        )

        for _ in range(self.settings.llm_max_tool_iterations):
            response = client.models.generate_content(
                model=self.settings.gemini_model,
                contents=contents,
                config=config,
            )
            function_calls = getattr(response, "function_calls", None)
            if not function_calls:
                return getattr(response, "text", "") or ""

            # Append model turn with its function calls
            model_content = response.candidates[0].content
            contents.append(model_content)

            response_parts: list[Any] = []
            for fc in function_calls:
                fn_name = fc.name
                fn_args = dict(fc.args) if fc.args else {}
                if on_status:
                    on_status(f"Running {fn_name}...")
                result_str = self.registry.execute(fn_name, fn_args, source="gemini")
                try:
                    parsed = json.loads(result_str)
                except json.JSONDecodeError:
                    parsed = {"result": result_str}
                response_parts.append(
                    types.Part.from_function_response(name=fn_name, response=parsed)
                )

            contents.append(types.Content(role="user", parts=response_parts))

        return "I finished those actions. Anything else?"

    # ------------------------------------------------------------------
    # Local Ollama (native `/api/chat` with tool calling)
    # ------------------------------------------------------------------
    def _run_ollama(
        self,
        history: list[dict[str, Any]],
        on_status: StatusCallback | None,
    ) -> str:
        endpoint = f"{self.settings.ollama_base_url}/api/chat"
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self.build_system_prompt()}
        ]
        for msg in history:
            if msg["role"] in {"user", "assistant"}:
                messages.append({"role": msg["role"], "content": msg["content"]})

        tools = self.registry.openai_schemas()

        for _ in range(self.settings.llm_max_tool_iterations):
            payload = {
                "model": self.settings.ollama_model,
                "messages": messages,
                "tools": tools,
                "stream": False,
                "options": {"temperature": 0.4},
            }
            resp = httpx.post(
                endpoint,
                json=payload,
                timeout=float(self.settings.llm_timeout_seconds),
            )
            resp.raise_for_status()
            data = resp.json()
            assistant_msg = data.get("message") or {}
            tool_calls = assistant_msg.get("tool_calls") or []

            if not tool_calls:
                return assistant_msg.get("content", "")

            messages.append(assistant_msg)
            for tc in tool_calls:
                fn_info = tc.get("function") or {}
                fn_name = fn_info.get("name", "")
                fn_args = fn_info.get("arguments") or {}
                if isinstance(fn_args, str):
                    try:
                        fn_args = json.loads(fn_args)
                    except json.JSONDecodeError:
                        fn_args = {}
                if on_status:
                    on_status(f"Running {fn_name}...")
                result_str = self.registry.execute(fn_name, fn_args, source="ollama")
                messages.append({"role": "tool", "content": result_str})

        return "All requested steps are complete."
