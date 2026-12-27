@echo off
rem Starts Bear from this folder. The first run prepares Python; it needs uv (https://docs.astral.sh/uv).
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
if exist "..\ffmpeg\bin\ffmpeg.exe" set "PATH=%~dp0..\ffmpeg\bin;%PATH%"
if not exist ".venv\Scripts\python.exe" uv sync --locked --no-dev --no-install-project --python 3.12 || exit /b 1
".venv\Scripts\python.exe" -m swarm %*
