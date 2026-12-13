ABEDY AUTOTYPER -- WINDOWS (v1.0.0)
=========================================

See README.md for full documentation.

What's included
---------------
* AbedyAutoTyper.py + abedy_autotyper/ -- full GUI application (Python standard library only).
* Launch_Abedy_AutoTyper.bat -- double-click to start on Windows with Python 3.10+.
* Build_Abedy_AutoTyper_EXE.bat -- builds standalone dist\AbedyAutoTyper.exe (uses PyInstaller).

Quick start
-----------
1. Install Python 3.10+ from python.org/downloads/windows/ if needed.
2. Double-click Launch_Abedy_AutoTyper.bat (or run dist\AbedyAutoTyper.exe).
3. Paste text/code, click Open File (Ctrl+O), or Load Clipboard.
4. Choose Exact Paste, Normal Auto-Type, or Smart Code Typing.
5. Set countdown, laps, and speed; click START, then focus your target editor.
6. F8 = STOP anywhere; F9 = PAUSE/RESUME during countdown or typing.

Source preservation
-------------------
* Loading a source file never modifies it.
* Every START saves a backup snapshot at:
  Documents\AbedyAutoTyper\backups
* Unedited opened files preserve ORIGINAL FILE BYTES and exact line endings.
* Save As refuses to overwrite the opened original file.
