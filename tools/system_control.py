"""Windows system controls: volume, brightness, lock, screenshot, status, media, power."""

from __future__ import annotations

import ctypes
import subprocess
import sys
import time
from datetime import datetime
from typing import Any

from core.logger import get_logger
from tools import ToolDefinition, ToolRegistry

logger = get_logger("tools.system")

# Windows Virtual Key codes for media & volume keys
VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_STOP = 0xB2
VK_MEDIA_PLAY_PAUSE = 0xB3
KEYEVENTF_KEYUP = 0x0002


def _send_vk(vk_code: int, presses: int = 1) -> None:
    if sys.platform != "win32":
        raise RuntimeError("Windows virtual key events are only supported on Windows.")
    user32 = ctypes.windll.user32
    for _ in range(max(1, presses)):
        user32.keybd_event(vk_code, 0, 0, 0)
        time.sleep(0.02)
        user32.keybd_event(vk_code, 0, KEYEVENTF_KEYUP, 0)
        time.sleep(0.02)


def _get_pycaw_volume_interface():
    from ctypes import POINTER, cast

    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

    devices = AudioUtilities.GetSpeakers()
    interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return cast(interface, POINTER(IAudioEndpointVolume))


def register_system_tools(registry: ToolRegistry) -> None:
    """Register Windows system control tools."""
    settings = registry.settings
    confirmation = registry.confirmation

    def set_volume(
        action: str,
        level: int | None = None,
        steps: int = 5,
    ) -> dict[str, Any]:
        act = action.strip().lower()
        # Try precise pycaw control first
        try:
            vol = _get_pycaw_volume_interface()
            if act == "mute":
                vol.SetMute(1, None)
                return {"ok": True, "action": "mute", "muted": True}
            if act == "unmute":
                vol.SetMute(0, None)
                return {"ok": True, "action": "unmute", "muted": False}
            if act == "toggle_mute":
                current = bool(vol.GetMute())
                vol.SetMute(0 if current else 1, None)
                return {"ok": True, "action": "toggle_mute", "muted": not current}
            if act == "set" and level is not None:
                clamped = max(0, min(100, int(level)))
                vol.SetMasterVolumeLevelScalar(clamped / 100.0, None)
                return {"ok": True, "action": "set", "volume_percent": clamped}
            if act == "up":
                current = vol.GetMasterVolumeLevelScalar()
                delta = max(1, min(10, steps)) * 0.05
                new_val = min(1.0, current + delta)
                vol.SetMasterVolumeLevelScalar(new_val, None)
                return {"ok": True, "action": "up", "volume_percent": round(new_val * 100)}
            if act == "down":
                current = vol.GetMasterVolumeLevelScalar()
                delta = max(1, min(10, steps)) * 0.05
                new_val = max(0.0, current - delta)
                vol.SetMasterVolumeLevelScalar(new_val, None)
                return {"ok": True, "action": "down", "volume_percent": round(new_val * 100)}
            if act == "get":
                return {
                    "ok": True,
                    "volume_percent": round(vol.GetMasterVolumeLevelScalar() * 100),
                    "muted": bool(vol.GetMute()),
                }
        except Exception as exc:
            logger.debug("pycaw unavailable (%s); falling back to media keys.", exc)

        # Fallback to Windows media keys
        if act in {"mute", "unmute", "toggle_mute"}:
            _send_vk(VK_VOLUME_MUTE)
            return {"ok": True, "action": "toggle_mute", "method": "vk_fallback"}
        if act == "up":
            _send_vk(VK_VOLUME_UP, presses=max(1, min(15, steps)))
            return {"ok": True, "action": "up", "method": "vk_fallback"}
        if act == "down":
            _send_vk(VK_VOLUME_DOWN, presses=max(1, min(15, steps)))
            return {"ok": True, "action": "down", "method": "vk_fallback"}
        return {
            "ok": False,
            "error": "Exact volume 'set'/'get' requires pycaw on Windows.",
        }

    def set_brightness(action: str, level: int | None = None, step: int = 15) -> dict[str, Any]:
        try:
            import screen_brightness_control as sbc
        except ImportError:
            return {"ok": False, "error": "screen-brightness-control is not installed."}
        except Exception as exc:
            return {"ok": False, "error": f"Brightness control unavailable: {exc}"}

        act = action.strip().lower()
        try:
            current_list = sbc.get_brightness()
            current = int(current_list[0]) if current_list else 50
            if act == "get":
                return {"ok": True, "brightness_percent": current}
            if act == "set" and level is not None:
                target = max(0, min(100, int(level)))
            elif act == "up":
                target = min(100, current + abs(step))
            elif act == "down":
                target = max(0, current - abs(step))
            else:
                return {"ok": False, "error": f"Invalid brightness action: {action}"}
            sbc.set_brightness(target)
            return {"ok": True, "brightness_percent": target}
        except Exception as exc:
            return {"ok": False, "error": f"Brightness adjustment failed: {exc}"}

    def media_control(action: str) -> dict[str, Any]:
        mapping = {
            "play": VK_MEDIA_PLAY_PAUSE,
            "pause": VK_MEDIA_PLAY_PAUSE,
            "play_pause": VK_MEDIA_PLAY_PAUSE,
            "next": VK_MEDIA_NEXT_TRACK,
            "previous": VK_MEDIA_PREV_TRACK,
            "prev": VK_MEDIA_PREV_TRACK,
            "stop": VK_MEDIA_STOP,
        }
        act = action.strip().lower()
        vk = mapping.get(act)
        if vk is None:
            return {"ok": False, "error": f"Unknown media action '{action}'."}
        _send_vk(vk)
        return {"ok": True, "action": act}

    def lock_screen() -> dict[str, Any]:
        if sys.platform != "win32":
            return {"ok": False, "error": "Lock screen is only implemented for Windows."}
        ctypes.windll.user32.LockWorkStation()
        return {"ok": True, "message": "Workstation locked."}

    def take_screenshot(label: str = "") -> dict[str, Any]:
        try:
            from PIL import ImageGrab
        except ImportError:
            return {"ok": False, "error": "Pillow is not installed."}

        settings.screenshots_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        suffix = f"_{label.strip().replace(' ', '_')}" if label.strip() else ""
        filename = f"jarvis_{ts}{suffix}.png"
        output_path = settings.screenshots_dir / filename
        img = ImageGrab.grab(all_screens=False)
        img.save(output_path)
        return {"ok": True, "path": str(output_path), "size": f"{img.width}x{img.height}"}

    def get_system_status() -> dict[str, Any]:
        try:
            import psutil
        except ImportError:
            return {"ok": False, "error": "psutil is not installed."}

        cpu = psutil.cpu_percent(interval=0.4)
        mem = psutil.virtual_memory()
        disk = psutil.disk_usage("C:\\" if sys.platform == "win32" else "/")
        battery = psutil.sensors_battery()
        bat_info: dict[str, Any] | None = None
        if battery is not None:
            bat_info = {
                "percent": round(battery.percent),
                "plugged_in": bool(battery.power_plugged),
                "secs_left": None if battery.secsleft in (-1, -2) else battery.secsleft,
            }
        return {
            "ok": True,
            "cpu_percent": cpu,
            "ram_percent": mem.percent,
            "ram_used_gb": round(mem.used / (1024**3), 1),
            "ram_total_gb": round(mem.total / (1024**3), 1),
            "disk_percent": disk.percent,
            "disk_free_gb": round(disk.free / (1024**3), 1),
            "battery": bat_info,
        }

    def power_control(action: str) -> dict[str, Any]:
        act = action.strip().lower()
        if act not in {"shutdown", "restart", "sleep"}:
            return {"ok": False, "error": f"Invalid power action '{action}'."}

        desc = f"Are you sure you want to {act} this PC?"
        approved = confirmation.request_confirmation(action=f"pc_{act}", description=desc)
        if not approved:
            return {"ok": False, "cancelled": True, "message": f"{act.title()} cancelled."}

        if sys.platform != "win32":
            return {"ok": False, "error": "Power control is only implemented for Windows."}

        if act == "shutdown":
            subprocess.Popen(["shutdown", "/s", "/t", "5"])
            return {"ok": True, "message": "Shutting down in 5 seconds."}
        if act == "restart":
            subprocess.Popen(["shutdown", "/r", "/t", "5"])
            return {"ok": True, "message": "Restarting in 5 seconds."}
        # Sleep
        subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
        return {"ok": True, "message": "Putting PC to sleep."}

    registry.register(
        ToolDefinition(
            name="set_volume",
            description="Control system speaker volume: up, down, set (0-100), mute, unmute, toggle_mute, or get.",
            parameters={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["up", "down", "set", "mute", "unmute", "toggle_mute", "get"],
                    },
                    "level": {"type": "integer", "description": "Target volume 0-100 (for action='set')."},
                    "steps": {"type": "integer", "description": "Increment steps (for up/down).", "default": 5},
                },
                "required": ["action"],
            },
            handler=set_volume,
        )
    )
    registry.register(
        ToolDefinition(
            name="set_brightness",
            description="Get or adjust screen brightness (up, down, set 0-100, get).",
            parameters={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["up", "down", "set", "get"]},
                    "level": {"type": "integer", "description": "Target brightness 0-100 (for action='set')."},
                    "step": {"type": "integer", "description": "Delta step for up/down.", "default": 15},
                },
                "required": ["action"],
            },
            handler=set_brightness,
        )
    )
    registry.register(
        ToolDefinition(
            name="media_control",
            description="Control media playback (play_pause, next, previous, stop).",
            parameters={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["play_pause", "play", "pause", "next", "previous", "stop"]}
                },
                "required": ["action"],
            },
            handler=media_control,
        )
    )
    registry.register(
        ToolDefinition(
            name="lock_screen",
            description="Lock the Windows workstation screen immediately.",
            parameters={"type": "object", "properties": {}},
            handler=lock_screen,
        )
    )
    registry.register(
        ToolDefinition(
            name="take_screenshot",
            description="Capture a screenshot of the primary monitor and save it to Pictures/Jarvis Screenshots.",
            parameters={
                "type": "object",
                "properties": {
                    "label": {"type": "string", "description": "Optional short label for filename."}
                },
            },
            handler=take_screenshot,
        )
    )
    registry.register(
        ToolDefinition(
            name="get_system_status",
            description="Get current CPU usage, RAM usage, C: disk free space, and battery status.",
            parameters={"type": "object", "properties": {}},
            handler=get_system_status,
        )
    )
    registry.register(
        ToolDefinition(
            name="power_control",
            description="Shut down, restart, or sleep the PC. ALWAYS requires explicit user confirmation.",
            parameters={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["shutdown", "restart", "sleep"]}
                },
                "required": ["action"],
            },
            handler=power_control,
            requires_confirmation=True,
        )
    )
