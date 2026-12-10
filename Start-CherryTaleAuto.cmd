@echo off
setlocal
cd /d "%~dp0"
set PYTHONPATH=%~dp0src;%PYTHONPATH%
python -m cherrytale_auto gui %*
if errorlevel 1 pause
