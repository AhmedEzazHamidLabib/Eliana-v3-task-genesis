@echo off
rem One-command launcher for Windows. All the logic lives in run.py; this only
rem finds a Python to start it with. Usage: run.cmd [ui|cli|voice|clm|test|doctor] [--debug] [--open]
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if %ERRORLEVEL%==0 (
  py -3 run.py %*
) else (
  python run.py %*
)
exit /b %ERRORLEVEL%
