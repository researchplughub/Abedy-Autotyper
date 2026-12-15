"""Safe file reading, encoding detection, path protection, and backup snapshots."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from typing import Optional


def decode_source_bytes(raw: bytes) -> tuple[str, str]:
    """Decode raw file bytes into text while preserving exact line endings."""
    encodings = (
        ("utf-16",)
        if raw.startswith((b"\xff\xfe", b"\xfe\xff"))
        else ("utf-8-sig", "cp1252")
    )
    for encoding in encodings:
        try:
            return raw.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    raise ValueError("File encoding is unsupported (expected UTF-8, UTF-16, or Windows-1252).")


def is_same_path(path_a: str | Path, path_b: str | Path) -> bool:
    """Return True if two paths resolve to the same filesystem location."""
    try:
        return Path(path_a).resolve() == Path(path_b).resolve()
    except OSError:
        return str(path_a).lower() == str(path_b).lower()


def default_backup_folder() -> Path:
    """Return the default backup snapshot directory under the user's Documents folder."""
    return Path.home() / "Documents" / "AbedyAutoTyper" / "backups"


def save_backup_snapshot(
    source_text: str,
    original_bytes: Optional[bytes] = None,
    is_modified: bool = True,
    backup_folder: Optional[Path] = None,
) -> Optional[str]:
    """Write a timestamped backup snapshot; preserve raw bytes for unedited files."""
    try:
        folder = backup_folder if backup_folder is not None else default_backup_folder()
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        if original_bytes is not None and not is_modified:
            payload = original_bytes
        else:
            payload = source_text.encode("utf-8")
        (folder / f"source-{stamp}.bak").write_bytes(payload)
        return str(folder)
    except Exception:
        return None


def default_settings_file() -> Path:
    """Return path to persisted user preferences under Documents\\AbedyAutoTyper."""
    return Path.home() / "Documents" / "AbedyAutoTyper" / "settings.json"


def load_user_settings(settings_path: Optional[Path] = None) -> dict:
    """Load persisted hotkey/app settings safely; returns {} on missing or invalid JSON."""
    path = settings_path if settings_path is not None else default_settings_file()
    try:
        if not path.exists():
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_user_settings(settings: dict, settings_path: Optional[Path] = None) -> bool:
    """Persist user preferences safely without affecting source files."""
    path = settings_path if settings_path is not None else default_settings_file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(settings, indent=2), encoding="utf-8")
        return True
    except Exception:
        return False
