@echo off
cd /d "%~dp0"
set "PY=%LOCALAPPDATA%\Python\pythoncore-3.15-64\python.exe"
if not exist "%PY%" (echo STOP: Existing Python not found. No installation performed. & pause & exit /b 2)
"%PY%" R5_SERVER.py --paper
pause
