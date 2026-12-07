@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto setup_voice
".venv\Scripts\python.exe" quack_launch.py requirements
if not errorlevel 1 goto check_speech
echo Updating Quack's Python packages...
".venv\Scripts\python.exe" -m pip --disable-pip-version-check --no-cache-dir install --only-binary=:all: -r requirements.txt
if errorlevel 1 (
    echo Could not update the packages. Quack will open with the ones already installed.
) else (
    ".venv\Scripts\python.exe" quack_launch.py record
)

:check_speech
".venv\Scripts\python.exe" -c "from quack_audio import audio_is_ready; raise SystemExit(not audio_is_ready())"
if not errorlevel 1 goto launch

:setup_voice
echo Setting up local speech for Quack. The first run needs internet access.
call "%~dp0Setup Quack.cmd"
if errorlevel 1 echo Voice setup is incomplete. Quack can still open for typed chat.

:launch
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" "%~dp0quack.py"
) else (
    start "" pyw.exe -3.12 "%~dp0quack.py"
)
