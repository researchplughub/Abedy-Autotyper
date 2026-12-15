"""Tests for Win32 ctypes structures, SendInput events, clipboard, and hotkeys."""

import ctypes
import os
import unittest
from unittest import mock

from abedy_autotyper import hotkeys, win32_api


class Win32ApiTests(unittest.TestCase):
    def test_input_struct_size_matches_architecture(self) -> None:
        ptr_size = ctypes.sizeof(ctypes.c_void_p)
        expected = 40 if ptr_size == 8 else 28
        self.assertEqual(ctypes.sizeof(win32_api.INPUT), expected)
        self.assertEqual(win32_api.verify_input_struct_size(), expected)

    def test_union_member_sizes(self) -> None:
        ptr_size = ctypes.sizeof(ctypes.c_void_p)
        if ptr_size == 8:
            self.assertEqual(ctypes.sizeof(win32_api.MOUSEINPUT), 32)
            self.assertEqual(ctypes.sizeof(win32_api.KEYBDINPUT), 24)
        else:
            self.assertEqual(ctypes.sizeof(win32_api.MOUSEINPUT), 24)
            self.assertEqual(ctypes.sizeof(win32_api.KEYBDINPUT), 16)

    def test_unicode_input_events_for_symbols_and_surrogate_pairs(self) -> None:
        bmp_events = win32_api._make_unicode_inputs("{")
        self.assertEqual(len(bmp_events), 2)
        self.assertEqual(bmp_events[0].ki.wScan, ord("{"))
        self.assertEqual(bmp_events[0].ki.dwFlags, win32_api.KEYEVENTF_UNICODE)
        self.assertEqual(
            bmp_events[1].ki.dwFlags,
            win32_api.KEYEVENTF_UNICODE | win32_api.KEYEVENTF_KEYUP,
        )

        # Astral-plane emoji requires a UTF-16 surrogate pair (2 code units => 4 events)
        astral_events = win32_api._make_unicode_inputs("🚀")
        self.assertEqual(len(astral_events), 4)

    @unittest.skipUnless(os.name == "nt", "Windows clipboard test")
    def test_clipboard_roundtrip_preserves_exact_whitespace_and_unicode(self) -> None:
        previous = win32_api.get_clipboard_text()
        sample = "def demo():\r\n\tprint(\"hi \\u2713 🚀\")\r\n    return {'k': [1, 2]}\r\n"
        try:
            win32_api.set_clipboard_text(sample)
            self.assertEqual(win32_api.get_clipboard_text(), sample)
        finally:
            if previous is not None:
                win32_api.set_clipboard_text(previous)

    @unittest.skipUnless(os.name == "nt", "Windows hotkey thread test")
    def test_hotkey_manager_starts_and_stops_cleanly(self) -> None:
        mgr = hotkeys.HotkeyManager(on_stop=lambda: None, on_pause=lambda: None)
        reg = mgr.start(timeout=2.0)
        try:
            self.assertEqual(reg.stop_requested, "F8")
            self.assertEqual(reg.pause_requested, "F9")
            # Either primary or fallback should register on Windows
            if reg.stop_registered:
                self.assertIn(reg.stop_registered, [p.label for p in hotkeys.STOP_PRESETS])
            if reg.pause_registered:
                self.assertIn(reg.pause_registered, [p.label for p in hotkeys.PAUSE_PRESETS])
        finally:
            mgr.stop()
            self.assertIsNone(mgr._thread)

    @unittest.skipUnless(os.name == "nt", "Windows hotkey fallback test")
    def test_hotkey_manager_falls_back_when_f8_and_f9_are_busy(self) -> None:
        def fake_register(_hwnd, _key_id, mods, vk):
            # Simulate F8 and F9 held by another app (mods == 0 or MOD_NOREPEAT only)
            if (mods & ~win32_api.MOD_NOREPEAT) == 0 and vk in (win32_api.VK_F8, win32_api.VK_F9):
                ctypes.set_last_error(1409)
                return 0
            return 1

        mgr = hotkeys.HotkeyManager(
            on_stop=lambda: None,
            on_pause=lambda: None,
            stop_label="F8",
            pause_label="F9",
            auto_fallback=True,
        )
        with (
            mock.patch.object(hotkeys.user32, "RegisterHotKey", side_effect=fake_register),
            mock.patch.object(hotkeys.user32, "UnregisterHotKey", return_value=1),
            mock.patch.object(hotkeys.user32, "GetMessageW", return_value=0),
        ):
            reg = mgr.start(timeout=3.0)
            try:
                self.assertTrue(mgr._ready.is_set())
                self.assertEqual(reg.stop_requested, "F8")
                self.assertEqual(reg.stop_registered, "Ctrl+Shift+F8")
                self.assertTrue(reg.stop_is_fallback)
                self.assertEqual(reg.pause_requested, "F9")
                self.assertEqual(reg.pause_registered, "Ctrl+Shift+F9")
                self.assertTrue(reg.pause_is_fallback)
            finally:
                mgr.stop()


if __name__ == "__main__":
    unittest.main()
