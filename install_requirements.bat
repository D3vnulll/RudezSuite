@echo off
cd /d "%~dp0"
where python >nul 2>nul
if %errorlevel%==0 (
    python -m pip install --upgrade pip
    python -m pip install -r requirements.txt
) else (
    py -3 -m pip install --upgrade pip
    py -3 -m pip install -r requirements.txt
)
