"""Smart Windows application discovery, launching, closing, and browser opening."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path
from typing import Any

from core.logger import get_logger
from tools import ToolDefinition, ToolRegistry

logger = get_logger("tools.app")

# Friendly app aliases -> candidate executable names or Windows URI protocols
APP_ALIASES: dict[str, list[str]] = {
    "chrome": ["chrome.exe", "chrome"],
    "google chrome": ["chrome.exe", "chrome"],
    "edge": ["msedge.exe", "msedge"],
    "microsoft edge": ["msedge.exe", "msedge"],
    "firefox": ["firefox.exe", "firefox"],
    "brave": ["brave.exe", "brave"],
    "opera": ["opera.exe", "opera"],
    "vs code": ["code.cmd", "code.exe", "code"],
    "vscode": ["code.cmd", "code.exe", "code"],
    "visual studio code": ["code.cmd", "code.exe", "code"],
    "code": ["code.cmd", "code.exe", "code"],
    "notepad": ["notepad.exe"],
    "notepad++": ["notepad++.exe"],
    "calculator": ["calc.exe"],
    "calc": ["calc.exe"],
    "paint": ["mspaint.exe"],
    "explorer": ["explorer.exe"],
    "file explorer": ["explorer.exe"],
    "cmd": ["cmd.exe"],
    "command prompt": ["cmd.exe"],
    "powershell": ["powershell.exe"],
    "terminal": ["wt.exe", "powershell.exe"],
    "windows terminal": ["wt.exe"],
    "task manager": ["taskmgr.exe"],
    "control panel": ["control.exe"],
    "settings": ["ms-settings:"],
    "windows settings": ["ms-settings:"],
    "spotify": ["Spotify.exe", "spotify"],
    "discord": ["Discord.exe", "discord"],
    "slack": ["slack.exe", "slack"],
    "telegram": ["Telegram.exe"],
    "whatsapp": ["whatsapp:"],
    "vlc": ["vlc.exe"],
    "word": ["WINWORD.EXE"],
    "excel": ["EXCEL.EXE"],
    "powerpoint": ["POWERPNT.EXE"],
    "outlook": ["OUTLOOK.EXE"],
    "snipping tool": ["SnippingTool.exe"],
    "steam": ["steam.exe"],
    "obs": ["obs64.exe"],
}

# Process names that should never be forcibly killed blindly
PROTECTED_PROCESSES = {
    "system",
    "csrss.exe",
    "wininit.exe",
    "winlogon.exe",
    "services.exe",
    "lsass.exe",
    "svchost.exe",
    "smss.exe",
    "explorer.exe",
    "dwm.exe",
}


def _registry_app_path(exe_name: str) -> str | None:
    """Look up an executable in Windows Registry `App Paths`."""
    if sys.platform != "win32":
        return None
    import winreg

    subkey = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, subkey) as key:
                value, _ = winreg.QueryValueEx(key, "")
                if value and Path(value.strip('"')).exists():
                    return value.strip('"')
        except OSError:
            continue
    return None


def _search_start_menu(query: str) -> Path | None:
    """Search Windows Start Menu `.lnk` shortcuts matching the requested app name."""
    if sys.platform != "win32":
        return None
    q = query.lower().strip()
    roots = [
        Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs",
        Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData"))
        / r"Microsoft\Windows\Start Menu\Programs",
    ]
    exact_match: Path | None = None
    partial_match: Path | None = None
    for root in roots:
        if not root.exists():
            continue
        try:
            for lnk in root.rglob("*.lnk"):
                stem = lnk.stem.lower()
                if "uninstall" in stem:
                    continue
                if stem == q:
                    exact_match = lnk
                    break
                if q in stem and partial_match is None:
                    partial_match = lnk
        except OSError:
            continue
        if exact_match:
            break
    return exact_match or partial_match


def _search_program_dirs(exe_candidates: list[str]) -> Path | None:
    """Scan common Windows install folders (shallow) for matching executables."""
    if sys.platform != "win32":
        return None
    lower_names = {c.lower() for c in exe_candidates if not c.endswith(":")}
    if not lower_names:
        return None
    roots = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs",
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")),
        Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")),
    ]
    for root in roots:
        if not root.exists():
            continue
        try:
            for child in root.iterdir():
                if not child.is_dir():
                    continue
                # Check depth 1 and 2 only so discovery stays fast
                for candidate_dir in (child, child / "bin", child / "Application"):
                    if not candidate_dir.exists():
                        continue
                    for name in lower_names:
                        target = candidate_dir / name
                        if target.exists():
                            return target
        except OSError:
            continue
    return None


def _discover_app_target(app_name: str, custom_shortcuts: dict[str, str]) -> str | None:
    """Resolve a human-friendly app name to an executable path, shortcut, or URI."""
    normalized = app_name.strip().lower()

    # 1. Exact path provided
    direct_path = Path(app_name.strip('"')).expanduser()
    if direct_path.exists():
        return str(direct_path)

    # 2. User custom shortcut
    if normalized in custom_shortcuts:
        shortcut_target = custom_shortcuts[normalized]
        if shortcut_target.endswith(":"):
            return shortcut_target
        found = shutil.which(shortcut_target)
        if found:
            return found
        if Path(shortcut_target).exists():
            return shortcut_target
        return shortcut_target

    # 3. Built-in aliases
    candidates = list(APP_ALIASES.get(normalized, []))
    if normalized not in candidates:
        candidates.append(f"{normalized}.exe")
        candidates.append(normalized)

    for candidate in candidates:
        if candidate.endswith(":"):
            return candidate
        which_hit = shutil.which(candidate)
        if which_hit:
            return which_hit
        reg_hit = _registry_app_path(candidate)
        if reg_hit:
            return reg_hit

    # 4. Start Menu shortcuts
    lnk = _search_start_menu(normalized)
    if lnk is not None:
        return str(lnk)

    # 5. Common Program Files / LocalAppData\Programs scan
    prog_hit = _search_program_dirs(candidates)
    if prog_hit is not None:
        return str(prog_hit)

    return None


def _launch_target(target: str) -> None:
    """Launch a resolved executable, `.lnk` shortcut, or URI protocol on Windows."""
    if sys.platform == "win32":
        if target.endswith(":"):
            os.startfile(target)  # type: ignore[attr-defined]
            return
        if target.lower().endswith(".lnk"):
            os.startfile(target)  # type: ignore[attr-defined]
            return
        subprocess.Popen(
            [target],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            shell=target.lower().endswith((".cmd", ".bat")),
            creationflags=getattr(subprocess, "DETACHED_PROCESS", 0),
        )
    else:
        subprocess.Popen([target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _open_url_in_browser(url: str, preferred_browser: str = "default") -> dict[str, Any]:
    target_url = url.strip()
    if not target_url.startswith(("http://", "https://")):
        target_url = f"https://{target_url}"

    browser = preferred_browser.strip().lower()
    if browser and browser != "default":
        browser_exe_map = {
            "chrome": "chrome.exe",
            "edge": "msedge.exe",
            "firefox": "firefox.exe",
            "brave": "brave.exe",
            "opera": "opera.exe",
        }
        exe = browser_exe_map.get(browser)
        if exe:
            path = shutil.which(exe) or _registry_app_path(exe)
            if path:
                subprocess.Popen([path, target_url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return {"ok": True, "url": target_url, "browser": browser}

    webbrowser.open(target_url, new=2)
    return {"ok": True, "url": target_url, "browser": "default"}


def register_app_tools(registry: ToolRegistry) -> None:
    """Register application & browser tools on the registry."""
    memory = registry.memory
    settings = registry.settings

    def open_app(app_name: str) -> dict[str, Any]:
        shortcuts = memory.get_preference("custom_app_shortcuts", {})
        if not isinstance(shortcuts, dict):
            shortcuts = {}
        target = _discover_app_target(app_name, shortcuts)
        if not target:
            return {
                "ok": False,
                "error": (
                    f"Could not find '{app_name}' on this PC. "
                    "You can add a custom path with add_app_shortcut."
                ),
            }
        try:
            _launch_target(target)
            return {"ok": True, "app": app_name, "launched": target}
        except OSError as exc:
            return {"ok": False, "error": f"Failed to launch '{app_name}': {exc}"}

    def close_app(app_name: str) -> dict[str, Any]:
        try:
            import psutil
        except ImportError:
            return {"ok": False, "error": "psutil is not installed."}

        q = app_name.strip().lower().replace(".exe", "")
        alias_targets = [
            c.lower().replace(".exe", "") for c in APP_ALIASES.get(q, [q])
        ]
        if any(f"{t}.exe" in PROTECTED_PROCESSES for t in alias_targets):
            return {
                "ok": False,
                "error": f"Refusing to close protected Windows process '{app_name}'.",
            }

        matched = []
        for proc in psutil.process_iter(["pid", "name"]):
            try:
                pname = (proc.info["name"] or "").lower()
                pstem = pname.replace(".exe", "")
                if pstem in alias_targets or q in pstem:
                    if pname not in PROTECTED_PROCESSES:
                        matched.append(proc)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        if not matched:
            return {"ok": False, "error": f"No running app matched '{app_name}'."}

        closed_count = 0
        for proc in matched:
            try:
                proc.terminate()
                closed_count += 1
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        _, alive = psutil.wait_procs(matched, timeout=3)
        for proc in alive:
            try:
                proc.kill()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

        return {
            "ok": True,
            "app": app_name,
            "closed_processes": closed_count,
            "force_killed": len(alive),
        }

    def list_running_apps(limit: int = 20) -> dict[str, Any]:
        try:
            import psutil
        except ImportError:
            return {"ok": False, "error": "psutil is not installed."}

        apps: dict[str, int] = {}
        for proc in psutil.process_iter(["name", "memory_info"]):
            try:
                name = proc.info["name"] or ""
                if not name or name.lower() in PROTECTED_PROCESSES:
                    continue
                apps[name] = apps.get(name, 0) + 1
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        sorted_apps = sorted(apps.items(), key=lambda kv: kv[0].lower())[: max(1, limit)]
        return {
            "ok": True,
            "running": [{"name": k, "instances": v} for k, v in sorted_apps],
        }

    def open_website(url: str, browser: str = "") -> dict[str, Any]:
        chosen = browser or str(
            memory.get_preference("preferred_browser", settings.preferred_browser)
        )
        return _open_url_in_browser(url, preferred_browser=chosen)

    def open_search_result(index: int = 1, browser: str = "") -> dict[str, Any]:
        item = memory.get_search_result(int(index))
        if not item:
            return {
                "ok": False,
                "error": f"No cached search result at position {index}. Run a web search first.",
            }
        chosen = browser or str(
            memory.get_preference("preferred_browser", settings.preferred_browser)
        )
        res = _open_url_in_browser(item["url"], preferred_browser=chosen)
        res["title"] = item["title"]
        res["position"] = index
        return res

    registry.register(
        ToolDefinition(
            name="open_app",
            description="Open a Windows desktop application by name using smart discovery (aliases, PATH, Registry, Start Menu, Program Files).",
            parameters={
                "type": "object",
                "properties": {
                    "app_name": {
                        "type": "string",
                        "description": "Name of the app to open (e.g., 'Chrome', 'VS Code', 'Notepad', 'Spotify').",
                    }
                },
                "required": ["app_name"],
            },
            handler=open_app,
        )
    )
    registry.register(
        ToolDefinition(
            name="close_app",
            description="Close a running Windows application by name.",
            parameters={
                "type": "object",
                "properties": {
                    "app_name": {
                        "type": "string",
                        "description": "Name of the app/process to close (e.g., 'Notepad', 'Chrome').",
                    }
                },
                "required": ["app_name"],
            },
            handler=close_app,
        )
    )
    registry.register(
        ToolDefinition(
            name="list_running_apps",
            description="List currently running non-system applications on the PC.",
            parameters={
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "Maximum number of apps to return.", "default": 20}
                },
            },
            handler=list_running_apps,
        )
    )
    registry.register(
        ToolDefinition(
            name="open_website",
            description="Open a website URL in the user's preferred browser or a specific browser.",
            parameters={
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "Full URL or domain (e.g., 'https://youtube.com')."},
                    "browser": {
                        "type": "string",
                        "description": "Optional browser override: default, chrome, edge, firefox, brave, opera.",
                    },
                },
                "required": ["url"],
            },
            handler=open_website,
        )
    )
    registry.register(
        ToolDefinition(
            name="open_search_result",
            description="Open a numbered link from the most recent web search (e.g., index=1 for 'open the first link').",
            parameters={
                "type": "object",
                "properties": {
                    "index": {"type": "integer", "description": "1-based result index.", "default": 1},
                    "browser": {"type": "string", "description": "Optional browser override."},
                },
            },
            handler=open_search_result,
        )
    )
