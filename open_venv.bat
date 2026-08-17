@echo off
chcp 65001 > nul
title DART Project - Virtual Environment (venv)

cd /d "%~dp0"

if not exist "venv\Scripts\activate.bat" (
    echo [오류] venv 가상환경을 찾을 수 없습니다.
    echo 가상환경(venv)이 존재하는지 확인해주세요.
    pause
    exit /b 1
)

echo ========================================================
echo   DART Data Extractor - 가상환경(venv) 활성화 완료
echo ========================================================
echo.
echo * 가상환경이 정상적으로 활성화되었습니다.
echo * 'python app.py' 로 서버를 실행하거나 원하는 파이썬 명령어를 입력하세요.
echo * 종료하려면 'exit' 또는 'deactivate'를 입력하세요.
echo.

cmd /k "call venv\Scripts\activate.bat"
