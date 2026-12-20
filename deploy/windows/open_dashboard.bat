@echo off
rem Opens the dashboard in your browser (only this PC can see it).
rem While the day trader is running, the page is read-only and refreshes itself.
setlocal
cd /d "%~dp0..\.."
set PYTHONUTF8=1
start "" "http://localhost:8501"
".venv\Scripts\streamlit.exe" run dashboard\app.py --server.address 127.0.0.1 --server.port 8501 --server.headless true --browser.gatherUsageStats false
