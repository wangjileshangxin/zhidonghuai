@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
 py -3.12 -m venv .venv
 if errorlevel 1 python -m venv .venv
)
if not exist ".venv\Scripts\python.exe" goto fail
".venv\Scripts\python.exe" -m pip install -r requirements_workbench.txt
if errorlevel 1 goto fail
echo Installation complete. Run start_workbench.bat.
pause
exit /b 0
:fail
echo Installation failed. Check Python and network.
pause
exit /b 1
