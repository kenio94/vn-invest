@echo off
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"
if not exist data mkdir data
call .venv\Scripts\activate.bat
python -u -m vninvest.cli run finsync > data\run-finsync.log 2>&1
python -u -m vninvest.cli fin-status >> data\run-finsync.log 2>&1
python -u -m vninvest.cli run finsync >> data\run-finsync.log 2>&1
echo xong >> data\run-finsync.log
exit
