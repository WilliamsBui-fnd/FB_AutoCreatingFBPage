@echo off
rem Mo tool Tao Page hang loat (http://127.0.0.1:8791) trong cua so dong lenh (xem log truc tiep).
rem Chay nen khong cua so: dung bieu tuong "Tao Page" tren Desktop (windows\launch.ps1).
cd /d "%~dp0"
set PYTHONUTF8=1
".venv\Scripts\python.exe" page_factory\server.py
pause
