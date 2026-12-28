@echo off
rem WINDOWS: double-click this file to open Subtitler in your browser.
rem Press Ctrl+C in the window that appears to quit.
title Subtitler
cd /d "%~dp0"

".venv\Scripts\python.exe" -c "import subtitler" >nul 2>&1
if not errorlevel 1 goto start

echo Setting up Subtitler. This is only needed once and takes a few minutes...
py -3 -m venv .venv >nul 2>&1
if errorlevel 1 python -m venv .venv
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m pip install --quiet -e .
if errorlevel 1 goto failed

:start
where ffmpeg >nul 2>&1
if errorlevel 1 echo FFmpeg is missing. See the installation steps in README.md.
".venv\Scripts\subtitler.exe"
if errorlevel 1 pause
exit /b

:failed
echo Setup failed. See the installation steps in README.md.
pause
exit /b 1
