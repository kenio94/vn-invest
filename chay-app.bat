@echo off
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"
if not exist .venv\Scripts\activate.bat ( echo Chua cai dat. Hay chay cai-dat.bat truoc. & pause & exit /b 1 )
call .venv\Scripts\activate.bat
echo VN Invest dang chay tai http://127.0.0.1:8000  (DU LIEU THAT)
echo Neu chua co du lieu: chay cap-nhat-ngay.bat truoc, hoac vao tab He thong bam "Cap nhat cuoi ngay".
echo De cua so nay mo: tat cua so la app dung. Tu dong cap nhat luc 08:30 va sau 15:30 ngay thuong.
start "" http://127.0.0.1:8000
python -m vninvest.cli serve --schedule
pause
