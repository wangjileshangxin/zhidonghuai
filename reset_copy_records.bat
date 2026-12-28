@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
if not exist ".venv\Scripts\python.exe" (
 echo Python environment missing. Put these files next to start_workbench.bat.
 pause
 exit /b 1
)
".venv\Scripts\python.exe" -X utf8 -B "%~dp0reset_copy_records.py"
set "RESET_CODE=%errorlevel%"
pause
exit /b %RESET_CODE%
