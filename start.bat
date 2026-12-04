@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"

rem ============================================================
rem  Class Caller launcher
rem    start.bat         launch the app
rem    start.bat check   only print what would be used
rem
rem  Code dir : <version from version.json>\app.py
rem             -> app.py (flat layout)
rem             -> any *\app.py (repo layout: 2.0.0\app.py)
rem  Python   : .\python\  ->  .\.venv\  ->  PATH
rem ============================================================

set "VER="
if exist "%~dp0version.json" (
  for /f "usebackq delims=" %%V in (`powershell -NoProfile -NonInteractive -Command "try { $v=(Get-Content -LiteralPath '%~dp0version.json' -Raw -Encoding UTF8 | ConvertFrom-Json).version; if($v){Write-Output $v} } catch { }"`) do set "VER=%%V"
)
if not defined VER set "VER=2.0.0"

set "APP="
if exist "%~dp0%VER%\app.py" set "APP=%~dp0%VER%\app.py"
if not defined APP if exist "%~dp0app.py" set "APP=%~dp0app.py"

rem repo layout: code lives in a version-named subfolder (e.g. 2.0.0\)
if not defined APP (
  for /d %%D in ("%~dp0*") do (
    if exist "%%~fD\app.py" set "APP=%%~fD\app.py"
  )
)

set "PY="
if exist "%~dp0python\pythonw.exe" set "PY=%~dp0python\pythonw.exe"
if not defined PY if exist "%~dp0python\python.exe" set "PY=%~dp0python\python.exe"
if not defined PY if exist "%~dp0.venv\Scripts\pythonw.exe" set "PY=%~dp0.venv\Scripts\pythonw.exe"
if not defined PY if exist "%~dp0.venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"
if not defined PY (
  for %%P in (pythonw.exe python.exe) do (
    if not defined PY (
      for /f "delims=" %%I in ('where %%P 2^>nul') do (
        if not defined PY set "PY=%%I"
      )
    )
  )
)

if /i "%~1"=="check" (
  echo version : %VER%
  echo app.py  : %APP%
  echo python  : %PY%
  exit /b 0
)

if not defined APP goto noapp
if not defined PY goto nopy

start "" "%PY%" "%APP%"
exit /b 0

:noapp
echo [ERROR] app.py not found.
echo   tried: %~dp0%VER%\app.py
echo          %~dp0app.py
echo          %~dp0*\app.py
echo Please check version.json or extract all files first.
pause
exit /b 1

:nopy
echo [ERROR] Python not found.
echo   put a portable runtime in "%~dp0python\" (pythonw.exe)
echo   or create a venv in "%~dp0.venv\"
echo   or install Python 3.10+ and add it to PATH.
pause
exit /b 1
