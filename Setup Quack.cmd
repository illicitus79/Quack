@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" py -3.12 -m venv .venv
if not exist ".venv\Scripts\python.exe" python -m venv .venv
if not exist ".venv\Scripts\python.exe" exit /b 1
".venv\Scripts\python.exe" -m pip --disable-pip-version-check --no-cache-dir install --only-binary=:all: -r requirements.txt
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" quack_launch.py record
".venv\Scripts\python.exe" prepare_audio.py
exit /b %errorlevel%
