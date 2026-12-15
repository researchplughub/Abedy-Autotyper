"""Win32 SendInput, clipboard, DPI awareness, and high-resolution timer bindings."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import threading
import time
from typing import Optional

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
INPUT_HARDWARE = 2

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_SCANCODE = 0x0008

VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4
VK_RMENU = 0xA5
VK_RETURN = 0x0D
VK_TAB = 0x09
VK_V = 0x56
VK_F8 = 0x77
VK_F9 = 0x78

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
MOD_NOREPEAT = 0x4000
MAPVK_VK_TO_VSC = 0

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    """Win32 MOUSEINPUT structure (required in INPUTUNION for correct sizeof(INPUT))."""

    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    """Win32 KEYBDINPUT structure."""

    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    """Win32 HARDWAREINPUT structure."""

    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class INPUTUNION(ctypes.Union):
    """Win32 INPUT union containing mouse, keyboard, and hardware variants."""

    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    """Win32 INPUT structure matching Windows 32-bit (28B) and 64-bit (40B) ABI."""

    _anonymous_ = ("u",)
    _fields_ = [
        ("type", wintypes.DWORD),
        ("u", INPUTUNION),
    ]


def expected_input_size() -> int:
    """Return the Win32 ABI sizeof(INPUT) for the current Python pointer width."""
    return 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28


def verify_input_struct_size() -> int:
    """Validate that ctypes.sizeof(INPUT) matches the Windows ABI size."""
    actual = ctypes.sizeof(INPUT)
    expected = expected_input_size()
    if actual != expected:
        raise RuntimeError(
            f"INPUT structure size mismatch: got {actual} bytes, expected {expected} bytes."
        )
    return actual


if os.name == "nt":
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    winmm = ctypes.WinDLL("winmm", use_last_error=False)
    try:
        shcore = ctypes.WinDLL("shcore", use_last_error=False)
    except OSError:
        shcore = None

    user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
    user32.SendInput.restype = wintypes.UINT
    user32.MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)
    user32.MapVirtualKeyW.restype = wintypes.UINT
    user32.GetAsyncKeyState.argtypes = (ctypes.c_int,)
    user32.GetAsyncKeyState.restype = wintypes.SHORT

    user32.OpenClipboard.argtypes = (wintypes.HWND,)
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.argtypes = ()
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.IsClipboardFormatAvailable.argtypes = (wintypes.UINT,)
    user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = (wintypes.UINT,)
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.SetClipboardData.argtypes = (wintypes.UINT, wintypes.HANDLE)
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.EmptyClipboard.argtypes = ()
    user32.EmptyClipboard.restype = wintypes.BOOL

    kernel32.GlobalAlloc.argtypes = (wintypes.UINT, ctypes.c_size_t)
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = (wintypes.HGLOBAL,)
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = (wintypes.HGLOBAL,)
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalFree.argtypes = (wintypes.HGLOBAL,)
    kernel32.GlobalFree.restype = wintypes.HGLOBAL
    kernel32.GetCurrentThreadId.argtypes = ()
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    kernel32.SwitchToThread.argtypes = ()
    kernel32.SwitchToThread.restype = wintypes.BOOL

    user32.RegisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT)
    user32.RegisterHotKey.restype = wintypes.BOOL
    user32.UnregisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int)
    user32.UnregisterHotKey.restype = wintypes.BOOL
    user32.GetMessageW.argtypes = (ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT)
    user32.GetMessageW.restype = wintypes.BOOL
    user32.PeekMessageW.argtypes = (
        ctypes.POINTER(wintypes.MSG),
        wintypes.HWND,
        wintypes.UINT,
        wintypes.UINT,
        wintypes.UINT,
    )
    user32.PeekMessageW.restype = wintypes.BOOL
    user32.PostThreadMessageW.argtypes = (wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    user32.PostThreadMessageW.restype = wintypes.BOOL

    winmm.timeBeginPeriod.argtypes = (wintypes.UINT,)
    winmm.timeBeginPeriod.restype = wintypes.UINT
    winmm.timeEndPeriod.argtypes = (wintypes.UINT,)
    winmm.timeEndPeriod.restype = wintypes.UINT
else:
    user32 = None
    kernel32 = None
    winmm = None
    shcore = None


_active_modifiers_lock = threading.Lock()
_active_modifiers: set[int] = set()


def _require_windows() -> None:
    if os.name != "nt" or user32 is None or kernel32 is None:
        raise RuntimeError("Windows API operations require Microsoft Windows.")


def enable_dpi_awareness() -> None:
    """Enable per-monitor or system DPI awareness so Tkinter renders crisply on Windows."""
    if os.name != "nt":
        return
    try:
        if shcore is not None and hasattr(shcore, "SetProcessDpiAwareness"):
            # PROCESS_SYSTEM_DPI_AWARE = 1 (safe with Tk scaling across monitors)
            shcore.SetProcessDpiAwareness(1)
            return
    except Exception:
        pass
    try:
        if user32 is not None and hasattr(user32, "SetProcessDPIAware"):
            user32.SetProcessDPIAware()
    except Exception:
        pass


class HighResTimer:
    """Context manager enabling 1 ms Windows multimedia timer resolution during typing."""

    def __init__(self, period_ms: int = 1) -> None:
        self.period_ms = period_ms
        self._active = False

    def __enter__(self) -> "HighResTimer":
        if os.name == "nt" and winmm is not None:
            if winmm.timeBeginPeriod(self.period_ms) == 0:
                self._active = True
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._active and winmm is not None:
            winmm.timeEndPeriod(self.period_ms)
            self._active = False


def _send_inputs(items: list[INPUT]) -> None:
    _require_windows()
    verify_input_struct_size()
    if not items:
        return
    arr = (INPUT * len(items))(*items)
    ctypes.set_last_error(0)
    sent = user32.SendInput(len(items), arr, ctypes.sizeof(INPUT))
    if sent != len(items):
        err = ctypes.get_last_error()
        if err == 5:
            raise PermissionError(
                5,
                "Windows blocked keyboard input (ERROR_ACCESS_DENIED). "
                "If the target window runs as Administrator, run Abedy AutoTyper as Administrator too.",
            )
        raise OSError(err, f"Windows SendInput failed (sent {sent}/{len(items)}; error {err})")


def _make_vk_input(vk: int, up: bool = False) -> INPUT:
    flags = KEYEVENTF_KEYUP if up else 0
    scan = user32.MapVirtualKeyW(vk, MAPVK_VK_TO_VSC) if user32 is not None else 0
    return INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(vk, scan, flags, 0, 0))


def _make_unicode_inputs(char: str) -> list[INPUT]:
    encoded = char.encode("utf-16-le")
    events: list[INPUT] = []
    for i in range(0, len(encoded), 2):
        unit = int.from_bytes(encoded[i : i + 2], "little")
        events.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(0, unit, KEYEVENTF_UNICODE, 0, 0)))
        events.append(
            INPUT(
                type=INPUT_KEYBOARD,
                ki=KEYBDINPUT(0, unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, 0),
            )
        )
    return events


def send_key(vk: int, up: bool = False) -> None:
    """Send a single virtual-key press or release."""
    _require_windows()
    if vk in (VK_CONTROL, VK_SHIFT, VK_MENU, VK_LCONTROL, VK_LSHIFT, VK_LMENU):
        with _active_modifiers_lock:
            if up:
                _active_modifiers.discard(vk)
            else:
                _active_modifiers.add(vk)
    _send_inputs([_make_vk_input(vk, up=up)])


def send_unicode(char: str) -> None:
    """Send a Unicode character (including UTF-16 surrogate pairs) via SendInput."""
    _require_windows()
    _send_inputs(_make_unicode_inputs(char))


def send_char(ch: str) -> None:
    """Send a single character, mapping newline/tab to Return/Tab keys."""
    _require_windows()
    if ch == "\n":
        _send_inputs([_make_vk_input(VK_RETURN, False), _make_vk_input(VK_RETURN, True)])
    elif ch == "\t":
        _send_inputs([_make_vk_input(VK_TAB, False), _make_vk_input(VK_TAB, True)])
    else:
        send_unicode(ch)


def release_modifiers(force_common: bool = False) -> None:
    """Release any modifier keys synthetically pressed by this app."""
    if os.name != "nt" or user32 is None:
        return
    with _active_modifiers_lock:
        to_release = list(_active_modifiers)
        _active_modifiers.clear()
    if force_common:
        for vk in (
            VK_CONTROL,
            VK_LCONTROL,
            VK_RCONTROL,
            VK_SHIFT,
            VK_LSHIFT,
            VK_RSHIFT,
            VK_MENU,
            VK_LMENU,
            VK_RMENU,
        ):
            if vk not in to_release and (user32.GetAsyncKeyState(vk) & 0x8000):
                to_release.append(vk)
    if to_release:
        try:
            _send_inputs([_make_vk_input(vk, up=True) for vk in to_release])
        except OSError:
            pass


_PHYSICAL_MODIFIERS = (
    VK_CONTROL,
    VK_LCONTROL,
    VK_RCONTROL,
    VK_SHIFT,
    VK_LSHIFT,
    VK_RSHIFT,
    VK_MENU,
    VK_LMENU,
    VK_RMENU,
    VK_LWIN,
    VK_RWIN,
)


def wait_for_physical_modifiers_clear(
    stop_event: Optional[threading.Event] = None,
    timeout: float = 0.5,
) -> None:
    """Wait briefly if Ctrl/Shift/Alt/Win are physically held so typing won't trigger shortcuts."""
    if os.name != "nt" or user32 is None:
        return
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        if stop_event is not None and stop_event.is_set():
            return
        if not any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in _PHYSICAL_MODIFIERS):
            return
        time.sleep(0.015)


def yield_cpu() -> None:
    """Yield remaining CPU slice briefly so target apps can process queued keystrokes."""
    if os.name == "nt" and kernel32 is not None:
        kernel32.SwitchToThread()
    else:
        time.sleep(0)


def press_paste(shortcut: str = "ctrl+v") -> None:
    """Send Ctrl+V or Ctrl+Shift+V cleanly, guaranteeing modifier release."""
    _require_windows()
    if shortcut not in ("ctrl+v", "ctrl+shift+v"):
        raise ValueError(f"Unsupported paste shortcut: {shortcut}")

    modifiers = [VK_CONTROL]
    if shortcut == "ctrl+shift+v":
        modifiers.append(VK_SHIFT)

    for mod in modifiers:
        send_key(mod, up=False)
    try:
        _send_inputs([_make_vk_input(VK_V, False), _make_vk_input(VK_V, True)])
    finally:
        for mod in reversed(modifiers):
            try:
                send_key(mod, up=True)
            except OSError:
                pass


def open_clipboard(retries: int = 30, delay: float = 0.02) -> None:
    """Open the Windows clipboard with brief retry backoff if another process holds it."""
    _require_windows()
    for _ in range(retries):
        ctypes.set_last_error(0)
        if user32.OpenClipboard(None):
            return
        time.sleep(delay)
    err = ctypes.get_last_error()
    raise RuntimeError(
        f"Clipboard is busy (Win32 error {err}). Close other clipboard tools and retry."
    )


def get_clipboard_text() -> Optional[str]:
    """Return plain Unicode text from the Windows clipboard, or None if unavailable."""
    _require_windows()
    if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
        return None
    open_clipboard()
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return None
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return None
        try:
            return ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        if not user32.CloseClipboard():
            pass


def set_clipboard_text(text: str) -> None:
    """Set the Windows clipboard to exact Unicode plain text."""
    _require_windows()
    if "\x00" in text:
        raise ValueError("Clipboard plain text cannot contain NUL characters.")
    raw = (text + "\0").encode("utf-16-le")
    handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(raw))
    if not handle:
        raise MemoryError("Unable to allocate clipboard memory.")
    ptr = kernel32.GlobalLock(handle)
    if not ptr:
        kernel32.GlobalFree(handle)
        raise MemoryError("Unable to lock clipboard memory.")
    ctypes.memmove(ptr, raw, len(raw))
    kernel32.GlobalUnlock(handle)

    try:
        open_clipboard()
    except Exception:
        kernel32.GlobalFree(handle)
        raise

    try:
        if not user32.EmptyClipboard():
            raise OSError(ctypes.get_last_error(), "Unable to clear clipboard")
        if not user32.SetClipboardData(CF_UNICODETEXT, handle):
            raise OSError(ctypes.get_last_error(), "Unable to set clipboard text")
        handle = None  # Ownership transferred to Windows
    finally:
        user32.CloseClipboard()
        if handle:
            kernel32.GlobalFree(handle)
