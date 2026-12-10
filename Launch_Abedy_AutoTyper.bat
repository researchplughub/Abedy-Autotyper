@echo off
setlocal
cd /d "%~dp0"

where pyw >nul 2>nul
if %errorlevel%==0 (
    pyw -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
    if %errorlevel%==0 (
        start "" pyw -3 "%~dp0AbedyAutoTyper.py"
        exit /b 0
    )
)

where py >nul 2>nul
if %errorlevel%==0 (
    py -3 "%~dp0AbedyAutoTyper.py"
    if errorlevel 1 pause
    exit /b %errorlevel%
)

where pythonw >nul 2>nul
if %errorlevel%==0 (
    pythonw -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
    if %errorlevel%==0 (
        start "" pythonw "%~dp0AbedyAutoTyper.py"
        exit /b 0
    )
)

where python >nul 2>nul
if %errorlevel%==0 (
    python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
    if %errorlevel%==0 (
        python "%~dp0AbedyAutoTyper.py"
        if errorlevel 1 pause
        exit /b %errorlevel%
    )
)

echo Python 3.10+ was not found.
echo Please install Python from https://www.python.org/downloads/windows/
echo (Make sure "Add Python to PATH" is checked.)
pause
exit /b 1
