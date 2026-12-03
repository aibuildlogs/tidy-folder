@echo off
rem Opens the Tidy Folder page in your browser. Needs Python 3.9 or newer (python.org).
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 scripts\tidy.py serve --open
) else (
  python scripts\tidy.py serve --open
)
if errorlevel 1 pause
