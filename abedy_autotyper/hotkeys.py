"""Dedicated Windows message-loop thread for reliable F8/F9 global hotkeys."""

from __future__ import annotations

from ctypes import wintypes
import ctypes
import os
import threading
from typing import Callable, Optional

from .win32_api import MOD_NOREPEAT, VK_F8, VK_F9, WM_HOTKEY, WM_QUIT, kernel32, user32

HOTKEY_STOP_ID = 101
HOTKEY_PAUSE_ID = 102


class HotkeyManager:
    """Registers global F8/F9 hotkeys on a dedicated Win32 message-loop thread."""

    def __init__(
        self,
        on_stop: Callable[[], None],
        on_pause: Callable[[], None],
    ) -> None:
        self._on_stop = on_stop
        self._on_pause = on_pause
        self._thread: Optional[threading.Thread] = None
        self._thread_id: Optional[int] = None
        self._ready = threading.Event()
        self.registered: list[str] = []
        self.failed: list[str] = []

    def start(self, timeout: float = 1.5) -> tuple[list[str], list[str]]:
        """Start the hotkey listener thread and wait for registration status."""
        if os.name != "nt" or user32 is None or kernel32 is None:
            return [], ["F8", "F9"]
        if self._thread is not None and self._thread.is_alive():
            return list(self.registered), list(self.failed)

        self._ready.clear()
        self.registered = []
        self.failed = []
        self._thread = threading.Thread(
            target=self._run_loop,
            name="AbedyHotkeyThread",
            daemon=True,
        )
        self._thread.start()
        self._ready.wait(timeout=timeout)
        return list(self.registered), list(self.failed)

    def _register_one(self, key_id: int, vk: int) -> bool:
        if user32.RegisterHotKey(None, key_id, MOD_NOREPEAT, vk):
            return True
        return bool(user32.RegisterHotKey(None, key_id, 0, vk))

    def _run_loop(self) -> None:
        self._thread_id = int(kernel32.GetCurrentThreadId())
        active_ids: list[int] = []
        try:
            for key_id, vk, label in (
                (HOTKEY_STOP_ID, VK_F8, "F8"),
                (HOTKEY_PAUSE_ID, VK_F9, "F9"),
            ):
                if self._register_one(key_id, vk):
                    active_ids.append(key_id)
                    self.registered.append(label)
                else:
                    self.failed.append(label)
        finally:
            self._ready.set()

        if not active_ids:
            return

        msg = wintypes.MSG()
        try:
            while True:
                res = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if res <= 0:
                    # 0 = WM_QUIT, -1 = error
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
