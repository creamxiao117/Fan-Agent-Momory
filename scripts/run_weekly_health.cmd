@echo off
rem == AgentHub weekly health review: qwen4 weekly report + dashboard refresh ==
rem -- ENCODING CONTRACT (rules/chinese-text-encoding-discipline) -----------
rem  Keep this file ANSI (pure ASCII) + CRLF.
rem -------------------------------------------------------------------------
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONPATH="

for %%I in ("%~dp0..") do set "PROJ=%%~fI"
set "ROOT=%PROJ%\AgentMemoryHub"
set "ENGINE=%PROJ%\hub-engine"
set "PY=%PROJ%\.venv\Scripts\python.exe"
set "SKILLHUB=D:\AIwork\20260821-Fan-SkillHub"
set "LOG=%ROOT%\.sync\state\weekly-health.log"

if not exist "%ROOT%\.sync\state" mkdir "%ROOT%\.sync\state"
if not exist "%PY%" (
  echo [%date% %time%] ERROR: venv python not found: %PY% >> "%LOG%"
  endlocal & exit /b 127
)

echo [%date% %time%] ==== weekly health review start ==== >> "%LOG%"
cd /d "%ENGINE%"
"%PY%" -m scripts.hub_health --hub-root "%ROOT%" --skillhub-root "%SKILLHUB%" --weekly-review --html >> "%LOG%" 2>&1
set "RC=%ERRORLEVEL%"
echo [%date% %time%] ==== weekly health review done (exit %RC%) ==== >> "%LOG%"
endlocal & exit /b %RC%
