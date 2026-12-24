@echo off
where pyw >nul 2>&1
if %errorlevel%==0 (
  start "" pyw -3 "%~dp0app\mstudio.py"
) else (
  start "" pythonw "%~dp0app\mstudio.py"
)
