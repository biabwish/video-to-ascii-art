@echo off
setlocal
if "%~1"=="" (
  echo Drag a video file onto this script.
  pause
  exit /b 1
)
python "%~dp0video.py" "%~f1" "%~dpn1-ascii.mp4" --amd
if errorlevel 1 (
  pause
  exit /b 1
)
