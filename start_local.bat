@echo off
chcp 65001 >nul
title AIoT Guard v2.0 PRO - Khoi Dong He Thong
cd /d "%~dp0"

echo ============================================================
echo   AIoT GUARD v2.0 PRO - SMART ACCESS CONTROL SYSTEM
echo ============================================================
echo.

where python >nul 2>nul
if %errorlevel% neq 0 (
    echo [LOI] Chua tim thay Python tren may!
    echo Vui long cai Python 3.10+ tai https://www.python.org/downloads/
    echo (Nho tick chon "Add Python to PATH" khi cai dat)
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Dang tao moi truong ao (.venv)...
    python -m venv .venv
)

echo [2/3] Dang kiem tra & cai dat thu vien can thiet...
call .venv\Scripts\python.exe -m pip install --upgrade pip >nul 2>nul
call .venv\Scripts\pip.exe install -r requirements.txt
if %errorlevel% neq 0 (
    echo [LOI] Cai dat thu vien that bai. Kiem tra ket noi mang!
    pause
    exit /b 1
)

echo.
echo [3/3] Dang khoi dong may chu Web AIoT Guard...
echo       - Giao dien Quan Tri: http://localhost:5000
echo       - Man hinh Kiosk Cua: http://localhost:5000/kiosk
echo       - Cong Tai & Huong Dan: http://localhost:5000/download
echo.
start "" "http://localhost:5000/kiosk"
call .venv\Scripts\python.exe app.py
pause
