@echo off
rem Sao luu du lieu tool Tao Page (+ so ho so ixBrowser ma hoa AES-256). Khong can tat tool.
cd /d "%~dp0"
set PYTHONUTF8=1
".venv\Scripts\python.exe" page_factory\backup.py %*
pause
