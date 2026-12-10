"""Typing, Smart Code indentation planning, and Exact Paste execution engine."""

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
            # Keep empty lines clean without disturbing tracked block indentation.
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
    """Executes paste or keystroke jobs with pause, stop, and timing control."""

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
                # Short sub-2ms finish for high-speed CPS accuracy.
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
    ) -> str:
        """Execute a JobConfig synchronously (intended for a worker thread)."""
        def emit_status(msg: str) -> None:
            if on_status is not None:
                on_status(msg)

        def emit_progress(pct: float) -> None:
            if on_progress is not None:
                on_progress(max(0.0, min(100.0, pct)))

        if config.mode not in VALID_MODES:
            return f"Error: Unsupported mode '{config.mode}'."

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
                    emit_status(f"Exact Paste: lap {lap + 1} of {config.laps}...")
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
                interval = 0.0 if config.max_speed else (1.0 / max(1, config.speed))

                timer_ctx = win32_api.HighResTimer(1) if self.use_high_res_timer else _NullTimer()
                with timer_ctx:
                    next_deadline = self.clock()
                    for lap in range(config.laps):
                        if stop_event.is_set():
                            break
                        if lap > 0 and config.newline_between_laps:
                            paused_total += self._wait_if_paused(stop_event, pause_event)
                            if stop_event.is_set():
                                break
                            self.backend.send_char("\n")
                            completed += 1
                            if completed == total or completed % 12 == 0:
                                emit_progress(completed / total * 100.0)
                            if interval > 0:
                                next_deadline = max(next_deadline + interval, self.clock())
                                ok, p = self._wait_seconds(next_deadline - self.clock(), stop_event, pause_event)
                                paused_total += p
                                if not ok:
                                    break

                        emit_status(f"{mode_label}: lap {lap + 1} of {config.laps}... (F8 Stop / F9 Pause)")
                        for ch in typed:
                            paused_total += self._wait_if_paused(stop_event, pause_event)
                            if stop_event.is_set():
                                break
                            self.backend.send_char(ch)
                            completed += 1
                            if completed % 12 == 0 or completed == total:
                                emit_progress(completed / total * 100.0)
                            if interval > 0:
                                target = next_deadline + interval
                                now = self.clock()
                                if now - target > interval * 3:
                                    target = now + interval
                                next_deadline = target
                                ok, p = self._wait_seconds(target - now, stop_event, pause_event)
                                paused_total += p
                                if not ok:
                                    break
                        if stop_event.is_set():
                            break

                active_elapsed = max(0.001, (self.clock() - active_start) - paused_total)
                actual_cps = completed / active_elapsed
                if stop_event.is_set():
                    result = f"Stopped ({completed}/{total} chars sent)."
                else:
                    result = (
                        f"Completed {completed} chars in {active_elapsed:.2f}s "
                        f"(~{actual_cps:.0f} chars/s achieved)."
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
