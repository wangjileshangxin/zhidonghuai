@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
 echo Python environment missing. Run install_workbench.bat first.
 pause
 exit /b 1
)
".venv\Scripts\python.exe" -X utf8 -B release_check.py --full
set "CHECK_CODE=%errorlevel%"
echo See data\release_full_check.json for results.
pause
exit /b %CHECK_CODE%
