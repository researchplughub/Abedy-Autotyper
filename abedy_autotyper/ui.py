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

from .engine import (
    MODE_EXACT_PASTE,
    MODE_NORMAL_TYPE,
    MODE_SMART_CODE,
    AutoTyperEngine,
    JobConfig,
)
from .hotkeys import HotkeyManager
from .storage import decode_source_bytes, is_same_path, save_backup_snapshot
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


class AbedyAutoTyperApp(tk.Tk):
    """Main Tkinter window for Abedy AutoTyper."""

    def __init__(self) -> None:
        super().__init__()
        self.title(APP_TITLE)
        self.configure(bg="#f3f5f9")
        self._apply_icon()
        self._configure_ttk_theme()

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

        self.mode = tk.StringVar(value=MODE_EXACT_PASTE)
        self.paste_shortcut = tk.StringVar(value="ctrl+v")
        self.speed = tk.IntVar(value=80)
        self.max_speed = tk.BooleanVar(value=False)
        self.delay = tk.IntVar(value=3)
        self.laps = tk.IntVar(value=1)
        self.restore = tk.BooleanVar(value=False)
        self.newline_between_laps = tk.BooleanVar(value=True)
        self.smart_indent = tk.BooleanVar(value=True)
        self.speed_readout = tk.StringVar(value="80 chars/s (960 wpm / 4800 cpm)")
        self.counts_var = tk.StringVar(value="0 chars | 1 line")
        self.status = tk.StringVar(
            value="Ready. Paste code or text, open a file, or load from clipboard."
        )
        self.progress = tk.DoubleVar(value=0.0)

        self._lockable_controls: list[tk.Widget] = []
        self._paste_only_controls: list[tk.Widget] = []
        self._type_only_controls: list[tk.Widget] = []
        self._smart_only_controls: list[tk.Widget] = []

        self._make_ui()
        self._fit_window_to_screen()
        self._update_mode_controls()
        self._update_speed_readout()

        self.hotkeys = HotkeyManager(
            on_stop=self._on_global_stop_hotkey,
            on_pause=self._on_global_pause_hotkey,
        )
        _, failed_hotkeys = self.hotkeys.start()
        if failed_hotkeys:
            self.status.set(
                f"Global hotkey(s) {', '.join(failed_hotkeys)} already in use by another app; GUI buttons still work."
            )

        self.after(40, self._poll)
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
        """Size window to show all controls cleanly regardless of Windows DPI scaling."""
        self.update_idletasks()
        req_w = self.winfo_reqwidth()
        req_h = self.winfo_reqheight()
        scr_w = self.winfo_screenwidth()
        scr_h = self.winfo_screenheight()

        min_w = min(max(680, req_w), max(480, scr_w - 40))
        min_h = min(max(500, req_h), max(400, scr_h - 60))
        target_w = min(max(min_w, 860), max(min_w, scr_w - 60))
        target_h = min(max(min_h, 640), max(min_h, scr_h - 80))

        self.minsize(min_w, min_h)
        pos_x = max(0, (scr_w - target_w) // 2)
        pos_y = max(0, (scr_h - target_h) // 2)
        self.geometry(f"{target_w}x{target_h}+{pos_x}+{pos_y}")

    def _make_ui(self) -> None:
        bg = "#f3f5f9"

        # Compact Header
        header = tk.Frame(self, bg="#14253d", padx=14, pady=8)
        header.pack(fill="x")
        tk.Label(
            header,
            text="ABEDY AUTOTYPER",
            bg="#14253d",
            fg="white",
            font=("Segoe UI", 14, "bold"),
        ).pack(side="left")
        tk.Label(
            header,
            text="  Exact Paste  |  Normal Auto-Type  |  Smart Code Typing",
            bg="#14253d",
            fg="#b9cce2",
            font=("Segoe UI", 9),
        ).pack(side="left", padx=(8, 0))
        tk.Label(
            header,
            text=f"v{APP_VERSION}",
            bg="#1e3a5f",
            fg="#d8e7fa",
            font=("Segoe UI", 8, "bold"),
            padx=7,
            pady=2,
        ).pack(side="right")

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
        help_menu.add_command(label=f"About {APP_NAME}", command=self._about)
        menu.add_cascade(label="Help", menu=help_menu)
        self.config(menu=menu)

        # Grid-managed wrapper: row 1 (editor) expands/shrinks so controls NEVER clip!
        wrapper = tk.Frame(self, bg=bg, padx=14, pady=8)
        wrapper.pack(fill="both", expand=True)
        wrapper.columnconfigure(0, weight=1)
        wrapper.rowconfigure(1, weight=1)

        # Row 0: Toolbar + Source metadata
        toolbar = tk.Frame(wrapper, bg=bg)
        toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        tk.Label(
            toolbar,
            text="SOURCE TEXT / CODE",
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
        self.open_btn.pack(side="left", padx=(10, 4))
        self.save_btn = tk.Button(toolbar, text="Save As", command=self.save_file, **btn_style)
        self.save_btn.pack(side="left", padx=4)
        self.clip_btn = tk.Button(
            toolbar, text="Load Clipboard", command=self.load_from_clipboard, **btn_style
        )
        self.clip_btn.pack(side="left", padx=4)
        self.clear_btn = tk.Button(toolbar, text="Clear", command=self.clear_editor, **btn_style)
        self.clear_btn.pack(side="left", padx=4)
        self._lockable_controls.extend([self.open_btn, self.save_btn, self.clip_btn, self.clear_btn])

        self.source_label = tk.Label(
            toolbar, text="Unsaved source", bg=bg, fg="#56677d", font=("Segoe UI", 8)
        )
        self.source_label.pack(side="right")

        # Row 1: Resizable Text Editor (height=7 prevents pushing bottom controls off-screen)
        editor_frame = tk.Frame(wrapper, bg="#dce3ee", bd=1, relief="solid")
        editor_frame.grid(row=1, column=0, sticky="nsew", pady=(0, 3))
        self.editor = tk.Text(
            editor_frame,
            height=7,
            wrap="none",
            undo=True,
            font=("Consolas", 10),
            bg="white",
            fg="#1c2937",
            insertbackground="#163e73",
            padx=8,
            pady=6,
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

        # Reliable editor keyboard shortcuts (return "break" suppresses Text defaults)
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

        # Row 2: Shortcuts & character/line counts
        meta_row = tk.Frame(wrapper, bg=bg)
        meta_row.grid(row=2, column=0, sticky="ew", pady=(0, 6))
        tk.Label(
            meta_row,
            textvariable=self.counts_var,
            bg=bg,
            fg="#5e6f84",
            font=("Segoe UI", 8),
        ).pack(side="right")
        tk.Label(
            meta_row,
            text="Shortcuts: Ctrl+O Open | Ctrl+S Save As | Ctrl+A Select All",
            bg=bg,
            fg="#5e6f84",
            font=("Segoe UI", 8),
        ).pack(side="left")

        # Row 3: Primary Action Buttons right below editor (START / PAUSE-RESUME / STOP)
        btns = tk.Frame(wrapper, bg=bg)
        btns.grid(row=3, column=0, sticky="ew", pady=(0, 6))
        self.start_button = tk.Button(
            btns,
            text="▶  START",
            font=("Segoe UI", 10, "bold"),
            bg="#1264c8",
            fg="white",
            activebackground="#0e54aa",
            activeforeground="white",
            relief="flat",
            cursor="hand2",
            padx=14,
            pady=6,
            command=self.start,
        )
        self.start_button.pack(side="left", fill="x", expand=True, padx=(0, 6))

        self.pause_button = tk.Button(
            btns,
            text="Ⅱ  PAUSE (F9)",
            font=("Segoe UI", 10, "bold"),
            bg="#e8a83e",
            fg="#172b42",
            activebackground="#f0bc65",
            relief="flat",
            cursor="hand2",
            padx=12,
            pady=6,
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
            relief="flat",
            cursor="hand2",
            padx=12,
            pady=6,
            state="disabled",
            command=self.stop,
        )
        self.stop_button.pack(side="left", fill="x", expand=True)

        # Row 4: Settings grid (2 balanced columns)
        settings = tk.Frame(wrapper, bg=bg)
        settings.grid(row=4, column=0, sticky="ew", pady=(0, 6))
        settings.columnconfigure(0, weight=1, uniform="cfg")
        settings.columnconfigure(1, weight=1, uniform="cfg")

        mode_box = tk.LabelFrame(
            settings,
            text=" Typing Mode & Options ",
            bg=bg,
            fg="#223246",
            font=("Segoe UI", 9, "bold"),
            padx=9,
            pady=4,
        )
        mode_box.grid(row=0, column=0, sticky="nsew", padx=(0, 6))

        rb_paste = tk.Radiobutton(
            mode_box,
            text="Exact Paste (preserves whitespace & line endings)",
            variable=self.mode,
            value=MODE_EXACT_PASTE,
            bg=bg,
            activebackground=bg,
            font=("Segoe UI", 9),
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
            font=("Segoe UI", 9),
            command=self._update_mode_controls,
        )
        rb_type.pack(anchor="w")
        rb_smart = tk.Radiobutton(
            mode_box,
            text="Smart Code Typing (code + optional indent helper)",
            variable=self.mode,
            value=MODE_SMART_CODE,
            bg=bg,
            activebackground=bg,
            font=("Segoe UI", 9),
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
        )
        chk_nl.pack(anchor="w")
        self._lockable_controls.append(chk_nl)

        # Right panel: Timing & Speed
        timing_box = tk.LabelFrame(
            settings,
            text=" Speed & Timing ",
            bg=bg,
            fg="#223246",
            font=("Segoe UI", 9, "bold"),
            padx=9,
            pady=4,
        )
        timing_box.grid(row=0, column=1, sticky="nsew")

        spin_row = tk.Frame(timing_box, bg=bg)
        spin_row.pack(fill="x", pady=(2, 4))
        tk.Label(spin_row, text="Countdown (s):", bg=bg, font=("Segoe UI", 9)).pack(side="left")
        self.delay_spin = tk.Spinbox(spin_row, from_=0, to=60, width=5, textvariable=self.delay)
        self.delay_spin.pack(side="left", padx=(4, 12))
        tk.Label(spin_row, text="Laps:", bg=bg, font=("Segoe UI", 9)).pack(side="left")
        self.laps_spin = tk.Spinbox(spin_row, from_=1, to=100, width=5, textvariable=self.laps)
        self.laps_spin.pack(side="left", padx=4)
        self._lockable_controls.extend([self.delay_spin, self.laps_spin])

        speed_hdr = tk.Frame(timing_box, bg=bg)
        speed_hdr.pack(fill="x")
        self.speed_title_lbl = tk.Label(
            speed_hdr, text="Typing speed:", bg=bg, font=("Segoe UI", 9)
        )
        self.speed_title_lbl.pack(side="left")
        self.speed_val_lbl = tk.Label(
            speed_hdr,
            textvariable=self.speed_readout,
            bg=bg,
            fg="#1250a3",
            font=("Segoe UI", 9, "bold"),
        )
        self.speed_val_lbl.pack(side="right")

        self.speed_scale = tk.Scale(
            timing_box,
            from_=1,
            to=300,
            orient="horizontal",
            variable=self.speed,
            bg=bg,
            highlightthickness=0,
            showvalue=False,
            command=lambda _v: self._update_speed_readout(),
        )
        self.speed_scale.pack(fill="x", pady=(1, 1))

        self.max_speed_chk = tk.Checkbutton(
            timing_box,
            text="Maximum speed (send as fast as target app accepts)",
            variable=self.max_speed,
            bg=bg,
            activebackground=bg,
            font=("Segoe UI", 8),
            command=self._update_mode_controls,
        )
        self.max_speed_chk.pack(anchor="w")

        self.speed_note_lbl = tk.Label(
            timing_box,
            text="Speed applies to Normal Auto-Type & Smart Code (Exact Paste is instant).",
            bg=bg,
            fg="#5e6f84",
            font=("Segoe UI", 8),
        )
        self.speed_note_lbl.pack(anchor="w", pady=(1, 0))
        self._type_only_controls.extend(
            [self.max_speed_chk, self.speed_note_lbl]
        )
        self._lockable_controls.extend([self.speed_scale, self.max_speed_chk])

        # Row 5-7: Progress, Status, and Tip
        self.progress_bar = ttk.Progressbar(wrapper, maximum=100, variable=self.progress)
        self.progress_bar.grid(row=5, column=0, sticky="ew", pady=(0, 4))

        self.status_label = tk.Label(
            wrapper,
            textvariable=self.status,
            bg=bg,
            fg="#1f354d",
            anchor="w",
            font=("Segoe UI", 9, "bold"),
        )
        self.status_label.grid(row=6, column=0, sticky="ew")

        self.tip_label = tk.Label(
            wrapper,
            text=(
                "Tip: Click your target editor before countdown ends. "
                "F8 = Stop | F9 = Pause/Resume. "
                "Backups saved in Documents\\AbedyAutoTyper\\backups."
            ),
            bg=bg,
            fg="#627286",
            anchor="w",
            justify="left",
            wraplength=820,
            font=("Segoe UI", 8),
        )
        self.tip_label.grid(row=7, column=0, sticky="ew", pady=(2, 0))
        wrapper.bind(
            "<Configure>",
            lambda e: self.tip_label.configure(wraplength=max(320, e.width - 32)),
        )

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

    def _update_counts(self) -> None:
        text = self._source()
        chars = len(text)
        lines = text.count("\n") + 1 if text else 0
        self.counts_var.set(f"{chars} chars | {lines} lines")

    def _update_speed_readout(self) -> None:
        if self.max_speed.get():
            self.speed_readout.set("MAX (unthrottled)")
        else:
            cps = int(self.speed.get())
            cpm = cps * 60
            wpm = cps * 12
            self.speed_readout.set(f"{cps} chars/s ({wpm} wpm / {cpm} cpm)")

    def _update_mode_controls(self) -> None:
        self._update_speed_readout()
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
        self.speed_scale.config(state="disabled" if self.max_speed.get() else "normal")

    def _set_controls_active(self, running: bool) -> None:
        state = "disabled" if running else "normal"
        self.editor.config(state=state)
        for w in self._lockable_controls:
            w.config(state=state)
        self.start_button.config(state="disabled" if running else "normal")
        self.stop_button.config(state="normal" if running else "disabled")
        self.pause_button.config(state="normal" if running else "disabled", text="Ⅱ  PAUSE (F9)")
        if not running:
            self._update_mode_controls()

    def _on_global_stop_hotkey(self) -> None:
        # Immediately signal stop_event so worker stops without waiting for UI poll.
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
                if sid != self.session:
                    continue
                if kind == "progress":
                    self.progress.set(float(value))
                elif kind == "status":
                    self.status.set(str(value))
                elif kind == "finished":
                    self._finish(str(value))
        except queue.Empty:
            pass
        self.after(40, self._poll)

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
            messagebox.showerror("Invalid setting", "Countdown: 0-60s, Laps: 1-100, Speed: 1-300 chars/s.")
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

        self.session += 1
        sid = self.session
        self.active = True
        self.stop_event.clear()
        self.pause_event.clear()
        self.progress.set(0.0)
        self._set_controls_active(True)
        self._countdown(sid, delay, config)

    def _countdown(self, sid: int, remaining: int, config: JobConfig) -> None:
        if sid != self.session or self.stop_event.is_set():
            return
        self.countdown_remaining = remaining
        if self.pause_event.is_set():
            self.status.set(f"Countdown paused at {remaining}s. F9 resumes; F8 cancels.")
            self.countdown_id = self.after(250, self._countdown, sid, remaining, config)
        elif remaining > 0:
            self.status.set(
                f"Starts in {remaining}s. Focus your target editor now. (F9 Pause / F8 Stop)"
            )
            self.countdown_id = self.after(1000, self._countdown, sid, remaining - 1, config)
        else:
            self.countdown_id = None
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
            on_progress=lambda pct: self.messages.put((sid, "progress", pct)),
        )
        self.messages.put((sid, "finished", result))

    def toggle_pause(self) -> None:
        if not self.active:
            return
        if self.pause_event.is_set():
            self.pause_event.clear()
            self.pause_button.config(text="Ⅱ  PAUSE (F9)")
            self.status.set("Resuming countdown..." if self.countdown_id is not None else "Resuming...")
        else:
            self.pause_event.set()
            self.pause_button.config(text="▶  RESUME (F9)")
            self.status.set("Paused. Press F9 to resume or F8 to stop.")

    def stop(self) -> None:
        if not self.active:
            return
        self.stop_event.set()
        self.pause_event.clear()
        release_modifiers(force_common=True)
        if self.countdown_id is not None:
            self.after_cancel(self.countdown_id)
            self.countdown_id = None
            self._finish("Cancelled before starting.")
        else:
            self.status.set("Stopping safely...")

    def _finish(self, status: str) -> None:
        self.active = False
        self.worker = None
        release_modifiers(force_common=False)
        self._set_controls_active(False)
        self.status.set(status)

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
            "3. Set Countdown, Laps, Speed (1-300 chars/s) or Maximum speed.\n"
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
