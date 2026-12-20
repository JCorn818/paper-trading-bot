@echo off
rem Runs the paper day trader and restarts it if it ever stops.
rem Close this window to stop it. Settings live in trader_args.txt (one line).
setlocal
cd /d "%~dp0..\.."
set PYTHONUTF8=1

if not exist "deploy\windows\trader_args.txt" copy "deploy\windows\trader_args.example.txt" "deploy\windows\trader_args.txt" >nul
set "TRADER_ARGS="
set /p TRADER_ARGS=<"deploy\windows\trader_args.txt"

:loop
".venv\Scripts\python.exe" -u -m bot.day_trader %TRADER_ARGS% --log-file "data\logs\day_trader.log"
echo.
echo Day trader exited with code %ERRORLEVEL%. Restarting in 30 seconds. Close this window to stop it.
timeout /t 30 /nobreak >nul
goto loop
