@echo off
rem Auto Sub Resume: double-click this file on Windows to start.
cd /d "%~dp0"

where py >nul 2>nul
if %errorlevel%==0 (set PY=py -3) else (set PY=python)

%PY% --version >nul 2>nul
if errorlevel 1 (
  echo Python isn't installed. Install it from https://www.python.org/downloads/
  echo and tick "Add Python to PATH" during setup. Then double-click this file again.
  pause
  exit /b 1
)

if not exist ".venv" (
  echo First start: setting things up, about a minute...
  %PY% -m venv .venv
  if errorlevel 1 ( echo Couldn't set up. See the README. & pause & exit /b 1 )
)

".venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -r requirements.txt
if errorlevel 1 ( echo Couldn't install what the app needs. Check your internet connection. & pause & exit /b 1 )

".venv\Scripts\python.exe" -m autosubresume
pause
