"""GitHub Releases update checker and safe Windows restart-to-update helper."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from typing import Callable, Optional
from urllib.parse import urlparse
import urllib.request

from .version import APP_REPO_URL, APP_VERSION

LATEST_RELEASE_API = "https://api.github.com/repos/researchplughub/Abedy-Autotyper/releases/latest"
ALLOWED_DOWNLOAD_HOSTS = (
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
)


@dataclass(frozen=True)
class ReleaseInfo:
    """Metadata describing an available GitHub release."""

    version: str
    tag_name: str
    html_url: str
    notes: str
    exe_url: Optional[str] = None
    exe_size: int = 0


def parse_version(raw: str) -> tuple[int, ...]:
    """Parse version string like 'v2.1.0' or '1.0.0' into an integer tuple."""
    cleaned = raw.strip().lstrip("vV")
    parts = re.findall(r"\d+", cleaned)
    if not parts:
        return (0,)
    nums = [int(p) for p in parts[:4]]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


def is_newer_version(candidate: str, current: str = APP_VERSION) -> bool:
    """Return True when candidate version is strictly newer than current version."""
    return parse_version(candidate) > parse_version(current)


def is_trusted_download_url(url: str) -> bool:
    """Ensure update binaries are only fetched over HTTPS from GitHub hosts."""
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    return any(host == allowed or host.endswith("." + allowed) for allowed in ALLOWED_DOWNLOAD_HOSTS)


def parse_release_payload(payload: dict) -> ReleaseInfo:
    """Convert GitHub Releases API JSON dict into ReleaseInfo."""
    tag = str(payload.get("tag_name") or "").strip()
    version = tag.lstrip("vV") or "0.0.0"
    html_url = str(payload.get("html_url") or f"{APP_REPO_URL}/releases/latest")
    notes = str(payload.get("body") or "").strip()
    exe_url: Optional[str] = None
    exe_size = 0

    for asset in payload.get("assets") or []:
        name = str(asset.get("name") or "")
        url = str(asset.get("browser_download_url") or "")
        if name.lower().endswith(".exe") and is_trusted_download_url(url):
            exe_url = url
            exe_size = int(asset.get("size") or 0)
            break

    return ReleaseInfo(
        version=version,
        tag_name=tag or f"v{version}",
        html_url=html_url,
        notes=notes,
        exe_url=exe_url,
        exe_size=exe_size,
    )


def fetch_latest_release(
    api_url: str = LATEST_RELEASE_API,
    timeout: float = 6.0,
) -> Optional[ReleaseInfo]:
    """Fetch latest release metadata from GitHub; returns None if unavailable."""
    req = urllib.request.Request(
        api_url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"AbedyAutoTyper/{APP_VERSION}",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if getattr(resp, "status", 200) != 200:
            return None
        data = json.loads(resp.read().decode("utf-8"))
    if not isinstance(data, dict) or not data.get("tag_name"):
        return None
    return parse_release_payload(data)


def check_for_update(current_version: str = APP_VERSION) -> Optional[ReleaseInfo]:
    """Return ReleaseInfo if a newer release exists on GitHub, otherwise None."""
    info = fetch_latest_release()
    if info is None:
        return None
    if is_newer_version(info.version, current_version):
        return info
    return None


def is_frozen_exe() -> bool:
    """Return True when running as a packaged PyInstaller Windows executable."""
    return bool(getattr(sys, "frozen", False)) and sys.executable.lower().endswith(".exe")


def download_release_exe(
    release: ReleaseInfo,
    on_progress: Optional[Callable[[float], None]] = None,
    timeout: float = 30.0,
) -> Path:
    """Download and validate the new Windows executable into a temporary staging path."""
    if not release.exe_url or not is_trusted_download_url(release.exe_url):
        raise ValueError("Release does not provide a trusted Windows .exe download URL.")

    stage_dir = Path(tempfile.mkdtemp(prefix="abedy_update_"))
    target_path = stage_dir / "AbedyAutoTyper.exe.new"

    req = urllib.request.Request(
        release.exe_url,
        headers={"User-Agent": f"AbedyAutoTyper/{APP_VERSION}"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp, target_path.open("wb") as fh:
        total = int(resp.headers.get("Content-Length") or release.exe_size or 0)
        downloaded = 0
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            fh.write(chunk)
            downloaded += len(chunk)
            if on_progress is not None and total > 0:
                on_progress(min(100.0, downloaded / total * 100.0))

    if target_path.stat().st_size < 100_000:
        target_path.unlink(missing_ok=True)
        raise ValueError("Downloaded file is unexpectedly small and was rejected.")

    with target_path.open("rb") as fh:
        magic = fh.read(2)
    if magic != b"MZ":
        target_path.unlink(missing_ok=True)
        raise ValueError("Downloaded file is not a valid Windows executable.")

    if on_progress is not None:
        on_progress(100.0)
    return target_path


def launch_restart_updater(new_exe: Path, current_exe: Optional[Path] = None) -> Path:
    """Launch a detached helper batch script that swaps the EXE and restarts the app."""
    if os.name != "nt":
        raise RuntimeError("Self-update restart is supported on Windows only.")

    target_exe = Path(current_exe) if current_exe is not None else Path(sys.executable)
    bat_path = new_exe.parent / "apply_abedy_update.bat"
    pid = os.getpid()

    # Wait until the running process exits, replace target_exe, relaunch, and self-clean.
    script = (
        "@echo off\r\n"
        "setlocal\r\n"
        f'set "TARGET={target_exe}"\r\n'
        f'set "STAGED={new_exe}"\r\n'
        f'set "PID={pid}"\r\n'
        "for /L %%i in (1,1,30) do (\r\n"
        '    tasklist /FI "PID eq %PID%" 2>nul | find "%PID%" >nul\r\n'
        "    if errorlevel 1 goto :swap\r\n"
        "    ping -n 1 -w 350 127.0.0.1 >nul\r\n"
        ")\r\n"
        ":swap\r\n"
        "for /L %%j in (1,1,10) do (\r\n"
        '    move /Y "%STAGED%" "%TARGET%" >nul 2>nul\r\n'
        '    if not errorlevel 1 goto :relaunch\r\n'
        "    ping -n 1 -w 350 127.0.0.1 >nul\r\n"
        ")\r\n"
        'start "" "%TARGET%"\r\n'
        "exit /b 1\r\n"
        ":relaunch\r\n"
        'start "" "%TARGET%"\r\n'
        'del "%~f0" >nul 2>nul\r\n'
        "exit /b 0\r\n"
    )
    bat_path.write_text(script, encoding="utf-8")

    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) | getattr(
        subprocess, "DETACHED_PROCESS", 0x00000008
    )
    subprocess.Popen(
        ["cmd.exe", "/c", str(bat_path)],
        creationflags=creation_flags,
        close_fds=True,
    )
    return bat_path
