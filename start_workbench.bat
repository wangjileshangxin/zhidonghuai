@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
 echo Python environment missing. Run install_workbench.bat first.
 pause
 exit /b 1
)
".venv\Scripts\python.exe" -X utf8 -B release_check.py
if errorlevel 1 (
 echo Program integrity check failed. See data\release_check_result.json.
 pause
 exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" "%~dp0workflow_console.py"
exit /b 0
