@echo off
chcp 65001 >nul
pushd "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Сначала создайте окружение: python -m venv .venv
    echo Затем установите зависимости: .venv\Scripts\python.exe -m pip install -r requirements.txt
    pause
    popd
    exit /b 1
)
".venv\Scripts\python.exe" main.py
if errorlevel 1 pause
popd
