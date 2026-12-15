# Abedy AutoTyper v1.0.0

**Abedy AutoTyper** is a lightweight, Windows-only desktop utility for transferring programming code, chats, documents, and essays into any target editor—either instantaneously via exact clipboard paste or character-by-character via simulated keyboard input.

Built with the **Python standard library only** at runtime (Tkinter + Win32 `ctypes`), with an optional standalone portable `.exe` build via PyInstaller.

---

## Features

- **Three Typing & Transfer Modes**
  - **Exact Paste:** Transfers plain Unicode text via the Windows clipboard (`CF_UNICODETEXT`), preserving indentation, spaces, tabs, and line endings (`CRLF`/`LF`). Supports selectable **`Ctrl+V`** (standard editors/apps) and **`Ctrl+Shift+V`** (terminals/WSL).
  - **Normal Auto-Type:** Simulates character-by-character typing (`Enter`, `Tab`, and `KEYEVENTF_UNICODE`, including surrogate pairs/emoji and programming symbols) at **1–300 chars/s** or **Maximum speed**.
  - **Smart Code Typing:** Character-by-character typing tailored for code, with **optional Smart Indent Correction** that avoids double-indentation in auto-indenting editors such as VS Code while **never blindly deleting existing text**.
- **Reliable, Configurable Global Hotkeys**
  - **`F8`** — Stop immediately (works during countdown and active typing/pasting, safely releasing modifier keys).
  - **`F9`** — Pause / Resume (works during both countdown and active execution).
  - Automatically detects hotkey conflicts (e.g., if another app or instance already registered `F8`/`F9`) and falls back to available alternatives (`Ctrl+Shift+F8` / `Ctrl+Shift+F9`, `Ctrl+Alt+X` / `Ctrl+Alt+P`, etc.), with a **Hotkeys** configurator dialog saved to `Documents\AbedyAutoTyper\settings.json`.
  - Powered by a dedicated Win32 `GetMessageW` hotkey thread so Tkinter's event loop never drops hotkey events.
- **Data & Source Protection**
  - Loading a file never modifies it on disk.
  - Unedited opened files preserve exact original file bytes and line endings (`CRLF`/`LF`).
  - **Save As (`Ctrl+S`)** refuses to overwrite the currently opened original file.
  - Every **START** writes a timestamped `.bak` snapshot to `Documents\AbedyAutoTyper\backups\`.
  - Optional restoration of prior plain-text clipboard content after Exact Paste finishes.
- **Clean, DPI-Aware Windows UI**
  - Prominent **START**, **PAUSE / RESUME (F9)**, and **STOP (F8)** buttons directly below the compact, scrollable source editor.
  - Live speed slider (`1–300 chars/s` with WPM & CPM readout), **Maximum speed** option, and **actual typing speed** readout—adjustable live while typing is running.
  - Permanently green progress bar (`0%–100%`) driven directly by submitted character count (`completed / total` across all spaces, tabs, line breaks, and repeated laps), freezing immediately on Pause and preserving partial progress on Stop.
  - Current lap badge (`Lap: X / Y`) and color-coded status indicator (`READY`, `COUNTDOWN`, `TYPING`, `PAUSED`, `STOPPED`, `COMPLETED`, ending with **`Typing Completed Successfully`**).
  - Built-in GitHub update checker (`Help > Check for updates...`) with a **Restart to Update** popup when a newer release is published.
  - Toolbar buttons and keyboard shortcuts: **`Ctrl+O`** (Open), **`Ctrl+S`** (Save Copy As), **`Ctrl+A`** (Select All).

---

## Quick Start (Python)

1. Install **Python 3.10+** for Windows from [python.org](https://www.python.org/downloads/windows/).
2. Double-click **`Launch_Abedy_AutoTyper.bat`** (or run `py -3 AbedyAutoTyper.py`).
3. Paste text/code into the editor, click **Open File** (`Ctrl+O`), or click **Load Clipboard**.
4. Choose **Exact Paste**, **Normal Auto-Type**, or **Smart Code Typing**.
5. Set your countdown, laps, and speed, click **START**, and focus the destination window before the countdown ends.

---

## Building a Portable Windows `.exe`

Double-click **`Build_Abedy_AutoTyper_EXE.bat`**, or run:

```bat
py -3 -m pip install pyinstaller
py -3 -m PyInstaller --noconfirm --clean --onefile --windowed --icon assets\abedy_autotyper.ico --add-data "assets\abedy_autotyper.ico;assets" --version-file version_info.txt --name AbedyAutoTyper AbedyAutoTyper.py
```

The standalone executable is created at `dist\AbedyAutoTyper.exe` and runs on Windows without requiring Python to be installed.

---

## Accuracy, Speed & Smart Code Limitations

- **Exact Paste** is the most reliable option for 100% verbatim indentation, tabs/spaces, and line endings, though a destination app may still normalize line endings or reject clipboard pastes.
- **High-speed typing (100–300 chars/s / Maximum speed) & Windows Input vs. Target App Insertion:** Abedy AutoTyper uses Windows 1 ms multimedia timer resolution (`timeBeginPeriod(1)`) and `perf_counter()` deadline pacing, counting each character once after `SendInput` confirms Windows accepted the input event. Because Windows input injection is asynchronous and one-way, **Windows accepting an event does not guarantee the destination app inserted every character**—heavy editors (e.g., VS Code, browsers, Electron apps) may drop characters or show autocomplete popups at very high speeds. Lower the typing speed or use **Exact Paste** when 100% verbatim transfer is needed.
- **Smart Code Typing limitations:**
  - **Smart indent correction is optional** and **never sends `Backspace` or `Delete`**, so it cannot accidentally delete existing code.
  - On same-level or deeper-indented lines, it skips leading whitespace that matches the previous non-empty line's indentation (which auto-indenting editors copy on `Enter`).
  - Because `SendInput` is one-way and cannot inspect the target editor's buffer, **dedent lines** (stepping back out of a nested block), **language-specific extra auto-indent** (e.g., Python extensions auto-indenting after `:`), and **auto-closing brackets/quotes** cannot be corrected automatically without risking destructive edits. Use **Exact Paste** (or disable editor auto-indent/auto-closing) when exact formatting is required.
- **Elevated / Admin Windows:** Windows UIPI prevents non-admin apps from sending keystrokes or hotkeys into an elevated (Administrator) target window unless Abedy AutoTyper is also run as Administrator.
- **Clipboard restoration** restores prior **plain text (`CF_UNICODETEXT`) only**; images or rich-text clipboard formats are not preserved.

---

## Project Structure

```text
Abedy-Autotyper/
├── AbedyAutoTyper.py              # Main entry point
├── abedy_autotyper/               # Application package (stdlib only)
│   ├── __init__.py
│   ├── engine.py                  # Exact Paste, Normal Auto-Type, Smart Code engine
│   ├── hotkeys.py                 # Dedicated Win32 message-loop hotkey thread (F8/F9)
│   ├── storage.py                 # Safe file decoding, path checks, backups, settings
│   ├── ui.py                      # DPI-aware Tkinter GUI & green progress bar
│   ├── updater.py                 # GitHub Releases update checker & Restart-to-Update
│   ├── version.py                 # App metadata & version (`1.0.0`)
│   └── win32_api.py               # Verified SendInput structs, clipboard, timer
├── assets/
│   └── abedy_autotyper.ico        # Multi-resolution Windows icon
├── tests/                         # Automated unit & integration tests (unittest)
├── .github/workflows/
│   └── windows-build.yml          # Windows CI tests & PyInstaller build
├── Build_Abedy_AutoTyper_EXE.bat  # Local PyInstaller EXE builder
├── Launch_Abedy_AutoTyper.bat     # Windows Python launcher
├── requirements.txt               # Runtime/build dependency notes
├── version_info.txt               # Windows EXE version resource
├── README.md
└── README.txt
```

---

## Running Tests

```bat
py -3 -m unittest discover -s tests -v
```
