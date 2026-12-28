@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
 ".venv\Scripts\python.exe" -X utf8 zy_sync.py %*
) else (
 python -X utf8 zy_sync.py %*
)
pause
