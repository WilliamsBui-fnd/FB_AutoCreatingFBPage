@echo off
rem Mo mini tool Quan ly Page (http://127.0.0.1:8790)
cd /d "%~dp0"
set PYTHONUTF8=1
".venv\Scripts\python.exe" page_manager\server.py
pause
