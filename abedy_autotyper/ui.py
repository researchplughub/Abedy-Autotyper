"""Tkinter desktop GUI for Abedy AutoTyper."""

from __future__ import annotations

import os
from pathlib import Path
import queue
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Optional
import webbrowser

from .engine import (
    MODE_EXACT_PASTE,
    MODE_NORMAL_TYPE,
    MODE_SMART_CODE,
    AutoTyperEngine,
    JobConfig,
    LiveSpeedControl,
    calculate_total_chars,
)
from .hotkeys import (
    PAUSE_PRESETS,
    STOP_PRESETS,
    HotkeyManager,
    HotkeyRegistrationResult,
)
from .storage import (
    decode_source_bytes,
    is_same_path,
    load_user_settings,
    save_backup_snapshot,
    save_user_settings,
)
from .updater import (
    ReleaseInfo,
    check_for_update,
    download_release_exe,
    is_frozen_exe,
    launch_restart_updater,
)
from .version import APP_NAME, APP_TITLE, APP_VERSION
from .win32_api import (
    enable_dpi_awareness,
    get_clipboard_text,
    release_modifiers,
    verify_input_struct_size,
)


def _resource_path(relative_path: str) -> Path:
    """Resolve bundled PyInstaller or source-tree asset paths."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / relative_path


class GreenProgressBar(tk.Canvas):
    """Permanently green, character-driven progress bar unaffected by Windows theme colors."""

    BAR_GREEN = "#22a559"
    TROUGH_BG = "#e3e8f0"
    BORDER_COLOR = "#c0ccd9"

    def __init__(self, master: tk.Misc, height: int = 18) -> None:
        super().__init__(
            master,
            height=height,
            bg=self.TROUGH_BG,
            highlightthickness=1,
            highlightbackground=self.BORDER_COLOR,
            bd=0,
        )
        self._percent = 0.0
        self._rect_id = self.create_rectangle(0, 0, 0, height, fill=self.BAR_GREEN, outline="")
        self.bind("<Configure>", lambda _e: self._redraw())

    def get(self) -> float:
        return self._percent

    def set(self, percent: float) -> None:
        self._percent = max(0.0, min(100.0, float(percent)))
        self._redraw()

    def _redraw(self) -> None:
        w = max(0, self.winfo_width())
        h = max(1, self.winfo_height())
        fill_w = int(round((self._percent / 100.0) * w))
        self.coords(self._rect_id, 0, 0, fill_w, h)
        self.itemconfigure(self._rect_id, fill=self.BAR_GREEN)


class UpdateDialog(tk.Toplevel):
    """Modal popup notifying the user of a newer GitHub release with Restart-to-Update."""

    def __init__(self, parent: "AbedyAutoTyperApp", release: ReleaseInfo) -> None:
        super().__init__(parent)
        self.parent_app = parent
        self.release = release
        self._downloading = False
        self._msg_queue: queue.Queue[tuple[str, object]] = queue.Queue()

        self.title(f"Update Available - {APP_NAME}")
        self.configure(bg="#f3f5f9")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", self._on_later)

        header = tk.Frame(self, bg="#14253d", padx=16, pady=12)
        header.pack(fill="x")
        tk.Label(
            header,
            text=f"New Update Available: v{release.version}",
            bg="#14253d",
            fg="white",
            font=("Segoe UI", 12, "bold"),
        ).pack(anchor="w")
        tk.Label(
            header,
            text=f"Installed: v{APP_VERSION}   ->   Latest: v{release.version}",
            bg="#14253d",
            fg="#b9cce2",
            font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(2, 0))

        body = tk.Frame(self, bg="#f3f5f9", padx=16, pady=12)
        body.pack(fill="both", expand=True)

        tk.Label(
            body,
            text="What's new:",
            bg="#f3f5f9",
            fg="#223246",
            font=("Segoe UI", 9, "bold"),
        ).pack(anchor="w", pady=(0, 4))

        notes_frame = tk.Frame(body, bg="#dce3ee", bd=1, relief="solid")
        notes_frame.pack(fill="both", expand=True, pady=(0, 10))
        notes_box = tk.Text(
            notes_frame,
            width=54,
            height=7,
            wrap="word",
            font=("Segoe UI", 9),
            bg="white",
            fg="#1c2937",
            padx=8,
            pady=6,
            relief="flat",
        )
        notes_box.insert(
            "1.0",
            release.notes if release.notes else f"Abedy AutoTyper v{release.version} is ready on GitHub.",
        )
        notes_box.config(state="disabled")
        notes_box.pack(fill="both", expand=True)

        self.progress_var = tk.DoubleVar(value=0.0)
        self.status_var = tk.StringVar(
            value="Click 'Restart to Update' to install automatically."
            if (is_frozen_exe() and release.exe_url)
            else "Download the latest release from GitHub."
        )
        self.progress_bar = ttk.Progressbar(body, maximum=100, variable=self.progress_var)
        self.progress_bar.pack(fill="x", pady=(0, 4))
        tk.Label(
            body,
            textvariable=self.status_var,
            bg="#f3f5f9",
            fg="#324861",
            anchor="w",
            font=("Segoe UI", 8),
        ).pack(fill="x", pady=(0, 10))

        btn_row = tk.Frame(body, bg="#f3f5f9")
        btn_row.pack(fill="x")

        self.update_btn: Optional[tk.Button] = None
        if is_frozen_exe() and release.exe_url:
            self.update_btn = tk.Button(
                btn_row,
                text="Restart to Update",
                font=("Segoe UI", 9, "bold"),
                bg="#1264c8",
                fg="white",
                activebackground="#0e54aa",
                activeforeground="white",
                relief="flat",
                cursor="hand2",
                padx=14,
                pady=6,
                command=self._start_download_and_restart,
            )
            self.update_btn.pack(side="left", padx=(0, 8))

        self.page_btn = tk.Button(
            btn_row,
            text="Open Download Page",
            font=("Segoe UI", 9, "bold"),
            bg="#e4eaf3",
            fg="#1b2b3d",
            activebackground="#d3deee",
            relief="flat",
            cursor="hand2",
            padx=12,
            pady=6,
            command=self._open_page,
        )
        self.page_btn.pack(side="left")

        self.later_btn = tk.Button(
            btn_row,
            text="Later",
            font=("Segoe UI", 9),
            bg="#e4eaf3",
            fg="#1b2b3d",
            activebackground="#d3deee",
            relief="flat",
            cursor="hand2",
            padx=12,
            pady=6,
            command=self._on_later,
        )
        self.later_btn.pack(side="right")

        self._center_over_parent()
        self.after(60, self._poll_download)

    def _center_over_parent(self) -> None:
        self.update_idletasks()
        pw = self.parent_app.winfo_width()
        ph = self.parent_app.winfo_height()
        px = self.parent_app.winfo_rootx()
        py = self.parent_app.winfo_rooty()
        w = self.winfo_reqwidth()
        h = self.winfo_reqheight()
        x = max(0, px + (pw - w) // 2)
        y = max(0, py + (ph - h) // 2)
        self.geometry(f"+{x}+{y}")

    def _open_page(self) -> None:
        webbrowser.open(self.release.html_url)

    def _on_later(self) -> None:
        if self._downloading:
            return
        self.destroy()

    def _start_download_and_restart(self) -> None:
        if self._downloading:
            return
        self._downloading = True
        if self.update_btn is not None:
            self.update_btn.config(state="disabled", text="Downloading...")
        self.later_btn.config(state="disabled")
        self.status_var.set("Downloading update...")
        threading.Thread(target=self._download_worker, daemon=True).start()

    def _download_worker(self) -> None:
        try:
            staged = download_release_exe(
                self.release,
                on_progress=lambda pct: self._msg_queue.put(("progress", pct)),
            )
            self._msg_queue.put(("ready", staged))
        except Exception as exc:
            self._msg_queue.put(("error", str(exc)))

    def _poll_download(self) -> None:
        if not self.winfo_exists():
            return
        try:
            while True:
                kind, payload = self._msg_queue.get_nowait()
                if kind == "progress":
                    pct = float(payload)
                    self.progress_var.set(pct)
                    self.status_var.set(f"Downloading update... {int(round(pct))}%")
                elif kind == "ready":
                    staged = Path(str(payload))
                    self.status_var.set("Applying update and restarting...")
                    launch_restart_updater(staged)
                    self.destroy()
                    self.parent_app._close()
                    return
                elif kind == "error":
                    self._downloading = False
                    if self.update_btn is not None:
                        self.update_btn.config(state="normal", text="Restart to Update")
                    self.later_btn.config(state="normal")
                    self.status_var.set("Update failed.")
                    messagebox.showerror("Update Failed", str(payload), parent=self)
        except queue.Empty:
            pass
        self.after(60, self._poll_download)


class HotkeysDialog(tk.Toplevel):
    """Dialog allowing users to choose alternative global Stop and Pause/Resume hotkeys."""

    def __init__(self, parent: "AbedyAutoTyperApp") -> None:
        super().__init__(parent)
        self.parent_app = parent
        self.title(f"Global Hotkeys - {APP_NAME}")
        self.configure(bg="#f3f5f9")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        header = tk.Frame(self, bg="#14253d", padx=16, pady=10)
        header.pack(fill="x")
        tk.Label(
            header,
            text="Configure Global Hotkeys",
            bg="#14253d",
            fg="white",
            font=("Segoe UI", 11, "bold"),
        ).pack(anchor="w")
        tk.Label(
            header,
            text="Choose alternatives if another app already uses F8 or F9.",
            bg="#14253d",
            fg="#b9cce2",
            font=("Segoe UI", 8),
        ).pack(anchor="w")

        body = tk.Frame(self, bg="#f3f5f9", padx=16, pady=12)
        body.pack(fill="both", expand=True)

        self.stop_var = tk.StringVar(value=parent.hotkeys.stop_label)
        self.pause_var = tk.StringVar(value=parent.hotkeys.pause_label)
        self.fallback_var = tk.BooleanVar(value=parent.hotkeys.auto_fallback)
        self.feedback_var = tk.StringVar(value="")

        grid = tk.Frame(body, bg="#f3f5f9")
        grid.pack(fill="x", pady=(0, 8))
        tk.Label(grid, text="Stop typing hotkey:", bg="#f3f5f9", font=("Segoe UI", 9, "bold")).grid(
            row=0, column=0, sticky="w", pady=4
        )
        stop_combo = ttk.Combobox(
            grid,
            textvariable=self.stop_var,
            values=[p.label for p in STOP_PRESETS],
            state="readonly",
            width=18,
        )
        stop_combo.grid(row=0, column=1, padx=(12, 0), pady=4, sticky="w")

        tk.Label(
            grid, text="Pause / Resume hotkey:", bg="#f3f5f9", font=("Segoe UI", 9, "bold")
        ).grid(row=1, column=0, sticky="w", pady=4)
        pause_combo = ttk.Combobox(
            grid,
            textvariable=self.pause_var,
            values=[p.label for p in PAUSE_PRESETS],
            state="readonly",
            width=18,
        )
        pause_combo.grid(row=1, column=1, padx=(12, 0), pady=4, sticky="w")

        tk.Checkbutton(
            body,
            text="Automatically fall back to an available shortcut if preferred key is busy",
            variable=self.fallback_var,
            bg="#f3f5f9",
            activebackground="#f3f5f9",
            font=("Segoe UI", 8),
        ).pack(anchor="w", pady=(2, 8))

        tk.Label(
            body,
            textvariable=self.feedback_var,
            bg="#f3f5f9",
            fg="#1f354d",
            wraplength=360,
            justify="left",
            font=("Segoe UI", 8),
        ).pack(fill="x", pady=(0, 10))

        btns = tk.Frame(body, bg="#f3f5f9")
        btns.pack(fill="x")
        tk.Button(
            btns,
            text="Apply & Save",
            font=("Segoe UI", 9, "bold"),
            bg="#1264c8",
            fg="white",
            activebackground="#0e54aa",
            activeforeground="white",
            relief="flat",
            cursor="hand2",
            padx=14,
            pady=5,
            command=self._apply,
        ).pack(side="left")
        tk.Button(
            btns,
            text="Reset F8 / F9",
            font=("Segoe UI", 9),
            bg="#e4eaf3",
            fg="#1b2b3d",
            activebackground="#d3deee",
            relief="flat",
            cursor="hand2",
            padx=10,
            pady=5,
            command=self._reset_defaults,
        ).pack(side="left", padx=8)
        tk.Button(
            btns,
            text="Close",
            font=("Segoe UI", 9),
            bg="#e4eaf3",
            fg="#1b2b3d",
            activebackground="#d3deee",
            relief="flat",
            cursor="hand2",
            padx=12,
            pady=5,
            command=self.destroy,
        ).pack(side="right")

        self._update_feedback(parent.hotkeys.status)
        self._center_over_parent()

    def _center_over_parent(self) -> None:
        self.update_idletasks()
        pw = self.parent_app.winfo_width()
        ph = self.parent_app.winfo_height()
        px = self.parent_app.winfo_rootx()
        py = self.parent_app.winfo_rooty()
        w = self.winfo_reqwidth()
        h = self.winfo_reqheight()
        self.geometry(f"+{max(0, px + (pw - w) // 2)}+{max(0, py + (ph - h) // 2)}")

    def _update_feedback(self, reg: HotkeyRegistrationResult) -> None:
        self.feedback_var.set(self.parent_app._format_hotkey_summary(reg))

    def _reset_defaults(self) -> None:
        self.stop_var.set("F8")
        self.pause_var.set("F9")
        self.fallback_var.set(True)
        self._apply()

    def _apply(self) -> None:
        if self.stop_var.get() == self.pause_var.get():
            messagebox.showerror(
                "Duplicate Hotkey",
                "Stop and Pause/Resume must use different hotkeys.",
                parent=self,
            )
            return
        reg = self.parent_app.reconfigure_hotkeys(
            self.stop_var.get(),
            self.pause_var.get(),
            self.fallback_var.get(),
        )
        self._update_feedback(reg)


class AbedyAutoTyperApp(tk.Tk):
    """Main Tkinter window for Abedy AutoTyper."""

    _STATE_COLORS = {
        "READY": ("#dce6f2", "#1f354d"),
        "COUNTDOWN": ("#fff3cd", "#7a5800"),
        "TYPING": ("#d4edda", "#155724"),
        "PAUSED": ("#ffe8cc", "#8a4b00"),
        "STOPPED": ("#f8d7da", "#721c24"),
        "COMPLETED": ("#d1ecf1", "#0c5460"),
    }

    def __init__(
        self,
        check_updates_on_start: bool = True,
        settings_path: Optional[Path] = None,
    ) -> None:
        super().__init__()
        self.title(APP_TITLE)
        self.configure(bg="#f3f5f9")
        self._apply_icon()
        self._configure_ttk_theme()

        self._settings_path = settings_path
        saved_cfg = load_user_settings(self._settings_path)
        pref_stop = str(saved_cfg.get("stop_hotkey") or "F8")
        pref_pause = str(saved_cfg.get("pause_hotkey") or "F9")
        pref_fallback = bool(saved_cfg.get("hotkey_auto_fallback", True))

        self.filename: Optional[str] = None
        self.original_file_text: Optional[str] = None
        self.original_file_bytes: Optional[bytes] = None
        self.stop_event = threading.Event()
        self.pause_event = threading.Event()
        self.worker: Optional[threading.Thread] = None
        self.engine = AutoTyperEngine()
        self.messages: queue.Queue[tuple[int, str, object]] = queue.Queue()
        self.session = 0
        self.countdown_id: Optional[str] = None
        self.countdown_remaining = 0
        self.active = False
        self.available_release: Optional[ReleaseInfo] = None
        self._pending_update_prompt = False
        self._update_timer_id: Optional[str] = None
        self._poll_id: Optional[str] = None
        self._update_dialog: Optional[UpdateDialog] = None
        self._hotkeys_dialog: Optional[HotkeysDialog] = None
        self._active_stop_label = pref_stop
        self._active_pause_label = pref_pause

        self.mode = tk.StringVar(value=MODE_NORMAL_TYPE)
        self.paste_shortcut = tk.StringVar(value="ctrl+v")
        self.speed = tk.IntVar(value=80)
        self.max_speed = tk.BooleanVar(value=False)
        self.live_speed = LiveSpeedControl(80, False)
        self.delay = tk.IntVar(value=3)
        self.laps = tk.IntVar(value=1)
        self.restore = tk.BooleanVar(value=False)
        self.newline_between_laps = tk.BooleanVar(value=True)
        self.smart_indent = tk.BooleanVar(value=True)

        self.speed_readout = tk.StringVar(value="80 chars/s | 960 wpm / 4800 cpm")
        self.actual_speed_var = tk.StringVar(value="Actual: --")
        self.counts_var = tk.StringVar(value="0 chars | 1 line")
        self.shortcuts_hint_var = tk.StringVar(
            value=f"Shortcuts: Ctrl+O Open | Ctrl+S Save As | Ctrl+A Select All | {pref_stop} Stop | {pref_pause} Pause/Resume"
        )
        self.progress = tk.DoubleVar(value=0.0)
        self.progress_pct_var = tk.StringVar(value="0% (0/0 chars)")
        self.lap_var = tk.StringVar(value="Lap: 0 / 1")
        self.state_badge_var = tk.StringVar(value="READY")
        self.status = tk.StringVar(
            value="Ready. Paste text or code, open a file, or load from clipboard."
        )

        self._lockable_controls: list[tk.Widget] = []
        self._paste_only_controls: list[tk.Widget] = []
        self._type_only_controls: list[tk.Widget] = []
        self._smart_only_controls: list[tk.Widget] = []

        self._make_ui()
        self._fit_window_to_screen()
        self._update_mode_controls()
        self._on_speed_changed()
        self._set_state_badge("READY")

        self.hotkeys = HotkeyManager(
            on_stop=self._on_global_stop_hotkey,
            on_pause=self._on_global_pause_hotkey,
            stop_label=pref_stop,
            pause_label=pref_pause,
            auto_fallback=pref_fallback,
        )
        reg = self.hotkeys.start()
        self._apply_hotkey_status(reg, update_status_bar=True)

        self._poll_id = self.after(40, self._poll)
        if check_updates_on_start:
            self._update_timer_id = self.after(1800, lambda: self.check_updates(silent=True))
        self.protocol("WM_DELETE_WINDOW", self._close)

    def _apply_icon(self) -> None:
        ico_path = _resource_path(os.path.join("assets", "abedy_autotyper.ico"))
        if ico_path.exists():
            try:
                self.iconbitmap(default=str(ico_path))
            except Exception:
                pass

    def _configure_ttk_theme(self) -> None:
        style = ttk.Style(self)
        for theme in ("vista", "xpnative", "clam"):
            if theme in style.theme_names():
                style.theme_use(theme)
                break

    def _fit_window_to_screen(self) -> None:
        """Size and center the window so all controls fit at 100%, 125%, and 150% DPI."""
        self.update_idletasks()
        req_w = self.winfo_reqwidth()
        req_h = self.winfo_reqheight()
        scr_w = self.winfo_screenwidth()
        scr_h = self.winfo_screenheight()

        min_w = min(max(660, req_w), max(480, scr_w - 40))
        min_h = min(max(480, req_h), max(380, scr_h - 60))
        target_w = min(max(min_w, req_w + 60, 820), max(min_w, scr_w - 60))
        target_h = min(max(min_h, req_h + 36, 560), max(min_h, scr_h - 80))

        self.minsize(min_w, min_h)
        pos_x = max(0, (scr_w - target_w) // 2)
        pos_y = max(0, (scr_h - target_h) // 2)
        self.geometry(f"{target_w}x{target_h}+{pos_x}+{pos_y}")

    def _make_ui(self) -> None:
        bg = "#f3f5f9"

        # Compact Header
        header = tk.Frame(self, bg="#14253d", padx=14, pady=7)
        header.pack(fill="x")
        tk.Label(
            header,
            text="ABEDY AUTOTYPER",
            bg="#14253d",
            fg="white",
            font=("Segoe UI", 13, "bold"),
        ).pack(side="left")
        tk.Label(
            header,
            text="Exact Paste  |  Normal Auto-Type  |  Smart Code Typing",
            bg="#14253d",
            fg="#b9cce2",
            font=("Segoe UI", 9),
        ).pack(side="left", padx=(10, 0))
        tk.Label(
            header,
            text=f"v{APP_VERSION}",
            bg="#1e3a5f",
            fg="#d8e7fa",
            font=("Segoe UI", 8, "bold"),
            padx=7,
            pady=2,
        ).pack(side="right")
        self.update_pill = tk.Button(
            header,
            text="",
            bg="#1264c8",
            fg="white",
            activebackground="#0e54aa",
            activeforeground="white",
            relief="flat",
            cursor="hand2",
            font=("Segoe UI", 8, "bold"),
            padx=8,
            pady=2,
            command=self._show_available_update_dialog,
        )

        # Menu bar
        menu = tk.Menu(self)
        file_menu = tk.Menu(menu, tearoff=False)
        file_menu.add_command(label="Open file...    Ctrl+O", command=self.open_file)
        file_menu.add_command(label="Save copy as...    Ctrl+S", command=self.save_file)
        file_menu.add_command(label="Load from clipboard", command=self.load_from_clipboard)
        file_menu.add_command(label="Clear editor", command=self.clear_editor)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self._close)
        menu.add_cascade(label="File", menu=file_menu)

        help_menu = tk.Menu(menu, tearoff=False)
        help_menu.add_command(label="How to use & Smart Code notes", command=self._help)
        help_menu.add_command(label="Configure Global Hotkeys...", command=self.open_hotkeys_dialog)
        help_menu.add_command(
            label="Check for updates...",
            command=lambda: self.check_updates(silent=False),
        )
        help_menu.add_separator()
        help_menu.add_command(label=f"About {APP_NAME}", command=self._about)
        menu.add_cascade(label="Help", menu=help_menu)
        self.config(menu=menu)

        # Grid wrapper: ONLY row 1 (editor) expands/shrinks on resize so controls never clip
        wrapper = tk.Frame(self, bg=bg, padx=12, pady=8)
        wrapper.pack(fill="both", expand=True)
        wrapper.columnconfigure(0, weight=1)
        wrapper.rowconfigure(1, weight=1)

        # Row 0: Source bar + File buttons
        toolbar = tk.Frame(wrapper, bg=bg)
        toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        tk.Label(
            toolbar,
            text="TEXT BELOW:",
            bg=bg,
            fg="#223246",
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left")

        btn_style = dict(
            bg="#e4eaf3",
            fg="#1b2b3d",
            activebackground="#d3deee",
            relief="flat",
            cursor="hand2",
            font=("Segoe UI", 8, "bold"),
            padx=8,
            pady=2,
        )
        self.open_btn = tk.Button(toolbar, text="Open File", command=self.open_file, **btn_style)
        self.open_btn.pack(side="left", padx=(8, 4))
        self.save_btn = tk.Button(toolbar, text="Save As", command=self.save_file, **btn_style)
        self.save_btn.pack(side="left", padx=4)
        self.clip_btn = tk.Button(
            toolbar, text="Load Clipboard", command=self.load_from_clipboard, **btn_style
        )
        self.clip_btn.pack(side="left", padx=4)
        self.clear_btn = tk.Button(toolbar, text="Clear", command=self.clear_editor, **btn_style)
        self.clear_btn.pack(side="left", padx=4)
        self.hotkeys_btn = tk.Button(
            toolbar, text="Hotkeys", command=self.open_hotkeys_dialog, **btn_style
        )
        self.hotkeys_btn.pack(side="left", padx=4)
        self._lockable_controls.extend(
            [self.open_btn, self.save_btn, self.clip_btn, self.clear_btn, self.hotkeys_btn]
        )

        self.source_label = tk.Label(
            toolbar, text="Unsaved source", bg=bg, fg="#56677d", font=("Segoe UI", 8)
        )
        self.source_label.pack(side="right")

        # Row 1: Compact, scrollable source text editor (height=6 keeps all controls visible)
        editor_frame = tk.Frame(wrapper, bg="#dce3ee", bd=1, relief="solid")
        editor_frame.grid(row=1, column=0, sticky="nsew", pady=(0, 2))
        self.editor = tk.Text(
            editor_frame,
            height=6,
            wrap="none",
            undo=True,
            font=("Consolas", 10),
            bg="white",
            fg="#1c2937",
            insertbackground="#163e73",
            padx=8,
            pady=5,
            relief="flat",
            tabs=("32",),
        )
        sy = ttk.Scrollbar(editor_frame, orient="vertical", command=self.editor.yview)
        sx = ttk.Scrollbar(editor_frame, orient="horizontal", command=self.editor.xview)
        self.editor.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)
        self.editor.grid(row=0, column=0, sticky="nsew")
        sy.grid(row=0, column=1, sticky="ns")
        sx.grid(row=1, column=0, sticky="ew")
        editor_frame.columnconfigure(0, weight=1)
        editor_frame.rowconfigure(0, weight=1)

        for seq, handler in (
            ("<Control-o>", self._on_ctrl_o),
            ("<Control-O>", self._on_ctrl_o),
            ("<Control-s>", self._on_ctrl_s),
            ("<Control-S>", self._on_ctrl_s),
            ("<Control-a>", self._on_ctrl_a),
            ("<Control-A>", self._on_ctrl_a),
        ):
            self.editor.bind(seq, handler)
        self.bind("<Control-o>", self._on_ctrl_o)
        self.bind("<Control-O>", self._on_ctrl_o)
        self.bind("<Control-s>", self._on_ctrl_s)
        self.bind("<Control-S>", self._on_ctrl_s)
        self.editor.bind("<KeyRelease>", lambda _e: self._update_counts())
        self.editor.bind("<<Paste>>", lambda _e: self.after(10, self._update_counts))

        # Row 2: Shortcut & char/line meta strip
        meta_row = tk.Frame(wrapper, bg=bg)
        meta_row.grid(row=2, column=0, sticky="ew", pady=(0, 6))
        tk.Label(
            meta_row,
            textvariable=self.shortcuts_hint_var,
            bg=bg,
            fg="#5e6f84",
            font=("Segoe UI", 8),
        ).pack(side="left")
        tk.Label(
            meta_row,
            textvariable=self.counts_var,
            bg=bg,
            fg="#5e6f84",
            font=("Segoe UI", 8),
        ).pack(side="right")

        # Row 3: Three large primary action buttons right below the editor
        btns = tk.Frame(wrapper, bg=bg)
        btns.grid(row=3, column=0, sticky="ew", pady=(0, 7))
        self.start_button = tk.Button(
            btns,
            text="▶  START",
            font=("Segoe UI", 11, "bold"),
            bg="#1264c8",
            fg="white",
            activebackground="#0e54aa",
            activeforeground="white",
            disabledforeground="#bfd6f6",
            relief="flat",
            cursor="hand2",
            padx=14,
            pady=7,
            command=self.start,
        )
        self.start_button.pack(side="left", fill="x", expand=True, padx=(0, 6))

        self.pause_button = tk.Button(
            btns,
            text="Ⅱ  PAUSE / RESUME (F9)",
            font=("Segoe UI", 10, "bold"),
            bg="#e8a83e",
            fg="#172b42",
            activebackground="#f0bc65",
            disabledforeground="#735b2e",
            relief="flat",
            cursor="hand2",
            padx=12,
            pady=7,
            state="disabled",
            command=self.toggle_pause,
        )
        self.pause_button.pack(side="left", fill="x", expand=True, padx=(0, 6))

        self.stop_button = tk.Button(
            btns,
            text="■  STOP (F8)",
            font=("Segoe UI", 10, "bold"),
            bg="#de4b4b",
            fg="white",
            activebackground="#c53b3b",
            activeforeground="white",
            disabledforeground="#f8d2d2",
            relief="flat",
            cursor="hand2",
            padx=12,
            pady=7,
            state="disabled",
            command=self.stop,
        )
        self.stop_button.pack(side="left", fill="x", expand=True)

        # Row 4: Main Controls Grid (Mode & Options | Laps, Countdown & Typing Speed)
        settings = tk.Frame(wrapper, bg=bg)
        settings.grid(row=4, column=0, sticky="ew", pady=(0, 7))
        settings.columnconfigure(0, weight=1, uniform="cfg")
        settings.columnconfigure(1, weight=1, uniform="cfg")

        # Left Panel: Mode & Options
        mode_box = tk.LabelFrame(
            settings,
            text=" Mode & Options ",
            bg=bg,
            fg="#223246",
            font=("Segoe UI", 9, "bold"),
            padx=8,
            pady=4,
        )
        mode_box.grid(row=0, column=0, sticky="nsew", padx=(0, 6))

        rb_paste = tk.Radiobutton(
            mode_box,
            text="Exact Paste (preserves exact whitespace & line breaks)",
            variable=self.mode,
            value=MODE_EXACT_PASTE,
            bg=bg,
            activebackground=bg,
            font=("Segoe UI", 8),
            command=self._update_mode_controls,
        )
        rb_paste.pack(anchor="w")
        rb_type = tk.Radiobutton(
            mode_box,
            text="Normal Auto-Type (character by character)",
            variable=self.mode,
            value=MODE_NORMAL_TYPE,
            bg=bg,
            activebackground=bg,
            font=("Segoe UI", 8),
            command=self._update_mode_controls,
        )
        rb_type.pack(anchor="w")
        rb_smart = tk.Radiobutton(
            mode_box,
            text="Smart Code Typing (VS Code / auto-indent helper)",
            variable=self.mode,
            value=MODE_SMART_CODE,
            bg=bg,
            activebackground=bg,
            font=("Segoe UI", 8),
            command=self._update_mode_controls,
        )
        rb_smart.pack(anchor="w")
        self._lockable_controls.extend([rb_paste, rb_type, rb_smart])

        paste_row = tk.Frame(mode_box, bg=bg)
        paste_row.pack(fill="x", pady=(2, 1))
        lbl_paste_sc = tk.Label(paste_row, text="Paste key:", bg=bg, font=("Segoe UI", 8))
        lbl_paste_sc.pack(side="left")
        rb_cv = tk.Radiobutton(
            paste_row,
            text="Ctrl+V",
            variable=self.paste_shortcut,
            value="ctrl+v",
            bg=bg,
            activebackground=bg,
            font=("Segoe UI", 8),
        )
        rb_cv.pack(side="left", padx=(4, 2))
        rb_csv = tk.Radiobutton(
            paste_row,
            text="Ctrl+Shift+V",
            variable=self.paste_shortcut,
            value="ctrl+shift+v",
            bg=bg,
            activebackground=bg,
            font=("Segoe UI", 8),
        )
        rb_csv.pack(side="left")
        self._paste_only_controls.extend([lbl_paste_sc, rb_cv, rb_csv])
        self._lockable_controls.extend([rb_cv, rb_csv])

        chk_restore = tk.Checkbutton(
            mode_box,
            text="Restore previous plain-text clipboard",
            variable=self.restore,
            bg=bg,
            activebackground=bg,
            font=("Segoe UI", 8),
        )
        chk_restore.pack(anchor="w")
        self._paste_only_controls.append(chk_restore)
        self._lockable_controls.append(chk_restore)

        chk_smart = tk.Checkbutton(
            mode_box,
            text="Smart indent correction (never deletes existing text)",
            variable=self.smart_indent,
            bg=bg,
            activebackground=bg,
            font=("Segoe UI", 8),
            command=self._update_counts,
        )
        chk_smart.pack(anchor="w")
        self._smart_only_controls.append(chk_smart)
        self._lockable_controls.append(chk_smart)

        chk_nl = tk.Checkbutton(
            mode_box,
            text="Separate repeated laps with a newline",
            variable=self.newline_between_laps,
            bg=bg,
            activebackground=bg,
            font=("Segoe UI", 8),
            command=self._update_counts,
        )
        chk_nl.pack(anchor="w")
        self._lockable_controls.append(chk_nl)

        # Right Panel: Laps, Countdown & Typing Speed (Ultimate Auto Typer style)
        timing_box = tk.LabelFrame(
            settings,
            text=" Timing & Speed Control ",
            bg=bg,
            fg="#223246",
            font=("Segoe UI", 9, "bold"),
            padx=9,
            pady=4,
        )
        timing_box.grid(row=0, column=1, sticky="nsew")

        spin_row = tk.Frame(timing_box, bg=bg)
        spin_row.pack(fill="x", pady=(2, 4))
        tk.Label(spin_row, text="No. of Laps:", bg=bg, font=("Segoe UI", 8, "bold")).pack(
            side="left"
        )
        self.laps_spin = tk.Spinbox(
            spin_row, from_=1, to=100, width=5, textvariable=self.laps, command=self._sync_idle_lap
        )
        self.laps_spin.pack(side="left", padx=(4, 14))
        self.laps_spin.bind("<KeyRelease>", lambda _e: self._sync_idle_lap())
        tk.Label(spin_row, text="Countdown (s):", bg=bg, font=("Segoe UI", 8, "bold")).pack(
            side="left"
        )
        self.delay_spin = tk.Spinbox(spin_row, from_=0, to=60, width=5, textvariable=self.delay)
        self.delay_spin.pack(side="left", padx=4)
        self._lockable_controls.extend([self.delay_spin, self.laps_spin])

        speed_hdr = tk.Frame(timing_box, bg=bg)
        speed_hdr.pack(fill="x", pady=(2, 0))
        tk.Label(
            speed_hdr, text="Adjust typing speed:", bg=bg, font=("Segoe UI", 8, "bold")
        ).pack(side="left")
        self.speed_val_lbl = tk.Label(
            speed_hdr,
            textvariable=self.speed_readout,
            bg=bg,
            fg="#1250a3",
            font=("Segoe UI", 8, "bold"),
        )
        self.speed_val_lbl.pack(side="right")

        slider_row = tk.Frame(timing_box, bg=bg)
        slider_row.pack(fill="x", pady=(2, 2))
        tk.Label(slider_row, text="Slow (1)", bg=bg, fg="#5e6f84", font=("Segoe UI", 8)).pack(
            side="left"
        )
        self.speed_scale = tk.Scale(
            slider_row,
            from_=1,
            to=300,
            orient="horizontal",
            variable=self.speed,
            bg=bg,
            highlightthickness=0,
            showvalue=False,
            command=lambda _v: self._on_speed_changed(),
        )
        self.speed_scale.pack(side="left", fill="x", expand=True, padx=4)
        tk.Label(slider_row, text="Fast (300)", bg=bg, fg="#5e6f84", font=("Segoe UI", 8)).pack(
            side="right"
        )

        live_speed_row = tk.Frame(timing_box, bg=bg)
        live_speed_row.pack(fill="x", pady=(2, 0))
        self.max_speed_chk = tk.Checkbutton(
            live_speed_row,
            text="Maximum speed",
            variable=self.max_speed,
            bg=bg,
            activebackground=bg,
            font=("Segoe UI", 8, "bold"),
            command=self._on_speed_changed,
        )
        self.max_speed_chk.pack(side="left")
        self.actual_speed_lbl = tk.Label(
            live_speed_row,
            textvariable=self.actual_speed_var,
            bg="#e7eef8",
            fg="#12458a",
            font=("Segoe UI", 8, "bold"),
            padx=6,
            pady=1,
        )
        self.actual_speed_lbl.pack(side="right")
        self._type_only_controls.append(self.max_speed_chk)

        tk.Label(
            timing_box,
            text="Speed can be adjusted live while typing.",
            bg=bg,
            fg="#5e6f84",
            font=("Segoe UI", 8),
        ).pack(anchor="w", pady=(2, 0))

        # Row 5: Green Progress Bar + Percent/Char Count + Current Lap
        prog_row = tk.Frame(wrapper, bg=bg)
        prog_row.grid(row=5, column=0, sticky="ew", pady=(0, 4))
        self.progress_bar = GreenProgressBar(prog_row, height=18)
        self.progress_bar.pack(side="left", fill="x", expand=True)
        self.progress_pct_lbl = tk.Label(
            prog_row,
            textvariable=self.progress_pct_var,
            bg=bg,
            fg="#1f354d",
            font=("Segoe UI", 8, "bold"),
            anchor="e",
        )
        self.progress_pct_lbl.pack(side="left", padx=(6, 6))
        self.lap_badge_lbl = tk.Label(
            prog_row,
            textvariable=self.lap_var,
            bg="#e1e8f2",
            fg="#1f354d",
            font=("Segoe UI", 8, "bold"),
            padx=8,
            pady=1,
        )
        self.lap_badge_lbl.pack(side="right")

        # Row 6: Status Badge + Status Message
        status_row = tk.Frame(wrapper, bg=bg)
        status_row.grid(row=6, column=0, sticky="ew")
        self.state_badge_lbl = tk.Label(
            status_row,
            textvariable=self.state_badge_var,
            font=("Segoe UI", 8, "bold"),
            padx=8,
            pady=1,
            width=11,
        )
        self.state_badge_lbl.pack(side="left", padx=(0, 8))
        self.status_label = tk.Label(
            status_row,
            textvariable=self.status,
            bg=bg,
            fg="#1f354d",
            anchor="w",
            font=("Segoe UI", 9),
        )
        self.status_label.pack(side="left", fill="x", expand=True)

    def _set_state_badge(self, state_name: str) -> None:
        self.state_badge_var.set(state_name)
        bg_c, fg_c = self._STATE_COLORS.get(state_name, ("#dce6f2", "#1f354d"))
        self.state_badge_lbl.config(bg=bg_c, fg=fg_c)

    def _sync_idle_lap(self) -> None:
        if self.active:
            return
        try:
            total_laps = max(1, min(100, int(self.laps.get())))
        except (tk.TclError, ValueError):
            total_laps = 1
        self.lap_var.set(f"Lap: 0 / {total_laps}")
        self._update_counts()

    def _on_ctrl_o(self, _event=None) -> str:
        self.open_file()
        return "break"

    def _on_ctrl_s(self, _event=None) -> str:
        self.save_file()
        return "break"

    def _on_ctrl_a(self, _event=None) -> str:
        self.editor.tag_add("sel", "1.0", "end-1c")
        self.editor.mark_set("insert", "end-1c")
        self.editor.see("insert")
        return "break"

    def _update_counts(self, reset_progress: bool = True) -> None:
        text = self._source()
        chars = len(text)
        lines = text.count("\n") + 1 if text else 0
        self.counts_var.set(f"{chars} chars | {lines} lines")
        if not self.active and reset_progress:
            try:
                total_laps = max(1, min(100, int(self.laps.get())))
            except (tk.TclError, ValueError):
                total_laps = 1
            total_target = calculate_total_chars(
                text,
                self.mode.get(),
                total_laps,
                self.newline_between_laps.get(),
                self.smart_indent.get(),
            )
            self.progress.set(0.0)
            self.progress_bar.set(0.0)
            self.progress_pct_var.set(f"0% (0/{total_target} chars)")

    def _on_speed_changed(self) -> None:
        cps = int(self.speed.get())
        is_max = bool(self.max_speed.get())
        self.live_speed.set(cps, is_max)

        if is_max:
            self.speed_readout.set("MAX (unthrottled)")
        else:
            cpm = cps * 60
            wpm = cps * 12
            self.speed_readout.set(f"{cps} chars/s | {wpm} wpm / {cpm} cpm")

        is_type_mode = self.mode.get() in (MODE_NORMAL_TYPE, MODE_SMART_CODE)
        if not is_type_mode and self.active:
            self.speed_scale.config(state="disabled")
        else:
            self.speed_scale.config(state="disabled" if is_max else "normal")

    def _update_mode_controls(self, reset_progress: bool = True) -> None:
        self._on_speed_changed()
        if self.active:
            return
        mode = self.mode.get()
        is_paste = mode == MODE_EXACT_PASTE
        is_smart = mode == MODE_SMART_CODE
        is_type = mode in (MODE_NORMAL_TYPE, MODE_SMART_CODE)

        for w in self._paste_only_controls:
            w.config(state="normal" if is_paste else "disabled")
        for w in self._smart_only_controls:
            w.config(state="normal" if is_smart else "disabled")
        for w in self._type_only_controls:
            w.config(state="normal" if is_type else "disabled")
        self._update_counts(reset_progress=reset_progress)

    def _format_hotkey_summary(self, reg: HotkeyRegistrationResult) -> str:
        parts: list[str] = []
        if reg.stop_registered:
            if reg.stop_is_fallback:
                parts.append(f"{reg.stop_registered} Stop ({reg.stop_requested} busy)")
            else:
                parts.append(f"{reg.stop_registered} Stop")
        else:
            parts.append(f"Stop unavailable ({reg.stop_requested} busy)")

        if reg.pause_registered:
            if reg.pause_is_fallback:
                parts.append(f"{reg.pause_registered} Pause ({reg.pause_requested} busy)")
            else:
                parts.append(f"{reg.pause_registered} Pause")
        else:
            parts.append(f"Pause unavailable ({reg.pause_requested} busy)")
        return ", ".join(parts)

    def _apply_hotkey_status(
        self,
        reg: HotkeyRegistrationResult,
        update_status_bar: bool = True,
    ) -> None:
        self._active_stop_label = reg.stop_registered or reg.stop_requested
        self._active_pause_label = reg.pause_registered or reg.pause_requested
        self.shortcuts_hint_var.set(
            f"Shortcuts: Ctrl+O Open | Ctrl+S Save As | Ctrl+A Select All | "
            f"{self._active_stop_label} Stop | {self._active_pause_label} Pause/Resume"
        )
        if not self.active:
            self.pause_button.config(text=f"Ⅱ  PAUSE / RESUME ({self._active_pause_label})")
            self.stop_button.config(text=f"■  STOP ({self._active_stop_label})")

        if update_status_bar:
            summary = self._format_hotkey_summary(reg)
            if reg.stop_registered and reg.pause_registered:
                if reg.stop_is_fallback or reg.pause_is_fallback:
                    self.status.set(f"Ready. Fallback hotkeys: {summary}.")
                else:
                    self.status.set(f"Ready. Hotkeys active: {summary}.")
            else:
                self.status.set(f"Ready. {summary}. Click 'Hotkeys' to change.")

    def open_hotkeys_dialog(self) -> Optional[HotkeysDialog]:
        if self.active:
            return None
        if self._hotkeys_dialog is not None and self._hotkeys_dialog.winfo_exists():
            self._hotkeys_dialog.lift()
            return self._hotkeys_dialog
        self._hotkeys_dialog = HotkeysDialog(self)
        return self._hotkeys_dialog

    def reconfigure_hotkeys(
        self,
        stop_label: str,
        pause_label: str,
        auto_fallback: bool = True,
    ) -> HotkeyRegistrationResult:
        reg = self.hotkeys.reconfigure(stop_label, pause_label, auto_fallback)
        save_user_settings(
            {
                "stop_hotkey": stop_label,
                "pause_hotkey": pause_label,
                "hotkey_auto_fallback": auto_fallback,
            },
            self._settings_path,
        )
        self._apply_hotkey_status(reg, update_status_bar=True)
        return reg

    def _set_controls_active(self, running: bool) -> None:
        state = "disabled" if running else "normal"
        self.editor.config(state=state)
        for w in self._lockable_controls:
            w.config(state=state)
        self.start_button.config(
            state="disabled" if running else "normal",
            text="▶  RUNNING..." if running else "▶  START",
        )
        self.stop_button.config(
            state="normal" if running else "disabled",
            text=f"■  STOP ({self._active_stop_label})",
        )
        self.pause_button.config(
            state="normal" if running else "disabled",
            text=(
                f"Ⅱ  PAUSE ({self._active_pause_label})"
                if running
                else f"Ⅱ  PAUSE / RESUME ({self._active_pause_label})"
            ),
            bg="#e8a83e",
            fg="#172b42",
            activebackground="#f0bc65",
        )
        if running:
            # Allow live speed changes during active typing modes
            is_type = self.mode.get() in (MODE_NORMAL_TYPE, MODE_SMART_CODE)
            self.max_speed_chk.config(state="normal" if is_type else "disabled")
            self.speed_scale.config(
                state="normal" if (is_type and not self.max_speed.get()) else "disabled"
            )
        else:
            self._update_mode_controls(reset_progress=False)

    def _on_global_stop_hotkey(self) -> None:
        self.stop_event.set()
        self.pause_event.clear()
        self.messages.put((self.session, "hotkey_stop", None))

    def _on_global_pause_hotkey(self) -> None:
        self.messages.put((self.session, "hotkey_pause", None))

    def _poll(self) -> None:
        try:
            while True:
                sid, kind, value = self.messages.get_nowait()
                if kind == "hotkey_stop":
                    self.stop()
                    continue
                if kind == "hotkey_pause":
                    self.toggle_pause()
                    continue
                if kind == "update_result":
                    info, silent, err = value
                    self._handle_update_check_result(info, silent, err)
                    continue
                if sid != self.session:
                    continue
                if kind == "counts":
                    done, total_chars = value
                    pct = (done / total_chars * 100.0) if total_chars > 0 else 100.0
                    self.progress.set(pct)
                    self.progress_bar.set(pct)
                    self.progress_pct_var.set(f"{int(round(pct))}% ({done}/{total_chars} chars)")
                elif kind == "progress":
                    pct = float(value)
                    self.progress.set(pct)
                    self.progress_bar.set(pct)
                elif kind == "speed":
                    cps = float(value)
                    self.actual_speed_var.set(f"Actual: {cps:.0f} c/s ({cps * 12:.0f} wpm)")
                elif kind == "lap":
                    cur_lap, total_laps = value
                    self.lap_var.set(f"Lap: {cur_lap} / {total_laps}")
                elif kind == "status":
                    if not self.pause_event.is_set() and not self.stop_event.is_set():
                        self._set_state_badge("TYPING")
                    self.status.set(str(value))
                elif kind == "finished":
                    self._finish(str(value))
        except queue.Empty:
            pass
        if not self.stop_event.is_set() or self.active or self.winfo_exists():
            try:
                self._poll_id = self.after(40, self._poll)
            except tk.TclError:
                self._poll_id = None

    def _source(self) -> str:
        if self.original_file_text is not None and not self.editor.edit_modified():
            return self.original_file_text
        return self.editor.get("1.0", "end-1c")

    def open_file(self) -> None:
        if self.active:
            return
        path = filedialog.askopenfilename(
            title="Open original source",
            filetypes=[
                (
                    "Code and text",
                    "*.py *.js *.ts *.tsx *.jsx *.java *.c *.cpp *.h *.cs *.html *.css "
                    "*.json *.xml *.sql *.sh *.bat *.ps1 *.txt *.md *.yaml *.yml",
                ),
                ("All files", "*.*"),
            ],
        )
        if not path:
            return
        try:
            raw = Path(path).read_bytes()
            text, encoding = decode_source_bytes(raw)
            self.editor.delete("1.0", "end")
            self.editor.insert("1.0", text)
            self.editor.edit_modified(False)
            self.original_file_text = text
            self.original_file_bytes = raw
            self.filename = path
            self.source_label.config(text=f"{Path(path).name} ({encoding})")
            self._update_counts()
            self._set_state_badge("READY")
            self.status.set("Loaded source; original file is never modified automatically.")
        except Exception as exc:
            messagebox.showerror("Unable to open", str(exc))

    def load_from_clipboard(self) -> None:
        if self.active:
            return
        try:
            content = get_clipboard_text()
            if content is None:
                messagebox.showinfo("Clipboard", "No plain text is available in the clipboard.")
                return
            self.editor.delete("1.0", "end")
            self.editor.insert("1.0", content)
            self.editor.edit_modified(False)
            self.original_file_text = None
            self.original_file_bytes = None
            self.filename = None
            self.source_label.config(text="Clipboard source")
            self._update_counts()
            self._set_state_badge("READY")
            self.status.set("Loaded clipboard text into editor.")
        except Exception as exc:
            messagebox.showerror("Clipboard", str(exc))

    def clear_editor(self) -> None:
        if self.active:
            return
        self.editor.delete("1.0", "end")
        self.editor.edit_modified(False)
        self.original_file_text = None
        self.original_file_bytes = None
        self.filename = None
        self.source_label.config(text="Unsaved source")
        self._update_counts()
        self._set_state_badge("READY")
        self.status.set("Editor cleared.")

    def save_file(self) -> None:
        if self.active:
            return
        path = filedialog.asksaveasfilename(
            title="Save a copy of the source",
            defaultextension=".txt",
            initialfile=Path(self.filename).name if self.filename else "abedy_source.txt",
        )
        if not path:
            return
        try:
            if self.filename and is_same_path(path, self.filename):
                messagebox.showerror(
                    "Original source protected",
                    "Choose a different file name. The opened original file cannot be overwritten by Save As.",
                )
                return
            Path(path).write_bytes(self._source().encode("utf-8"))
            self.status.set(f"Saved a UTF-8 copy to {path}")
        except Exception as exc:
            messagebox.showerror("Unable to save", str(exc))

    def start(self) -> None:
        if self.active:
            return
        data = self._source()
        if not data:
            messagebox.showinfo("No text", "Paste text or code in the editor, or open a file first.")
            return
        try:
            delay = int(self.delay.get())
            laps = int(self.laps.get())
            speed = int(self.speed.get())
            if not 0 <= delay <= 60 or not 1 <= laps <= 100 or not 1 <= speed <= 300:
                raise ValueError
        except (tk.TclError, ValueError):
            messagebox.showerror(
                "Invalid setting", "Countdown: 0-60s, Laps: 1-100, Speed: 1-300 chars/s."
            )
            return
        if "\x00" in data:
            messagebox.showerror(
                "Invalid source",
                "The source contains NUL characters and cannot be safely pasted or typed.",
            )
            return

        backup_dir = save_backup_snapshot(
            source_text=data,
            original_bytes=self.original_file_bytes,
            is_modified=bool(self.editor.edit_modified()),
        )
        if backup_dir is None:
            if not messagebox.askyesno(
                "Backup unavailable",
                "Could not write a backup snapshot. Your original file will still stay untouched. Continue?",
            ):
                return

        self.live_speed.set(speed, self.max_speed.get())
        config = JobConfig(
            text=data,
            mode=self.mode.get(),
            laps=laps,
            speed=speed,
            max_speed=self.max_speed.get(),
            paste_shortcut=self.paste_shortcut.get(),
            restore_clipboard=self.restore.get(),
            newline_between_laps=self.newline_between_laps.get(),
            smart_indent=self.smart_indent.get(),
        )

        expected_total = calculate_total_chars(
            config.text,
            config.mode,
            config.laps,
            config.newline_between_laps,
            config.smart_indent,
        )
        self.session += 1
        sid = self.session
        self.active = True
        self.stop_event.clear()
        self.pause_event.clear()
        self.progress.set(0.0)
        self.progress_bar.set(0.0)
        self.progress_pct_var.set(f"0% (0/{expected_total} chars)")
        self.lap_var.set(f"Lap: 0 / {laps}")
        self.actual_speed_var.set("Actual: --")
        self._set_controls_active(True)
        self._countdown(sid, delay, config)

    def _countdown(self, sid: int, remaining: int, config: JobConfig) -> None:
        if sid != self.session or self.stop_event.is_set():
            return
        self.countdown_remaining = remaining
        if self.pause_event.is_set():
            self._set_state_badge("PAUSED")
            self.start_button.config(text="▶  PAUSED")
            self.status.set(
                f"Countdown paused at {remaining}s. {self._active_pause_label} resumes; "
                f"{self._active_stop_label} stops."
            )
            self.countdown_id = self.after(250, self._countdown, sid, remaining, config)
        elif remaining > 0:
            self._set_state_badge("COUNTDOWN")
            self.start_button.config(text=f"⏳  STARTING ({remaining}s)")
            self.status.set(
                f"Starts in {remaining}s — click your target editor now. "
                f"({self._active_pause_label} Pause / {self._active_stop_label} Stop)"
            )
            self.countdown_id = self.after(1000, self._countdown, sid, remaining - 1, config)
        else:
            self.countdown_id = None
            self._set_state_badge("TYPING")
            self.start_button.config(
                text="▶  PASTING..." if config.mode == MODE_EXACT_PASTE else "▶  TYPING..."
            )
            self.worker = threading.Thread(
                target=self._run_worker,
                args=(sid, config),
                daemon=True,
            )
            self.worker.start()

    def _run_worker(self, sid: int, config: JobConfig) -> None:
        result = self.engine.run(
            config=config,
            stop_event=self.stop_event,
            pause_event=self.pause_event,
            on_status=lambda msg: self.messages.put((sid, "status", msg)),
            on_counts=lambda done, tot: self.messages.put((sid, "counts", (done, tot))),
            on_speed=lambda cps: self.messages.put((sid, "speed", cps)),
            on_lap=lambda cur, tot: self.messages.put((sid, "lap", (cur, tot))),
            speed_control=self.live_speed,
        )
        self.messages.put((sid, "finished", result))

    def toggle_pause(self) -> None:
        if not self.active:
            return
        if self.pause_event.is_set():
            self.pause_event.clear()
            self.pause_button.config(
                text=f"Ⅱ  PAUSE ({self._active_pause_label})",
                bg="#e8a83e",
                fg="#172b42",
                activebackground="#f0bc65",
            )
            if self.countdown_id is not None:
                self._set_state_badge("COUNTDOWN")
                self.start_button.config(text=f"⏳  STARTING ({self.countdown_remaining}s)")
                self.status.set("Resuming countdown...")
            else:
                self._set_state_badge("TYPING")
                self.start_button.config(
                    text="▶  PASTING..." if self.mode.get() == MODE_EXACT_PASTE else "▶  TYPING..."
                )
                self.status.set("Resuming typing...")
        else:
            self.pause_event.set()
            self.pause_button.config(
                text=f"▶  RESUME ({self._active_pause_label})",
                bg="#1e8e5a",
                fg="white",
                activebackground="#177349",
            )
            self._set_state_badge("PAUSED")
            self.start_button.config(text="▶  PAUSED")
            self.status.set(
                f"Paused. Press {self._active_pause_label} or RESUME to continue, "
                f"or {self._active_stop_label} to stop."
            )

    def stop(self) -> None:
        if not self.active:
            return
        self.stop_event.set()
        self.pause_event.clear()
        release_modifiers(force_common=True)
        if self.countdown_id is not None:
            self.after_cancel(self.countdown_id)
            self.countdown_id = None
            self._finish("Stopped before typing started.")
        else:
            self._set_state_badge("STOPPED")
            self.start_button.config(text="▶  STOPPING...")
            self.pause_button.config(state="disabled")
            self.stop_button.config(state="disabled")
            self.status.set("Stopping safely...")

    def _finish(self, status: str) -> None:
        self.active = False
        self.worker = None
        release_modifiers(force_common=False)
        self._set_controls_active(False)
        if status.startswith("Stopped") or self.stop_event.is_set():
            self._set_state_badge("STOPPED")
        elif status.startswith("Error"):
            self._set_state_badge("STOPPED")
        else:
            self._set_state_badge("COMPLETED")
            if self.mode.get() == MODE_EXACT_PASTE:
                self.actual_speed_var.set("Actual: Paste (instant)")
        self.status.set(status)
        if self._pending_update_prompt and self.available_release is not None:
            self._pending_update_prompt = False
            self.after(150, self._show_available_update_dialog)

    def check_updates(self, silent: bool = False) -> None:
        if not silent:
            self.status.set("Checking GitHub for updates...")

        def worker() -> None:
            try:
                info = check_for_update(APP_VERSION)
                self.messages.put((self.session, "update_result", (info, silent, None)))
            except Exception as exc:
                self.messages.put((self.session, "update_result", (None, silent, str(exc))))

        threading.Thread(target=worker, daemon=True).start()

    def _handle_update_check_result(
        self,
        info: Optional[ReleaseInfo],
        silent: bool,
        error: Optional[str],
    ) -> None:
        if error:
            if not silent:
                messagebox.showerror("Update Check Failed", f"Could not check for updates:\n{error}")
                self.status.set("Update check failed.")
            return
        if info is None:
            if not silent:
                messagebox.showinfo(
                    "Up to Date",
                    f"You are running the latest version of {APP_NAME} (v{APP_VERSION}).",
                )
                self.status.set(f"{APP_TITLE} is up to date.")
            return

        self.available_release = info
        self.update_pill.config(text=f"⬆ Update v{info.version}")
        if not self.update_pill.winfo_ismapped():
            self.update_pill.pack(side="right", padx=(0, 6))

        if self.active:
            self._pending_update_prompt = True
        else:
            self._show_available_update_dialog()

    def _show_available_update_dialog(self) -> Optional[UpdateDialog]:
        if self.available_release is None:
            return None
        if self._update_dialog is not None and self._update_dialog.winfo_exists():
            self._update_dialog.lift()
            return self._update_dialog
        self._update_dialog = UpdateDialog(self, self.available_release)
        return self._update_dialog

    def _help(self) -> None:
        messagebox.showinfo(
            "How to use Abedy AutoTyper",
            "1. Paste text/code, click Open File (Ctrl+O), or Load Clipboard.\n"
            "2. Choose a mode:\n"
            "   - Exact Paste: Fastest and 100% verbatim whitespace/line endings via clipboard "
            "(supports Ctrl+V or Ctrl+Shift+V for terminals).\n"
            "   - Normal Auto-Type: Sends keystrokes character-by-character.\n"
            "   - Smart Code Typing: Character-by-character typing with optional auto-indent "
            "compensation for editors like VS Code.\n"
            "3. Set Laps, Countdown, and Speed (1-300 chars/s) or Maximum speed.\n"
            "   You can also adjust typing speed live while typing is running.\n"
            "4. Click START and focus your target editor before the countdown ends.\n"
            "5. Press F9 anytime to Pause/Resume, or F8 to Stop safely.\n\n"
            "Smart Code Typing Limitations:\n"
            "- Smart indent correction never sends Backspace or Delete, so existing code is never deleted.\n"
            "- It skips repeated leading indentation copied by auto-indenting editors, but dedent lines "
            "and language-specific auto-indent (e.g., after ':' or '{') or auto-closing brackets may "
            "still need Exact Paste for 100% verbatim output.\n\n"
            "Safety:\n"
            "- Opened files are never overwritten by Save As.\n"
            "- A backup snapshot is saved on each START in Documents\\AbedyAutoTyper\\backups.",
        )

    def _about(self) -> None:
        messagebox.showinfo(
            f"About {APP_NAME}",
            f"{APP_TITLE}\n\n"
            "Reliable Windows auto-typer and exact-paste tool for programming code, "
            "chats, documents, and essays.\n\n"
            "Standard Python library only (zero external runtime dependencies).",
        )

    def _close(self) -> None:
        for timer_attr in ("_poll_id", "_update_timer_id", "countdown_id"):
            timer_id = getattr(self, timer_attr, None)
            if timer_id is not None:
                try:
                    self.after_cancel(timer_id)
                except Exception:
                    pass
                setattr(self, timer_attr, None)
        self.stop_event.set()
        self.pause_event.clear()
        release_modifiers(force_common=True)
        self.hotkeys.stop()
        self.destroy()


def main() -> None:
    if os.name != "nt":
        raise SystemExit(f"{APP_NAME} runs on Windows only.")
    enable_dpi_awareness()
    verify_input_struct_size()
    app = AbedyAutoTyperApp()
    app.mainloop()
