"""Safe local file tools: search user folders, open folders, quick notes, confirm-gated delete."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from core.logger import get_logger
from tools import ToolDefinition, ToolRegistry

logger = get_logger("tools.files")

FOLDER_ALIASES: dict[str, Path] = {
    "desktop": Path.home() / "Desktop",
    "documents": Path.home() / "Documents",
    "docs": Path.home() / "Documents",
    "downloads": Path.home() / "Downloads",
    "pictures": Path.home() / "Pictures",
    "music": Path.home() / "Music",
    "videos": Path.home() / "Videos",
    "home": Path.home(),
}


def _resolve_folder(folder: str, notes_dir: Path) -> Path:
    key = folder.strip().lower()
    if key in {"notes", "jarvis notes"}:
        return notes_dir
    if key in FOLDER_ALIASES:
        return FOLDER_ALIASES[key]
    return Path(folder).expanduser()


def _sanitize_filename(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*]+', "_", name.strip())
    return cleaned[:80] or f"note_{datetime.now().strftime('%Y%m%d_%H%M%S')}"


def register_file_tools(registry: ToolRegistry) -> None:
    """Register local file management and quick-note tools."""
    settings = registry.settings
    confirmation = registry.confirmation

    def search_files(
        query: str,
        folder: str = "all",
        max_results: int = 12,
    ) -> dict[str, Any]:
        q = query.strip().lower()
        if not q:
            return {"ok": False, "error": "Search query cannot be empty."}

        if folder.strip().lower() == "all":
            search_roots = [
                FOLDER_ALIASES["desktop"],
                FOLDER_ALIASES["documents"],
                FOLDER_ALIASES["downloads"],
            ]
        else:
            target = _resolve_folder(folder, settings.notes_dir)
            if not target.exists():
                return {"ok": False, "error": f"Folder not found: {target}"}
            search_roots = [target]

        matches: list[dict[str, Any]] = []
        visited = 0
        max_visited = 15000
        for root in search_roots:
            if not root.exists():
                continue
            for dirpath, dirnames, filenames in os.walk(root):
                # Skip noisy hidden/build directories
                dirnames[:] = [
                    d for d in dirnames if not d.startswith(".") and d not in {"node_modules", "__pycache__", "venv", ".venv"}
                ]
                for fname in filenames:
                    visited += 1
                    if visited > max_visited:
                        break
                    if q in fname.lower():
                        full_path = Path(dirpath) / fname
                        try:
                            size_kb = round(full_path.stat().st_size / 1024, 1)
                        except OSError:
                            size_kb = 0.0
                        matches.append(
                            {
                                "name": fname,
                                "path": str(full_path),
                                "size_kb": size_kb,
                            }
                        )
                        if len(matches) >= max(1, min(30, max_results)):
                            return {"ok": True, "query": query, "matches": matches}
                if visited > max_visited:
                    break

        return {"ok": True, "query": query, "matches": matches}

    def open_folder(folder: str) -> dict[str, Any]:
        target = _resolve_folder(folder, settings.notes_dir)
        if not target.exists():
            return {"ok": False, "error": f"Path does not exist: {target}"}
        if sys.platform == "win32":
            os.startfile(str(target))  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", str(target)])
        return {"ok": True, "opened": str(target)}

    def create_note(title: str, content: str, append: bool = False) -> dict[str, Any]:
        settings.notes_dir.mkdir(parents=True, exist_ok=True)
        fname = _sanitize_filename(title)
        if not fname.endswith((".md", ".txt")):
            fname = f"{fname}.md"
        note_path = settings.notes_dir / fname
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")

        if append and note_path.exists():
            with note_path.open("a", encoding="utf-8") as f:
                f.write(f"\n\n---\n*{timestamp}*\n{content.strip()}\n")
            action = "appended"
        else:
            header = f"# {title.strip()}\n*Created {timestamp}*\n\n"
            note_path.write_text(header + content.strip() + "\n", encoding="utf-8")
            action = "created"
        return {"ok": True, "action": action, "path": str(note_path)}

    def list_notes(limit: int = 15) -> dict[str, Any]:
        settings.notes_dir.mkdir(parents=True, exist_ok=True)
        files = sorted(
            (p for p in settings.notes_dir.iterdir() if p.is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )[: max(1, limit)]
        return {
            "ok": True,
            "notes_dir": str(settings.notes_dir),
            "notes": [
                {
                    "name": p.name,
                    "path": str(p),
                    "modified": datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M"),
                }
                for p in files
            ],
        }

    def delete_file(path: str) -> dict[str, Any]:
        target = Path(path).expanduser()
        if not target.exists():
            return {"ok": False, "error": f"File not found: {target}"}

        desc = f"Move to Recycle Bin / delete '{target.name}' at {target}?"
        approved = confirmation.request_confirmation(action="delete_file", description=desc)
        if not approved:
            return {"ok": False, "cancelled": True, "message": "File deletion cancelled."}

        try:
            from send2trash import send2trash

            send2trash(str(target))
            return {"ok": True, "method": "recycle_bin", "deleted": str(target)}
        except ImportError:
            target.unlink()
            return {"ok": True, "method": "permanent", "deleted": str(target)}
        except Exception as exc:
            return {"ok": False, "error": f"Failed to delete '{target}': {exc}"}

    registry.register(
        ToolDefinition(
            name="search_files",
            description="Search for files by name across Desktop, Documents, and Downloads (or a specific folder).",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Filename keyword or extension (e.g., 'resume', '.pdf')."},
                    "folder": {
                        "type": "string",
                        "description": "Folder to search: all, desktop, documents, downloads, pictures, notes, or full path.",
                        "default": "all",
                    },
                    "max_results": {"type": "integer", "default": 12},
                },
                "required": ["query"],
            },
            handler=search_files,
        )
    )
    registry.register(
        ToolDefinition(
            name="open_folder",
            description="Open a folder (Desktop, Documents, Downloads, Notes, or path) or launch a file in File Explorer.",
            parameters={
                "type": "object",
                "properties": {
                    "folder": {"type": "string", "description": "Folder alias or full path."}
                },
                "required": ["folder"],
            },
            handler=open_folder,
        )
    )
    registry.register(
        ToolDefinition(
            name="create_note",
            description="Create or append to a quick Markdown note in Documents/Jarvis Notes.",
            parameters={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Note title."},
                    "content": {"type": "string", "description": "Note body text."},
                    "append": {"type": "boolean", "description": "Append if note already exists.", "default": False},
                },
                "required": ["title", "content"],
            },
            handler=create_note,
        )
    )
    registry.register(
        ToolDefinition(
            name="list_notes",
            description="List recent quick notes saved in Documents/Jarvis Notes.",
            parameters={
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "default": 15}
                },
            },
            handler=list_notes,
        )
    )
    registry.register(
        ToolDefinition(
            name="delete_file",
            description="Delete a file (sends to Recycle Bin if send2trash is available). ALWAYS requires explicit user confirmation.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Full path of the file to delete."}
                },
                "required": ["path"],
            },
            handler=delete_file,
            requires_confirmation=True,
        )
    )
