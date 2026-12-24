@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================
echo MediaOrganizer-Pro - Automated Test Runner
echo ============================================================
if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] .venv\Scripts\python.exe not found.
  echo Please follow README to create .venv and install requirements.txt
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m unittest discover -s tests -p "test_*.py" -v
set "TEST_EXIT=%ERRORLEVEL%"
echo.
if "%TEST_EXIT%"=="0" (
  echo [DONE] Tests finished with no failures or errors.
) else (
  echo [FAILED] Some tests failed or errored. Exit code: %TEST_EXIT%
)
pause
exit /b %TEST_EXIT%
