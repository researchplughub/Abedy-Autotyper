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
        self.assertIn("Completed Exact Paste", result)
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
        self.assertIn("Completed 60 chars", result)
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
