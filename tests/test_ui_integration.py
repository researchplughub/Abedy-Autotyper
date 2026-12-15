"""Tkinter GUI integration tests for Abedy AutoTyper."""

import gc
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest import mock

from abedy_autotyper.engine import (
    MODE_EXACT_PASTE,
    MODE_NORMAL_TYPE,
    MODE_SMART_CODE,
    AutoTyperEngine,
)
from abedy_autotyper.hotkeys import HotkeyRegistrationResult
from abedy_autotyper.ui import (
    AbedyAutoTyperApp,
    GreenProgressBar,
    HotkeysDialog,
    UpdateDialog,
)
from abedy_autotyper.updater import ReleaseInfo


@unittest.skipUnless(os.name == "nt", "Windows Tkinter GUI integration test")
class UiIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.app = AbedyAutoTyperApp(
            check_updates_on_start=False,
            settings_path=Path(self._tmp_dir.name) / "settings.json",
        )
        self.app.withdraw()
        self.app.update_idletasks()

    def tearDown(self) -> None:
        try:
            if getattr(self, "app", None) is not None:
                self.app._close()
                self.app = None
        except Exception:
            self.app = None
        finally:
            gc.collect()
            self._tmp_dir.cleanup()

    def test_editor_shortcuts_ctrl_a_and_ctrl_o_do_not_corrupt_text(self) -> None:
        self.app.editor.insert("1.0", "alpha\nbeta")
        res = self.app._on_ctrl_a()
        self.assertEqual(res, "break")
        self.assertEqual(self.app.editor.get("sel.first", "sel.last"), "alpha\nbeta")

        # Verify Ctrl+O handler does not insert a newline in the editor
        with mock.patch("abedy_autotyper.ui.filedialog.askopenfilename", return_value=""):
            res_o = self.app._on_ctrl_o()
            self.assertEqual(res_o, "break")
        self.assertEqual(self.app.editor.get("1.0", "end-1c"), "alpha\nbeta")

    def test_mode_switching_updates_contextual_controls(self) -> None:
        self.app.mode.set(MODE_EXACT_PASTE)
        self.app._update_mode_controls()
        # Speed slider remains adjustable; max-speed checkbox is typing-only
        self.assertEqual(str(self.app.speed_scale.cget("state")), "normal")
        self.assertEqual(str(self.app.max_speed_chk.cget("state")), "disabled")

        self.app.mode.set(MODE_NORMAL_TYPE)
        self.app._update_mode_controls()
        self.assertEqual(str(self.app.speed_scale.cget("state")), "normal")
        self.assertEqual(str(self.app.max_speed_chk.cget("state")), "normal")

        self.app.max_speed.set(True)
        self.app._update_mode_controls()
        self.assertEqual(str(self.app.speed_scale.cget("state")), "disabled")
        self.assertIn("MAX", self.app.speed_readout.get())

        self.app.mode.set(MODE_SMART_CODE)
        self.app._update_mode_controls()

    def test_all_controls_fit_inside_window_bounds_across_dpi_scales(self) -> None:
        self.app.deiconify()
        for dpi in (96.0, 120.0, 144.0):  # 100%, 125%, 150%
            self.app.tk.call("tk", "scaling", dpi / 72.0)
            self.app._fit_window_to_screen()
            self.app.update()
            win_bottom = self.app.winfo_rooty() + self.app.winfo_height()
            for widget in (
                self.app.start_button,
                self.app.pause_button,
                self.app.stop_button,
                self.app.speed_scale,
                self.app.max_speed_chk,
                self.app.laps_spin,
                self.app.delay_spin,
                self.app.progress_bar,
                self.app.lap_badge_lbl,
                self.app.state_badge_lbl,
                self.app.status_label,
            ):
                self.assertGreater(widget.winfo_height(), 0)
                self.assertLessEqual(widget.winfo_rooty() + widget.winfo_height(), win_bottom)

    def test_start_countdown_pause_stop_and_live_speed_adjustment(self) -> None:
        self.app.mode.set(MODE_NORMAL_TYPE)
        self.app._update_mode_controls()
        self.app.editor.insert("1.0", "hello world")
        self.app.delay.set(3)
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("abedy_autotyper.ui.save_backup_snapshot", return_value=tmp):
                self.app.start()
        self.assertTrue(self.app.active)
        self.assertIsNotNone(self.app.countdown_id)
        self.assertEqual(self.app.state_badge_var.get(), "COUNTDOWN")
        self.assertIn("STARTING", str(self.app.start_button.cget("text")))
        self.assertEqual(str(self.app.start_button.cget("state")), "disabled")
        self.assertEqual(str(self.app.pause_button.cget("state")), "normal")
        self.assertEqual(str(self.app.stop_button.cget("state")), "normal")
        # Speed slider stays enabled and updates live speed while active
        self.assertEqual(str(self.app.speed_scale.cget("state")), "normal")
        self.app.speed.set(220)
        self.app._on_speed_changed()
        self.assertEqual(self.app.live_speed.get(), (220, False))

        self.app.toggle_pause()
        self.assertTrue(self.app.pause_event.is_set())
        self.assertEqual(self.app.state_badge_var.get(), "PAUSED")
        self.assertIn("PAUSED", str(self.app.start_button.cget("text")))
        self.assertIn("RESUME", str(self.app.pause_button.cget("text")))
        self.app.toggle_pause()
        self.assertFalse(self.app.pause_event.is_set())
        self.assertIn("PAUSE", str(self.app.pause_button.cget("text")))

        self.app.stop()
        self.assertFalse(self.app.active)
        self.assertIsNone(self.app.countdown_id)
        self.assertEqual(str(self.app.start_button.cget("state")), "normal")
        self.assertEqual(str(self.app.start_button.cget("text")), "▶  START")
        self.assertEqual(self.app.state_badge_var.get(), "STOPPED")
        self.assertEqual(self.app.status.get(), "Stopped before typing started.")

    def test_hotkey_fallback_status_and_hotkeys_dialog(self) -> None:
        fallback_reg = HotkeyRegistrationResult(
            stop_requested="F8",
            stop_registered="Ctrl+Shift+F8",
            stop_is_fallback=True,
            stop_error=1409,
            pause_requested="F9",
            pause_registered="Ctrl+Shift+F9",
            pause_is_fallback=True,
            pause_error=1409,
        )
        self.app._apply_hotkey_status(fallback_reg, update_status_bar=True)
        self.assertIn("Ctrl+Shift+F8", self.app.status.get())
        self.assertIn("Ctrl+Shift+F9", self.app.status.get())
        self.assertIn("Ctrl+Shift+F8", str(self.app.stop_button.cget("text")))
        self.assertIn("Ctrl+Shift+F9", str(self.app.pause_button.cget("text")))

        dlg = self.app.open_hotkeys_dialog()
        self.assertIsInstance(dlg, HotkeysDialog)
        with mock.patch.object(
            self.app.hotkeys,
            "reconfigure",
            return_value=HotkeyRegistrationResult(
                stop_requested="Ctrl+Alt+X",
                stop_registered="Ctrl+Alt+X",
                stop_is_fallback=False,
                stop_error=0,
                pause_requested="Ctrl+Alt+P",
                pause_registered="Ctrl+Alt+P",
                pause_is_fallback=False,
                pause_error=0,
            ),
        ):
            reg = self.app.reconfigure_hotkeys("Ctrl+Alt+X", "Ctrl+Alt+P", True)
            self.assertEqual(reg.stop_registered, "Ctrl+Alt+X")
            self.assertIn("Ctrl+Alt+X", self.app.shortcuts_hint_var.get())
        dlg.destroy()

    def test_ui_end_to_end_multiline_python_and_laps(self) -> None:
        class DummyBackend:
            def __init__(self) -> None:
                self.chars: list[str] = []

            def get_clipboard_text(self):
                return None

            def set_clipboard_text(self, text: str) -> None:
                pass

            def press_paste(self, shortcut: str) -> None:
                pass

            def send_char(self, ch: str) -> None:
                self.chars.append(ch)

            def release_modifiers(self, force_common: bool = False) -> None:
                pass

        backend = DummyBackend()
        self.app.engine = AutoTyperEngine(backend=backend, sleeper=lambda _s: None, use_high_res_timer=False)
        self.app.mode.set(MODE_SMART_CODE)
        self.app._update_mode_controls()
        self.app.delay.set(0)
        self.app.laps.set(3)
        self.app.speed.set(250)
        self.app.editor.insert("1.0", "for i in range(2):\n    print(i)")

        with mock.patch("abedy_autotyper.ui.save_backup_snapshot", return_value=self._tmp_dir.name):
            self.app.start()

        deadline = time.time() + 4.0
        while self.app.active and time.time() < deadline:
            self.app.update()
            time.sleep(0.02)

        self.assertFalse(self.app.active)
        self.assertIsInstance(self.app.progress_bar, GreenProgressBar)
        self.assertEqual(self.app.progress_bar.BAR_GREEN, "#22a559")
        self.assertEqual(self.app.state_badge_var.get(), "COMPLETED")
        self.assertEqual(self.app.progress_bar.get(), 100.0)
        self.assertTrue(self.app.progress_pct_var.get().startswith("100% ("))
        self.assertTrue(self.app.status.get().startswith("Typing Completed Successfully"))
        self.assertEqual(self.app.lap_var.get(), "Lap: 3 / 3")
        self.assertIn("Actual:", self.app.actual_speed_var.get())
        self.assertNotIn("--", self.app.actual_speed_var.get())
        self.assertEqual(str(self.app.start_button.cget("text")), "▶  START")

    def test_ui_progress_preserves_partial_progress_on_stop(self) -> None:
        class DummyBackend:
            def __init__(self) -> None:
                self.chars: list[str] = []

            def get_clipboard_text(self):
                return None

            def set_clipboard_text(self, text: str) -> None:
                pass

            def press_paste(self, shortcut: str) -> None:
                pass

            def send_char(self, ch: str) -> None:
                self.chars.append(ch)

            def release_modifiers(self, force_common: bool = False) -> None:
                pass

        backend = DummyBackend()
        self.app.engine = AutoTyperEngine(backend=backend, use_high_res_timer=False)
        self.app.mode.set(MODE_NORMAL_TYPE)
        self.app._update_mode_controls()
        self.app.delay.set(0)
        self.app.laps.set(1)
        self.app.speed.set(40)
        self.app.editor.insert("1.0", "A" * 80)

        with mock.patch("abedy_autotyper.ui.save_backup_snapshot", return_value=self._tmp_dir.name):
            self.app.start()

        deadline = time.time() + 1.5
        while len(backend.chars) < 10 and time.time() < deadline:
            self.app.update()
            time.sleep(0.02)
        self.app.stop()
        deadline = time.time() + 1.5
        while self.app.active and time.time() < deadline:
            self.app.update()
            time.sleep(0.02)

        self.assertFalse(self.app.active)
        self.assertEqual(self.app.state_badge_var.get(), "STOPPED")
        pct = self.app.progress_bar.get()
        self.assertGreater(pct, 0.0)
        self.assertLess(pct, 100.0)
        self.assertIn("/80 chars)", self.app.progress_pct_var.get())

    def test_update_popup_and_header_pill_when_newer_release_found(self) -> None:
        release = ReleaseInfo(
            version="2.1.0",
            tag_name="v2.1.0",
            html_url="https://github.com/researchplughub/Abedy-Autotyper/releases/tag/v2.1.0",
            notes="New UI & auto-update.",
            exe_url="https://github.com/researchplughub/Abedy-Autotyper/releases/download/v2.1.0/AbedyAutoTyper.exe",
            exe_size=12345678,
        )
        with mock.patch("abedy_autotyper.ui.is_frozen_exe", return_value=True):
            self.app._handle_update_check_result(release, silent=True, error=None)
            self.app.update_idletasks()
            self.assertIn("2.1.0", str(self.app.update_pill.cget("text")))
            dlg = self.app._update_dialog
            self.assertIsNotNone(dlg)
            self.assertIsInstance(dlg, UpdateDialog)
            self.assertIsNotNone(dlg.update_btn)
            self.assertEqual(str(dlg.update_btn.cget("text")), "Restart to Update")
            dlg.destroy()


if __name__ == "__main__":
    unittest.main()
