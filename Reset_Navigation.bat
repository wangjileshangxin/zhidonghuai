@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" reset_nav.py
if errorlevel 1 pause
