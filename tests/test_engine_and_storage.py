"""Tests for AutoTyperEngine, Smart Code indentation, and source storage safety."""

from pathlib import Path
import tempfile
import threading
import time
import unittest

from abedy_autotyper.engine import (
    MODE_EXACT_PASTE,
    MODE_NORMAL_TYPE,
    MODE_SMART_CODE,
    AutoTyperEngine,
    JobConfig,
    LiveSpeedControl,
    prepare_smart_code_text,
)
from abedy_autotyper.storage import decode_source_bytes, is_same_path, save_backup_snapshot


class FakeBackend:
    def __init__(self, initial_clipboard=None) -> None:
        self.clipboard = initial_clipboard
        self.clipboard_history: list[str] = []
        self.pastes: list[tuple[str, str]] = []
        self.typed_chars: list[str] = []
        self.release_calls: list[bool] = []

    def get_clipboard_text(self):
        return self.clipboard

    def set_clipboard_text(self, text: str) -> None:
        self.clipboard = text
        self.clipboard_history.append(text)

    def press_paste(self, shortcut: str) -> None:
        self.pastes.append((shortcut, self.clipboard or ""))

    def send_char(self, ch: str) -> None:
        self.typed_chars.append(ch)

    def release_modifiers(self, force_common: bool = False) -> None:
        self.release_calls.append(force_common)


class EngineAndStorageTests(unittest.TestCase):
    def test_smart_code_skips_repeated_auto_indent_and_never_deletes(self) -> None:
        code = (
            "def greet(name):\n"
            "    if name:\n"
            "        print(name)\n"
            "\n"
            "    return True\n"
            "x = 1"
        )
        planned = prepare_smart_code_text(code, smart_indent=True)
        self.assertNotIn("\x08", planned)
        self.assertNotIn("\x7f", planned)
        self.assertEqual(
            planned,
            "def greet(name):\n"
            "    if name:\n"
            "    print(name)\n"
            "\n"
            "return True\n"
            "x = 1",
        )
        # Optional flag disabled preserves exact leading spaces
        self.assertEqual(prepare_smart_code_text(code, smart_indent=False), code)

    def test_exact_paste_preserves_crlf_and_restores_clipboard(self) -> None:
        backend = FakeBackend(initial_clipboard="prior text")
        engine = AutoTyperEngine(backend=backend, sleeper=lambda _s: None, use_high_res_timer=False)
        src = "line1\r\n\tline2  \r\n"
        cfg = JobConfig(
            text=src,
            mode=MODE_EXACT_PASTE,
            laps=2,
            paste_shortcut="ctrl+shift+v",
            restore_clipboard=True,
            newline_between_laps=True,
        )
        result = engine.run(cfg, threading.Event(), threading.Event())
        self.assertTrue(result.startswith("Typing Completed Successfully"))
        self.assertIn("Exact Paste", result)
        self.assertEqual(
            backend.pastes,
            [
                ("ctrl+shift+v", src),
                ("ctrl+shift+v", "\r\n" + src),
            ],
        )
        self.assertEqual(backend.clipboard, "prior text")
        self.assertTrue(backend.release_calls)

    def test_normal_type_symbols_and_max_speed(self) -> None:
        backend = FakeBackend()
        engine = AutoTyperEngine(backend=backend, use_high_res_timer=False)
        src = "a = {'k': [1, 2], \"s\": \"\\n\"} # 🚀"
        cfg = JobConfig(text=src, mode=MODE_NORMAL_TYPE, laps=1, speed=300, max_speed=True)
        result = engine.run(cfg, threading.Event(), threading.Event())
        self.assertIn("Completed", result)
        self.assertEqual("".join(backend.typed_chars), src)

    def test_smart_code_mode_execution(self) -> None:
        backend = FakeBackend()
        engine = AutoTyperEngine(backend=backend, sleeper=lambda _s: None, use_high_res_timer=False)
        src = "if True:\r\n    pass"
        cfg = JobConfig(text=src, mode=MODE_SMART_CODE, laps=1, max_speed=True, smart_indent=True)
        engine.run(cfg, threading.Event(), threading.Event())
        self.assertEqual("".join(backend.typed_chars), "if True:\n    pass")

    def test_pause_resume_and_stop_mid_typing(self) -> None:
        backend = FakeBackend()
        engine = AutoTyperEngine(backend=backend, use_high_res_timer=False)
        stop_event = threading.Event()
        pause_event = threading.Event()
        cfg = JobConfig(text="A" * 200, mode=MODE_NORMAL_TYPE, laps=1, speed=120)

        t = threading.Thread(
            target=engine.run,
            args=(cfg, stop_event, pause_event),
            daemon=True,
        )
        t.start()
        time.sleep(0.06)
        pause_event.set()
        time.sleep(0.05)
        count_paused = len(backend.typed_chars)
        time.sleep(0.08)
        self.assertEqual(len(backend.typed_chars), count_paused)

        pause_event.clear()
        time.sleep(0.06)
        self.assertGreater(len(backend.typed_chars), count_paused)

        stop_event.set()
        t.join(timeout=1.5)
        self.assertFalse(t.is_alive())
        self.assertIn(True, backend.release_calls)

    def test_high_speed_typing_throughput(self) -> None:
        backend = FakeBackend()
        engine = AutoTyperEngine(backend=backend, use_high_res_timer=True)
        cfg = JobConfig(text="x" * 60, mode=MODE_NORMAL_TYPE, laps=1, speed=250, max_speed=False)
        t0 = time.perf_counter()
        result = engine.run(cfg, threading.Event(), threading.Event())
        elapsed = time.perf_counter() - t0
        self.assertEqual(len(backend.typed_chars), 60)
        self.assertTrue(result.startswith("Typing Completed Successfully"))
        self.assertIn("60/60 chars", result)
        # 60 chars at 250 cps should be ~0.24s, definitely faster than 15.6ms*60 = 0.94s
        self.assertLess(elapsed, 0.65)

    def test_live_speed_change_mid_typing_and_telemetry(self) -> None:
        backend = FakeBackend()
        engine = AutoTyperEngine(backend=backend, use_high_res_timer=True)
        live = LiveSpeedControl(15, False)
        laps_seen: list[tuple[int, int]] = []
        speeds_seen: list[float] = []
        cfg = JobConfig(text="a" * 30, mode=MODE_NORMAL_TYPE, laps=2, speed=15, newline_between_laps=True)

        t = threading.Thread(
            target=engine.run,
            args=(cfg, threading.Event(), threading.Event()),
            kwargs={
                "on_speed": speeds_seen.append,
                "on_lap": lambda c, tot: laps_seen.append((c, tot)),
                "speed_control": live,
            },
            daemon=True,
        )
        t0 = time.perf_counter()
        t.start()
        time.sleep(0.12)
        live.set(300, True)
        t.join(timeout=2.0)
        elapsed = time.perf_counter() - t0
        self.assertFalse(t.is_alive())
        self.assertEqual(laps_seen, [(1, 2), (2, 2)])
        self.assertTrue(speeds_seen)
        # At 15 cps without live speedup, 61 chars would take ~4.0s
        self.assertLess(elapsed, 1.5)

    def test_actual_speed_measures_real_throughput_when_target_throttled(self) -> None:
        class SlowBackend(FakeBackend):
            def send_char(self, ch: str) -> None:
                time.sleep(0.015)
                super().send_char(ch)

        backend = SlowBackend()
        engine = AutoTyperEngine(backend=backend, use_high_res_timer=True)
        speeds_seen: list[float] = []
        cfg = JobConfig(text="z" * 25, mode=MODE_NORMAL_TYPE, laps=1, speed=300, max_speed=False)
        result = engine.run(
            cfg,
            threading.Event(),
            threading.Event(),
            on_speed=speeds_seen.append,
        )
        self.assertTrue(speeds_seen)
        # Real throughput with 15ms/char backend must be well below 300 target (~50-70 cps)
        self.assertLess(speeds_seen[-1], 110.0)
        self.assertTrue(result.startswith("Typing Completed Successfully"))
        self.assertIn("chars/s", result)

    def test_normal_message_multiline_python_and_repeated_laps_smooth_progress(self) -> None:
        backend = FakeBackend()
        engine = AutoTyperEngine(backend=backend, sleeper=lambda _s: None, use_high_res_timer=False)

        # 1) Normal message across 3 laps
        msg = "Hello team, build passed!"
        prog_msg: list[float] = []
        laps_msg: list[tuple[int, int]] = []
        engine.run(
            JobConfig(text=msg, mode=MODE_NORMAL_TYPE, laps=3, max_speed=True, newline_between_laps=True),
            threading.Event(),
            threading.Event(),
            on_progress=prog_msg.append,
            on_lap=lambda c, t: laps_msg.append((c, t)),
        )
        self.assertEqual("".join(backend.typed_chars), f"{msg}\n{msg}\n{msg}")
        self.assertEqual(laps_msg, [(1, 3), (2, 3), (3, 3)])
        # Smooth progress updates on every character when total <= 200
        self.assertGreater(len(prog_msg), 50)
        self.assertEqual(prog_msg[-1], 100.0)

        # 2) Multiline Python code across 2 laps (Smart Code + Exact Paste)
        py_code = "def add(a, b):\n    return a + b\n"
        backend.typed_chars.clear()
        engine.run(
            JobConfig(text=py_code, mode=MODE_SMART_CODE, laps=2, max_speed=True, smart_indent=True),
            threading.Event(),
            threading.Event(),
        )
        self.assertEqual("".join(backend.typed_chars), f"{py_code}\n{py_code}")

        backend_paste = FakeBackend()
        engine_paste = AutoTyperEngine(backend=backend_paste, sleeper=lambda _s: None, use_high_res_timer=False)
        engine_paste.run(
            JobConfig(text=py_code, mode=MODE_EXACT_PASTE, laps=2, newline_between_laps=True),
            threading.Event(),
            threading.Event(),
        )
        self.assertEqual(len(backend_paste.pastes), 2)
        self.assertEqual(backend_paste.pastes[0][1], py_code)
        self.assertEqual(backend_paste.pastes[1][1], "\n" + py_code)

    def test_normal_auto_type_across_speed_tiers_5_to_300_cps(self) -> None:
        sample = "Hello\tWorld!\n"
        for cps, count in ((5, 4), (10, 6), (20, 10), (50, 15), (100, 25), (300, 45)):
            text = (sample * ((count // len(sample)) + 1))[:count]
            backend = FakeBackend(initial_clipboard="keep-me")
            engine = AutoTyperEngine(backend=backend, use_high_res_timer=True)
            counts_seen: list[tuple[int, int]] = []
            result = engine.run(
                JobConfig(text=text, mode=MODE_NORMAL_TYPE, laps=1, speed=cps, max_speed=False),
                threading.Event(),
                threading.Event(),
                on_counts=lambda d, t: counts_seen.append((d, t)),
            )
            self.assertEqual("".join(backend.typed_chars), text)
            self.assertEqual(backend.clipboard_history, [])
            self.assertEqual(backend.pastes, [])
            self.assertEqual(counts_seen[0], (0, len(text)))
            self.assertEqual(counts_seen[-1], (len(text), len(text)))
            self.assertTrue(result.startswith("Typing Completed Successfully"))

    def test_single_input_event_counted_once_and_failed_input_not_counted(self) -> None:
        class FailingFourthBackend(FakeBackend):
            def send_char(self, ch: str) -> None:
                if len(self.typed_chars) >= 3:
                    raise OSError(5, "Access denied")
                super().send_char(ch)

        backend = FailingFourthBackend()
        engine = AutoTyperEngine(backend=backend, sleeper=lambda _s: None, use_high_res_timer=False)
        counts_seen: list[tuple[int, int]] = []
        result = engine.run(
            JobConfig(text="abcdef", mode=MODE_NORMAL_TYPE, laps=1, max_speed=True),
            threading.Event(),
            threading.Event(),
            on_counts=lambda d, t: counts_seen.append((d, t)),
        )
        self.assertEqual(len(backend.typed_chars), 3)
        self.assertEqual(counts_seen[-1], (3, 6))
        self.assertTrue(result.startswith("Error:"))

    def test_progress_freezes_on_pause_resumes_and_preserves_partial_on_stop(self) -> None:
        backend = FakeBackend()
        engine = AutoTyperEngine(backend=backend, use_high_res_timer=False)
        stop_event = threading.Event()
        pause_event = threading.Event()
        counts_seen: list[tuple[int, int]] = []
        cfg = JobConfig(text="0123456789" * 6, mode=MODE_NORMAL_TYPE, laps=1, speed=60)

        t = threading.Thread(
            target=engine.run,
            args=(cfg, stop_event, pause_event),
            kwargs={"on_counts": lambda d, tot: counts_seen.append((d, tot))},
            daemon=True,
        )
        t.start()
        time.sleep(0.12)
        pause_event.set()
        time.sleep(0.05)
        paused_snapshot = counts_seen[-1]
        time.sleep(0.10)
        # Progress froze immediately while paused
        self.assertEqual(counts_seen[-1], paused_snapshot)

        pause_event.clear()
        time.sleep(0.12)
        self.assertGreater(counts_seen[-1][0], paused_snapshot[0])
        stop_event.set()
        t.join(timeout=1.5)
        final_done, final_total = counts_seen[-1]
        self.assertLess(final_done, final_total)
        self.assertEqual(final_done, len(backend.typed_chars))

    def test_storage_decoding_and_backup_protection(self) -> None:
        utf16_bytes = "hello\r\nworld".encode("utf-16")
        decoded, enc = decode_source_bytes(utf16_bytes)
        self.assertEqual(enc, "utf-16")
        self.assertEqual(decoded, "hello\r\nworld")

        raw_crlf = b"line1\r\nline2\r\n"
        with tempfile.TemporaryDirectory() as tmp:
            bak_dir = save_backup_snapshot(
                source_text="line1\nline2\n",
                original_bytes=raw_crlf,
                is_modified=False,
                backup_folder=Path(tmp),
            )
            self.assertIsNotNone(bak_dir)
            files = list(Path(tmp).glob("*.bak"))
            self.assertEqual(len(files), 1)
            self.assertEqual(files[0].read_bytes(), raw_crlf)

            sample = Path(tmp) / "orig.py"
            sample.write_text("print(1)\n", encoding="utf-8")
            self.assertTrue(is_same_path(sample, str(sample)))


if __name__ == "__main__":
    unittest.main()
