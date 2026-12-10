@echo off
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"
if not exist data mkdir data
call .venv\Scripts\activate.bat
python -u -m unittest discover -s tests > data\tong-the.log 2>&1
python -u -m vninvest.cli run finsync >> data\tong-the.log 2>&1
python -u -m vninvest.cli fin-status >> data\tong-the.log 2>&1
python -u -m vninvest.cli run eod >> data\tong-the.log 2>&1
python -u -m vninvest.cli export-site --out data\site >> data\tong-the.log 2>&1
echo xong >> data\tong-the.log
exit
