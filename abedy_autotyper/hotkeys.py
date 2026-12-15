"""Dedicated Windows message-loop thread for reliable, configurable global hotkeys."""

from __future__ import annotations

from ctypes import wintypes
import ctypes
from dataclasses import dataclass
import os
import threading
from typing import Callable, Optional

from .win32_api import MOD_NOREPEAT, VK_F8, VK_F9, WM_HOTKEY, WM_QUIT, kernel32, user32

HOTKEY_STOP_ID = 101
HOTKEY_PAUSE_ID = 102

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004

VK_F6 = 0x75
VK_F7 = 0x76
VK_F10 = 0x79
VK_F11 = 0x7A
VK_F12 = 0x7B


@dataclass(frozen=True)
class HotkeyBinding:
    """Represents a global Win32 hotkey combination."""

    label: str
    modifiers: int
    vk: int


STOP_PRESETS: tuple[HotkeyBinding, ...] = (
    HotkeyBinding("F8", 0, VK_F8),
    HotkeyBinding("Ctrl+Shift+F8", MOD_CONTROL | MOD_SHIFT, VK_F8),
    HotkeyBinding("Ctrl+Alt+X", MOD_CONTROL | MOD_ALT, ord("X")),
    HotkeyBinding("Ctrl+F8", MOD_CONTROL, VK_F8),
    HotkeyBinding("F10", 0, VK_F10),
    HotkeyBinding("F6", 0, VK_F6),
)

PAUSE_PRESETS: tuple[HotkeyBinding, ...] = (
    HotkeyBinding("F9", 0, VK_F9),
    HotkeyBinding("Ctrl+Shift+F9", MOD_CONTROL | MOD_SHIFT, VK_F9),
    HotkeyBinding("Ctrl+Alt+P", MOD_CONTROL | MOD_ALT, ord("P")),
    HotkeyBinding("Ctrl+F9", MOD_CONTROL, VK_F9),
    HotkeyBinding("F7", 0, VK_F7),
    HotkeyBinding("F11", 0, VK_F11),
)

_STOP_BY_LABEL = {b.label: b for b in STOP_PRESETS}
_PAUSE_BY_LABEL = {b.label: b for b in PAUSE_PRESETS}


@dataclass(frozen=True)
class HotkeyRegistrationResult:
    """Detailed result of registering Stop and Pause/Resume global hotkeys."""

    stop_requested: str
    stop_registered: Optional[str]
    stop_is_fallback: bool
    stop_error: int
    pause_requested: str
    pause_registered: Optional[str]
    pause_is_fallback: bool
    pause_error: int


def resolve_stop_binding(label: str) -> HotkeyBinding:
    return _STOP_BY_LABEL.get(label, STOP_PRESETS[0])


def resolve_pause_binding(label: str) -> HotkeyBinding:
    return _PAUSE_BY_LABEL.get(label, PAUSE_PRESETS[0])


class HotkeyManager:
    """Registers configurable Stop and Pause/Resume hotkeys on a dedicated Win32 thread."""

    def __init__(
        self,
        on_stop: Callable[[], None],
        on_pause: Callable[[], None],
        stop_label: str = "F8",
        pause_label: str = "F9",
        auto_fallback: bool = True,
    ) -> None:
        self._on_stop = on_stop
        self._on_pause = on_pause
        self.stop_label = stop_label
        self.pause_label = pause_label
        self.auto_fallback = auto_fallback
        self._thread: Optional[threading.Thread] = None
        self._thread_id: Optional[int] = None
        self._ready = threading.Event()
        self.status = HotkeyRegistrationResult(
            stop_requested=stop_label,
            stop_registered=None,
            stop_is_fallback=False,
            stop_error=0,
            pause_requested=pause_label,
            pause_registered=None,
            pause_is_fallback=False,
            pause_error=0,
        )

    def start(self, timeout: float = 2.0) -> HotkeyRegistrationResult:
        """Start the hotkey listener thread and wait for registration status."""
        if os.name != "nt" or user32 is None or kernel32 is None:
            self.status = HotkeyRegistrationResult(
                stop_requested=self.stop_label,
                stop_registered=None,
                stop_is_fallback=False,
                stop_error=-1,
                pause_requested=self.pause_label,
                pause_registered=None,
                pause_is_fallback=False,
                pause_error=-1,
            )
            return self.status

        if self._thread is not None and self._thread.is_alive():
            return self.status

        self._ready.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            name="AbedyHotkeyThread",
            daemon=True,
        )
        self._thread.start()
        self._ready.wait(timeout=timeout)
        return self.status

    def reconfigure(
        self,
        stop_label: str,
        pause_label: str,
        auto_fallback: bool = True,
    ) -> HotkeyRegistrationResult:
        """Stop existing listener thread and re-register using new hotkey preferences."""
        self.stop()
        self.stop_label = stop_label
        self.pause_label = pause_label
        self.auto_fallback = auto_fallback
        return self.start()

    def _try_register(self, key_id: int, binding: HotkeyBinding) -> tuple[bool, int]:
        ctypes.set_last_error(0)
        if user32.RegisterHotKey(None, key_id, binding.modifiers | MOD_NOREPEAT, binding.vk):
            return True, 0
        err = ctypes.get_last_error()
        # Retry without MOD_NOREPEAT in case OS/environment rejects that flag
        ctypes.set_last_error(0)
        if user32.RegisterHotKey(None, key_id, binding.modifiers, binding.vk):
            return True, 0
        err2 = ctypes.get_last_error()
        return False, err or err2

    def _register_with_fallback(
        self,
        key_id: int,
        preferred: HotkeyBinding,
        presets: tuple[HotkeyBinding, ...],
        avoid_binding: Optional[HotkeyBinding] = None,
    ) -> tuple[Optional[HotkeyBinding], bool, int]:
        candidates = [preferred]
        if self.auto_fallback:
            for item in presets:
                if item != preferred:
                    candidates.append(item)

        first_error = 0
        for idx, candidate in enumerate(candidates):
            if avoid_binding is not None and candidate == avoid_binding:
                continue
            ok, err = self._try_register(key_id, candidate)
            if idx == 0 and not ok:
                first_error = err
            if ok:
                return candidate, (idx > 0), first_error
        return None, False, first_error

    def _run_loop(self) -> None:
        self._thread_id = int(kernel32.GetCurrentThreadId())
        active_ids: list[int] = []
        try:
            pref_stop = resolve_stop_binding(self.stop_label)
            pref_pause = resolve_pause_binding(self.pause_label)

            reg_stop, stop_fb, stop_err = self._register_with_fallback(
                HOTKEY_STOP_ID, pref_stop, STOP_PRESETS
            )
            if reg_stop is not None:
                active_ids.append(HOTKEY_STOP_ID)

            reg_pause, pause_fb, pause_err = self._register_with_fallback(
                HOTKEY_PAUSE_ID, pref_pause, PAUSE_PRESETS, avoid_binding=reg_stop
            )
            if reg_pause is not None:
                active_ids.append(HOTKEY_PAUSE_ID)

            self.status = HotkeyRegistrationResult(
                stop_requested=pref_stop.label,
                stop_registered=reg_stop.label if reg_stop else None,
                stop_is_fallback=stop_fb,
                stop_error=stop_err,
                pause_requested=pref_pause.label,
                pause_registered=reg_pause.label if reg_pause else None,
                pause_is_fallback=pause_fb,
                pause_error=pause_err,
            )
        finally:
            self._ready.set()

        if not active_ids:
            return

        msg = wintypes.MSG()
        try:
            while True:
                res = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if res <= 0:
                    break
                if msg.message == WM_HOTKEY:
                    if msg.wParam == HOTKEY_STOP_ID:
                        self._on_stop()
                    elif msg.wParam == HOTKEY_PAUSE_ID:
                        self._on_pause()
        finally:
            for key_id in active_ids:
                user32.UnregisterHotKey(None, key_id)

    def stop(self) -> None:
        """Signal the hotkey thread to exit its GetMessageW loop and unregister hotkeys."""
        if os.name != "nt" or user32 is None:
            return
        thread = self._thread
        thread_id = self._thread_id
        if thread is not None and thread.is_alive() and thread_id:
            user32.PostThreadMessageW(thread_id, WM_QUIT, 0, 0)
            thread.join(timeout=1.0)
        self._thread = None
        self._thread_id = None
