"""Tkinter GUI integration tests for Abedy AutoTyper."""

import os
import tempfile
import unittest
from unittest import mock

from abedy_autotyper.engine import MODE_EXACT_PASTE, MODE_NORMAL_TYPE, MODE_SMART_CODE
from abedy_autotyper.ui import AbedyAutoTyperApp, UpdateDialog
from abedy_autotyper.updater import ReleaseInfo


@unittest.skipUnless(os.name == "nt", "Windows Tkinter GUI integration test")
class UiIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = AbedyAutoTyperApp(check_updates_on_start=False)
        self.app.withdraw()
        self.app.update_idletasks()

    def tearDown(self) -> None:
        try:
            self.app._close()
        except Exception:
            pass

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
        self.assertEqual(str(self.app.start_button.cget("state")), "disabled")
        self.assertEqual(str(self.app.stop_button.cget("state")), "normal")
        # Speed slider stays enabled and updates live speed while active
        self.assertEqual(str(self.app.speed_scale.cget("state")), "normal")
        self.app.speed.set(220)
        self.app._on_speed_changed()
        self.assertEqual(self.app.live_speed.get(), (220, False))

        self.app.toggle_pause()
        self.assertTrue(self.app.pause_event.is_set())
        self.assertEqual(self.app.state_badge_var.get(), "PAUSED")
        self.app.toggle_pause()
        self.assertFalse(self.app.pause_event.is_set())

        self.app.stop()
        self.assertFalse(self.app.active)
        self.assertIsNone(self.app.countdown_id)
        self.assertEqual(str(self.app.start_button.cget("state")), "normal")
        self.assertEqual(self.app.state_badge_var.get(), "STOPPED")
        self.assertEqual(self.app.status.get(), "Stopped before typing started.")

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
