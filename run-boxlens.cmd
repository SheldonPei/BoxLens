@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo .venv not found. See README.md for setup.
  pause
  exit /b 1
)
if not exist "desktop\renderer\index.html" (
  echo Build the renderer first: npm --prefix desktop ci ^&^& npm --prefix desktop run build
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" -m boxlens %*
