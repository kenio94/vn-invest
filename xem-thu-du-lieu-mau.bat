@echo off
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"
if not exist .venv\Scripts\activate.bat ( echo Chua cai dat. Hay chay cai-dat.bat truoc. & pause & exit /b 1 )
call .venv\Scripts\activate.bat
set VNI_DB=%~dp0data\demo.db
set VNI_OUT=%~dp0data\demo-out
echo Chay voi DU LIEU MAU (khong anh huong du lieu that) tai http://127.0.0.1:8001
python -m vninvest.cli demo
start "" http://127.0.0.1:8001
python -m vninvest.cli serve --port 8001
pause
