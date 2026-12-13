"""Typing, Smart Code indentation planning, live speed control, and Exact Paste engine."""

from __future__ import annotations

from dataclasses import dataclass
import threading
import time
from typing import Callable, Optional, Protocol

from . import win32_api

MODE_EXACT_PASTE = "paste"
MODE_NORMAL_TYPE = "type"
MODE_SMART_CODE = "smart_code"
VALID_MODES = (MODE_EXACT_PASTE, MODE_NORMAL_TYPE, MODE_SMART_CODE)
VALID_PASTE_SHORTCUTS = ("ctrl+v", "ctrl+shift+v")


@dataclass(frozen=True)
class JobConfig:
    """Immutable configuration snapshot for a single AutoTyper execution run."""

    text: str
    mode: str = MODE_EXACT_PASTE
    laps: int = 1
    speed: int = 80
    max_speed: bool = False
    paste_shortcut: str = "ctrl+v"
    restore_clipboard: bool = False
    newline_between_laps: bool = True
    smart_indent: bool = True


class LiveSpeedControl:
    """Thread-safe speed settings shared between UI controls and the active worker."""

    def __init__(self, speed: int = 80, max_speed: bool = False) -> None:
        self._lock = threading.Lock()
        self._speed = max(1, min(300, int(speed)))
        self._max_speed = bool(max_speed)

    def get(self) -> tuple[int, bool]:
        with self._lock:
            return self._speed, self._max_speed

    def set(self, speed: int, max_speed: bool) -> None:
        with self._lock:
            self._speed = max(1, min(300, int(speed)))
            self._max_speed = bool(max_speed)


class InputBackend(Protocol):
    """Abstraction over Win32 input/clipboard operations for testability."""

    def get_clipboard_text(self) -> Optional[str]: ...
    def set_clipboard_text(self, text: str) -> None: ...
    def press_paste(self, shortcut: str) -> None: ...
    def send_char(self, ch: str) -> None: ...
    def release_modifiers(self, force_common: bool = False) -> None: ...


class Win32Backend:
    """Default production backend delegating to abedy_autotyper.win32_api."""

    def get_clipboard_text(self) -> Optional[str]:
        return win32_api.get_clipboard_text()

    def set_clipboard_text(self, text: str) -> None:
        win32_api.set_clipboard_text(text)

    def press_paste(self, shortcut: str) -> None:
        win32_api.press_paste(shortcut)

    def send_char(self, ch: str) -> None:
        win32_api.send_char(ch)

    def release_modifiers(self, force_common: bool = False) -> None:
        win32_api.release_modifiers(force_common=force_common)


def _leading_whitespace(line: str) -> str:
    idx = 0
    while idx < len(line) and line[idx] in (" ", "\t"):
        idx += 1
    return line[:idx]


def prepare_smart_code_text(text: str, smart_indent: bool = True) -> str:
    """Prepare code text for character-by-character typing.

    When smart_indent is True, skips leading whitespace on a line that repeats the
    previous non-empty line's auto-inserted indentation (as in VS Code).
    Never emits Backspace or Delete, so existing editor text is never deleted.
    """
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    if not smart_indent:
        return normalized

    lines = normalized.split("\n")
    if not lines:
        return ""

    result: list[str] = [lines[0]]
    expected_auto_indent = _leading_whitespace(lines[0]) if lines[0].strip() else ""

    for line in lines[1:]:
        ws = _leading_whitespace(line)
        body = line[len(ws) :]
        if not body:
            result.append("")
            continue

        if expected_auto_indent and ws.startswith(expected_auto_indent):
            result.append(ws[len(expected_auto_indent) :] + body)
        elif expected_auto_indent and expected_auto_indent.startswith(ws):
            # Dedent line: never blindly send Backspace/Delete; avoid piling more spaces.
            result.append(body)
        else:
            result.append(line)
        expected_auto_indent = ws

    return "\n".join(result)


class AutoTyperEngine:
    """Executes paste or keystroke jobs with live speed, pause, and stop control."""

    def __init__(
        self,
        backend: Optional[InputBackend] = None,
        clock: Callable[[], float] = time.perf_counter,
        sleeper: Callable[[float], None] = time.sleep,
        use_high_res_timer: bool = True,
    ) -> None:
        self.backend = backend if backend is not None else Win32Backend()
        self.clock = clock
        self.sleeper = sleeper
        self.use_high_res_timer = use_high_res_timer

    def _wait_if_paused(
        self,
        stop_event: threading.Event,
        pause_event: threading.Event,
    ) -> float:
        """Block while paused; return total paused duration in seconds."""
        if not pause_event.is_set() or stop_event.is_set():
            return 0.0
        pause_start = self.clock()
        while pause_event.is_set() and not stop_event.is_set():
            self.sleeper(0.02)
        return max(0.0, self.clock() - pause_start)

    def _wait_seconds(
        self,
        seconds: float,
        stop_event: threading.Event,
        pause_event: threading.Event,
    ) -> tuple[bool, float]:
        """Sleep for `seconds` while honoring pause/stop. Returns (completed, paused_time)."""
        if stop_event.is_set():
            return False, 0.0
        paused_total = self._wait_if_paused(stop_event, pause_event)
        if stop_event.is_set():
            return False, paused_total
        if seconds <= 0:
            return True, paused_total

        deadline = self.clock() + seconds
        while True:
            if stop_event.is_set():
                return False, paused_total
            if pause_event.is_set():
                paused = self._wait_if_paused(stop_event, pause_event)
                paused_total += paused
                deadline += paused
                continue
            remaining = deadline - self.clock()
            if remaining <= 0:
                return True, paused_total
            if remaining > 0.002:
                self.sleeper(min(0.015, remaining - 0.001))
            else:
                while not stop_event.is_set() and not pause_event.is_set():
                    if self.clock() >= deadline:
                        return True, paused_total

    def run(
        self,
        config: JobConfig,
        stop_event: threading.Event,
        pause_event: threading.Event,
        on_status: Optional[Callable[[str], None]] = None,
        on_progress: Optional[Callable[[float], None]] = None,
        on_speed: Optional[Callable[[float], None]] = None,
        on_lap: Optional[Callable[[int, int], None]] = None,
        speed_control: Optional[LiveSpeedControl] = None,
    ) -> str:
        """Execute a JobConfig synchronously (intended for a worker thread)."""
        def emit_status(msg: str) -> None:
            if on_status is not None:
                on_status(msg)

        def emit_progress(pct: float) -> None:
            if on_progress is not None:
                on_progress(max(0.0, min(100.0, pct)))

        def emit_speed(cps: float) -> None:
            if on_speed is not None:
                on_speed(max(0.0, cps))

        def emit_lap(current_lap: int, total_laps: int) -> None:
            if on_lap is not None:
                on_lap(current_lap, total_laps)

        if config.mode not in VALID_MODES:
            return f"Error: Unsupported mode '{config.mode}'."

        active_speed = (
            speed_control
            if speed_control is not None
            else LiveSpeedControl(config.speed, config.max_speed)
        )

        previous_clipboard: Optional[str] = None
        can_restore = False
        result = "Completed successfully."

        try:
            if config.mode == MODE_EXACT_PASTE:
                if config.restore_clipboard:
                    previous_clipboard = self.backend.get_clipboard_text()
                    can_restore = previous_clipboard is not None

                line_sep = "\r\n" if "\r\n" in config.text else "\n"
                post_paste_wait = 0.75 if (config.laps > 1 or can_restore) else 0.2
                for lap in range(config.laps):
                    if stop_event.is_set():
                        break
                    ok, _ = self._wait_seconds(0.0, stop_event, pause_event)
                    if not ok:
                        break
                    emit_lap(lap + 1, config.laps)
                    emit_status(f"Typing (Exact Paste): lap {lap + 1} of {config.laps}...")
                    segment = (line_sep if lap > 0 and config.newline_between_laps else "") + config.text
                    self.backend.set_clipboard_text(segment)
                    ok, _ = self._wait_seconds(0.0, stop_event, pause_event)
                    if not ok:
                        break
                    self.backend.press_paste(config.paste_shortcut)
                    emit_progress((lap + 1) / config.laps * 100.0)
                    ok, _ = self._wait_seconds(post_paste_wait, stop_event, pause_event)
                    if not ok:
                        break

                if stop_event.is_set():
                    result = "Stopped."
                else:
                    result = f"Completed Exact Paste ({config.laps} lap{'s' if config.laps != 1 else ''})."
            else:
                if config.mode == MODE_SMART_CODE:
                    typed = prepare_smart_code_text(config.text, smart_indent=config.smart_indent)
                    mode_label = "Smart Code"
                else:
                    typed = config.text.replace("\r\n", "\n").replace("\r", "\n")
                    mode_label = "Typing"

                total = len(typed) * config.laps + ((config.laps - 1) if config.newline_between_laps else 0)
                if total == 0:
                    emit_progress(100.0)
                    return "Completed (nothing left to type after indent adjustment)."

                completed = 0
                active_start = self.clock()
                paused_total = 0.0
                win_start = active_start
                win_chars = 0

                timer_ctx = win32_api.HighResTimer(1) if self.use_high_res_timer else _NullTimer()
                with timer_ctx:
                    next_deadline = self.clock()

                    def pace_step() -> bool:
                        nonlocal next_deadline, paused_total, win_start, win_chars
                        now = self.clock()
                        win_chars += 1
                        win_elapsed = now - win_start
                        if win_elapsed >= 0.25:
                            emit_speed(win_chars / win_elapsed)
                            win_start = now
                            win_chars = 0

                        cur_speed, is_max = active_speed.get()
                        if is_max:
                            next_deadline = now
                            return not stop_event.is_set()

                        interval = 1.0 / max(1, cur_speed)
                        target = next_deadline + interval
                        # Re-anchor smoothly if speed changed upward or OS stalled
                        if target < now - interval * 2 or target > now + interval * 2:
                            target = now + interval
                        next_deadline = target
                        ok, p = self._wait_seconds(target - now, stop_event, pause_event)
                        paused_total += p
                        if p > 0:
                            win_start = self.clock()
                            win_chars = 0
                            next_deadline = win_start
                        return ok

                    for lap in range(config.laps):
                        if stop_event.is_set():
                            break
                        emit_lap(lap + 1, config.laps)
                        if lap > 0 and config.newline_between_laps:
                            paused = self._wait_if_paused(stop_event, pause_event)
                            paused_total += paused
                            if paused > 0:
                                win_start = self.clock()
                                win_chars = 0
                                next_deadline = win_start
                            if stop_event.is_set():
                                break
                            self.backend.send_char("\n")
                            completed += 1
                            if completed == total or completed % 10 == 0:
                                emit_progress(completed / total * 100.0)
                            if not pace_step():
                                break

                        emit_status(f"{mode_label}: lap {lap + 1} of {config.laps}... (F8 Stop / F9 Pause)")
                        for ch in typed:
                            paused = self._wait_if_paused(stop_event, pause_event)
                            paused_total += paused
                            if paused > 0:
                                win_start = self.clock()
                                win_chars = 0
                                next_deadline = win_start
                            if stop_event.is_set():
                                break
                            self.backend.send_char(ch)
                            completed += 1
                            if completed % 8 == 0 or completed == total:
                                emit_progress(completed / total * 100.0)
                            if not pace_step():
                                break
                        if stop_event.is_set():
                            break

                active_elapsed = max(0.001, (self.clock() - active_start) - paused_total)
                actual_cps = completed / active_elapsed
                emit_speed(actual_cps)
                if stop_event.is_set():
                    result = f"Stopped ({completed}/{total} chars sent, ~{actual_cps:.0f} chars/s)."
                else:
                    result = (
                        f"Completed {completed} chars in {active_elapsed:.2f}s "
                        f"(~{actual_cps:.0f} chars/s actual)."
                    )
        except Exception as exc:
            result = f"Error: {exc}"
        finally:
            self.backend.release_modifiers(force_common=stop_event.is_set())
            if config.mode == MODE_EXACT_PASTE and config.restore_clipboard and can_restore:
                try:
                    self.backend.set_clipboard_text(previous_clipboard or "")
                except Exception:
                    result += " Clipboard text could not be restored."
        return result


class _NullTimer:
    def __enter__(self) -> "_NullTimer":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None
