@echo off
chcp 65001 > nul
title DART Audit Data Extractor

echo ========================================================
echo   DART Audit & Corporate Data Extractor 시작 중...
echo ========================================================
echo.

cd /d "%~dp0"

:: 1. 가상환경 및 파이썬 확인
if not exist "venv\Scripts\python.exe" (
    echo [오류] venv 가상환경을 찾을 수 없습니다.
    echo 가상환경이 생성되어 있는지 확인해주세요.
    pause
    exit /b 1
)

:: 2. .env 파일 확인
if not exist ".env" (
    echo [경고] .env 파일이 존재하지 않습니다.
    echo DART API Key가 정상적으로 설정되어 있는지 확인해주세요.
)

echo [*] 가상환경 활성화 및 서버 시작 준비...
echo [*] 잠시 후 웹 브라우저(http://127.0.0.1:5000)가 자동으로 열립니다.
echo [*] 서버를 종료하시려면 이 창에서 [Ctrl + C]를 누르세요.
echo.

:: 3. 2초 후 브라우저 자동 실행
start "" cmd /c "timeout /t 2 /nobreak > nul && start http://127.0.0.1:5000"

:: 4. Flask 웹 애플리케이션 실행
venv\Scripts\python.exe app.py

pause
