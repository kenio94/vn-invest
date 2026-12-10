@echo off
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"
if not exist data mkdir data
call .venv\Scripts\activate.bat
python -u -m vninvest.cli info > data\info.txt 2>&1
python -u -m vninvest.cli run eod > data\run-eod.log 2>&1
echo xong >> data\run-eod.log
exit
