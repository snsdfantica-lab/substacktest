@echo off
REM Run by Windows Task Scheduler every 15 minutes. Edit the two paths below.
set REPO=C:\Users\you\substacktest
set PYTHON=C:\Users\you\AppData\Local\Programs\Python\Python312\python.exe
cd /d "%REPO%"
"%PYTHON%" -m pm_dashboard.refresh >> "%REPO%\pm_dashboard\refresh.log" 2>&1
