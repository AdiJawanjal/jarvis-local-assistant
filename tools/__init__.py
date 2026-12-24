"""Tool registry with JSON schema definitions and safe execution wrapper."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable

from config import Settings
from core.confirmation import ConfirmationManager
from core.logger import get_logger
from core.memory import MemoryStore

logger = get_logger("tools")


@dataclass
class ToolDefinition:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[..., dict[str, Any]]
    requires_confirmation: bool = False

    def to_openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class ToolRegistry:
    """Central registry for all callable Jarvis tools."""

    def __init__(
        self,
        settings: Settings,
        memory: MemoryStore,
        confirmation: ConfirmationManager,
    ) -> None:
        self.settings = settings
        self.memory = memory
        self.confirmation = confirmation
        self._tools: dict[str, ToolDefinition] = {}

    def register(self, tool: ToolDefinition) -> None:
        self._tools[tool.name] = tool

    def get(self, name: str) -> ToolDefinition | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return list(self._tools.keys())

    def openai_schemas(self) -> list[dict[str, Any]]:
        return [tool.to_openai_schema() for tool in self._tools.values()]

    def definitions(self) -> list[ToolDefinition]:
        return list(self._tools.values())

    def execute(self, name: str, arguments: dict[str, Any] | None = None, source: str = "agent") -> str:
        """Execute a registered tool safely and return a JSON-serialized result string."""
        args = arguments or {}
        tool = self._tools.get(name)
        if tool is None:
            msg = f"Unknown tool: {name}"
            logger.warning(msg)
            return json.dumps({"ok": False, "error": msg}, ensure_ascii=False)

        logger.info("Tool call -> %s(%s)", name, json.dumps(args, ensure_ascii=False)[:300])
        try:
            result = tool.handler(**args)
            if not isinstance(result, dict):
                result = {"ok": True, "result": result}
            status = "ok" if result.get("ok", True) else "error"
            serialized = json.dumps(result, ensure_ascii=False, default=str)
            self.memory.log_command(
                source=source,
                command=f"tool:{name}",
                tool_name=name,
                arguments=args,
                result=serialized,
                status=status,
            )
            logger.info("Tool result <- %s [%s]: %s", name, status, serialized[:240])
            return serialized
        except TypeError as exc:
            err = {"ok": False, "error": f"Invalid arguments for '{name}': {exc}"}
            logger.error("Tool arg error in %s: %s", name, exc)
            return json.dumps(err, ensure_ascii=False)
        except Exception as exc:
            err = {"ok": False, "error": f"Tool '{name}' failed: {exc}"}
            logger.exception("Tool execution failed: %s", name)
            self.memory.log_command(
                source=source,
                command=f"tool:{name}",
                tool_name=name,
                arguments=args,
                result=str(exc),
                status="exception",
            )
            return json.dumps(err, ensure_ascii=False)


def build_default_registry(
    settings: Settings,
    memory: MemoryStore,
    confirmation: ConfirmationManager,
) -> ToolRegistry:
    """Create and populate the default Jarvis tool registry."""
    from tools.app_control import register_app_tools
    from tools.file_tools import register_file_tools
    from tools.system_control import register_system_tools
    from tools.web_search import register_web_tools

    registry = ToolRegistry(settings=settings, memory=memory, confirmation=confirmation)
    register_app_tools(registry)
    register_system_tools(registry)
    register_web_tools(registry)
    register_file_tools(registry)

    # Register preference/memory management tools
    def save_preference(key: str, value: str) -> dict[str, Any]:
        allowed = {"home_city", "preferred_browser", "assistant_name", "voice"}
        norm_key = key.strip().lower()
        if norm_key not in allowed:
            return {
                "ok": False,
                "error": f"Unsupported preference '{key}'. Allowed: {', '.join(sorted(allowed))}",
            }
        memory.set_preference(norm_key, value.strip())
        return {"ok": True, "message": f"Saved preference {norm_key} = {value.strip()}."}

    def add_app_shortcut(alias: str, target: str) -> dict[str, Any]:
        memory.add_app_shortcut(alias, target)
        return {"ok": True, "message": f"Saved app shortcut '{alias}' -> '{target}'."}

    def add_custom_command(trigger: str, instruction: str) -> dict[str, Any]:
        memory.add_custom_command(trigger, instruction)
        return {"ok": True, "message": f"Saved custom command '{trigger}'."}

    registry.register(
        ToolDefinition(
            name="save_preference",
            description="Save a user preference such as home_city, preferred_browser, assistant_name, or voice.",
            parameters={
                "type": "object",
                "properties": {
                    "key": {
                        "type": "string",
                        "enum": ["home_city", "preferred_browser", "assistant_name", "voice"],
                    },
                    "value": {"type": "string", "description": "New value for the preference."},
                },
                "required": ["key", "value"],
            },
            handler=save_preference,
        )
    )
    registry.register(
        ToolDefinition(
            name="add_app_shortcut",
            description="Save a custom app alias/shortcut to remember how to launch an application.",
            parameters={
                "type": "object",
                "properties": {
                    "alias": {"type": "string", "description": "Short name the user says."},
                    "target": {"type": "string", "description": "Executable name or full path."},
                },
                "required": ["alias", "target"],
            },
            handler=add_app_shortcut,
        )
    )
    registry.register(
        ToolDefinition(
            name="add_custom_command",
            description="Create a custom voice/text macro command that expands into an instruction.",
            parameters={
                "type": "object",
                "properties": {
                    "trigger": {"type": "string", "description": "Phrase that triggers the command."},
                    "instruction": {"type": "string", "description": "Instruction Jarvis should execute."},
                },
                "required": ["trigger", "instruction"],
            },
            handler=add_custom_command,
        )
    )

    logger.info("Registered %d tools: %s", len(registry.names()), ", ".join(registry.names()))
    return registry
