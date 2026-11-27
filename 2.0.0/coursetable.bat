@echo off
rem Course table floating board launcher.
rem Drop this file and coursetable.py into <app>/2.0.0/ to use with the upstream build.
setlocal EnableExtensions
cd /d "%~dp0"

set "PY="
if exist "%~dp0..\python\pythonw.exe" set "PY=%~dp0..\python\pythonw.exe"
if not defined PY if exist "%~dp0..\.venv\Scripts\pythonw.exe" set "PY=%~dp0..\.venv\Scripts\pythonw.exe"
if not defined PY (
  for /f "delims=" %%I in ('where pythonw 2^>nul') do if not defined PY set "PY=%%I"
)
if not defined PY (
  for /f "delims=" %%I in ('where python 2^>nul') do if not defined PY set "PY=%%I"
)
if not defined PY goto nopy

start "" "%PY%" "%~dp0coursetable.py"
exit /b 0

:nopy
echo [ERROR] Python not found. Install Python 3.10+ (with tcl/tk) or add a portable python\ folder.
pause
exit /b 1
