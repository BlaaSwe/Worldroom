@echo off
setlocal
set "PYTHONPATH=%~dp0src"
set "WORLDROOM_PYTHON=%~dp0runtime\python.exe"
if not exist "%WORLDROOM_PYTHON%" set "WORLDROOM_PYTHON=%~dp0..\..\work\venv\Scripts\python.exe"
if not exist "%WORLDROOM_PYTHON%" set "WORLDROOM_PYTHON=python"
set "WORLDROOM_PROJECT=%~dp0worlds\My World"
if not "%~1"=="" set "WORLDROOM_PROJECT=%~1"
"%WORLDROOM_PYTHON%" -m world open "%WORLDROOM_PROJECT%"
if errorlevel 1 pause
