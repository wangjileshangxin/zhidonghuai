@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -I -S -B "%~dp0collect_zhiying.py"
    if not errorlevel 1 exit /b 0
)
if exist "..\start_workbench.bat" if exist "..\.venv\Scripts\python.exe" (
    "..\.venv\Scripts\python.exe" -I -S -B "%~dp0collect_zhiying.py"
    if not errorlevel 1 exit /b 0
)
where py.exe >nul 2>&1
if not errorlevel 1 (
    py.exe -3 -I -S -B "%~dp0collect_zhiying.py"
    if not errorlevel 1 exit /b 0
)
where python.exe >nul 2>&1
if not errorlevel 1 (
    python.exe -I -S -B "%~dp0collect_zhiying.py"
    if not errorlevel 1 exit /b 0
)
echo Please copy both files next to start_workbench.bat and try again.
pause
exit /b 1
