@echo off
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"
if not exist .venv\Scripts\activate.bat ( echo Chua cai dat. Hay chay cai-dat.bat truoc. & pause & exit /b 1 )
call .venv\Scripts\activate.bat
if not exist token.txt ( >token.txt echo %RANDOM%%RANDOM%%RANDOM% )
set /p VNI_TOKEN=<token.txt
echo.
echo === Mo cho dien thoai CUNG Wi-Fi ===
echo Dia chi IP cua may (chon dong dang 192.168.x.x hoac 10.x.x.x):
powershell -NoProfile -Command "(Get-NetIPAddress -AddressFamily IPv4 | Where-Object {$_.IPAddress -notlike '169.*' -and $_.IPAddress -ne '127.0.0.1'}).IPAddress"
echo.
echo Tren dien thoai mo:  http://DIA-CHI-IP:8000/?token=%VNI_TOKEN%
echo Bao cao dang trang:  http://DIA-CHI-IP:8000/report?token=%VNI_TOKEN%
echo (Lan dau Windows hoi tuong lua: chon Cho phep tren mang rieng tu.)
echo.
python -m vninvest.cli serve --schedule --host 0.0.0.0
pause
