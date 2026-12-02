@echo off
REM ============================================================
REM  PhotoSheet Studio Suite v1.1 - run.bat
REM  Double-click kore app chalao. Admin dorkar nei.
REM  Prothombar dorkar hole packages (requests, Pillow,
REM  python-dotenv, OpenCV) ekbar install hobe - internet lagbe.
REM ============================================================
setlocal
title PhotoSheet Studio Suite v1.1
cd /d "%~dp0"

set PY=python
%PY% --version >nul 2>&1
if errorlevel 1 set PY=py
%PY% --version >nul 2>&1
if errorlevel 1 (
  echo.
  echo Python pawa jayni!
  echo Python 3.10 ba tar notun version install koro:
  echo https://www.python.org/downloads/
  echo Install korar somoy "Add Python to PATH" tick dite hobe.
  echo.
  pause
  exit /b 1
)

%PY% -c "import requests, PIL, dotenv" >nul 2>&1
if errorlevel 1 (
  echo Prothombar dorkar hole packages install hocche, ektu somoy lagbe...
  %PY% -m pip install --quiet requests Pillow python-dotenv
  if errorlevel 1 (
    echo Package install korte parlam na - internet check koro, tarpor abar run koro.
    pause
    exit /b 1
  )
)

%PY% -c "import cv2" >nul 2>&1
if errorlevel 1 (
  echo Face auto-detect-er jonno OpenCV install hocche...
  %PY% -m pip install --quiet "opencv-python==4.8.1.78" "numpy==1.26.4"
  if errorlevel 1 (
    echo NOTE: OpenCV install hoyni - Face auto-detect chara app cholbe,
    echo       face drag kore select kore nilei hobe.
  )
)

echo PhotoSheet Studio Suite v1.1 cholche...
%PY% app.py
if errorlevel 1 (
  echo.
  echo App bondho hoyeche ba kono somossa hoyeche.
  pause
)
