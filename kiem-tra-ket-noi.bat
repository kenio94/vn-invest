@echo off
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"
if not exist .venv\Scripts\activate.bat ( echo Chua cai dat. Hay chay cai-dat.bat truoc. & pause & exit /b 1 )
call .venv\Scripts\activate.bat
echo === Kiem tra danh sach ma va gia tat ca ma theo ngay ===
python -m vninvest.cli probe-universe
echo.
echo === Kiem tra doc bao cao tai chinh (FPT) ===
python -m vninvest.cli probe-fin FPT
echo.
echo Chup man hinh cua so nay gui lai neu co dong "LOI" hoac "chua map".
pause
