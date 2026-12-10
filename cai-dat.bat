@echo off
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"
echo === VN Invest: cai dat ===
set PY=
where py >nul 2>nul && set PY=py -3
if "%PY%"=="" (where python >nul 2>nul && set PY=python)
if "%PY%"=="" (
  echo Chua co Python. Dang cai Python 3.12 bang winget...
  winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
  echo.
  echo Da cai xong Python. HAY DONG cua so nay va bam dup lai cai-dat.bat.
  pause
  exit /b 0
)
echo Dung Python: %PY%
%PY% -m venv .venv
if errorlevel 1 ( echo Loi tao moi truong ao & pause & exit /b 1 )
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 ( echo Loi cai thu vien & pause & exit /b 1 )
echo.
echo === Chay kiem thu ===
python -m unittest discover -s tests
echo.
echo CAI DAT XONG. Buoc tiep theo: bam dup kiem-tra-ket-noi.bat
pause
