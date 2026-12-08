@echo off
cd /d "%~dp0"
where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw rudez_suite.py
    exit /b 0
) 
where pyw >nul 2>nul
if %errorlevel%==0 (
    start "" pyw -3 rudez_suite.py
    exit /b 0
) 
where python >nul 2>nul
if %errorlevel%==0 (
    start "" python rudez_suite.py
) else (
    start "" py -3 rudez_suite.py
)
