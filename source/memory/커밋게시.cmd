@echo off
setlocal
cd /d "%~dp0.."
set "LSJ_MEMORY_PY=%~dp0..\.venv\Scripts\python.exe"
if not exist "%LSJ_MEMORY_PY%" set "LSJ_MEMORY_PY=%~dp0..\..\.venv\Scripts\python.exe"
if not exist "%LSJ_MEMORY_PY%" set "LSJ_MEMORY_PY=python"
echo Committing current memory sources only. No build or Release publication.
"%LSJ_MEMORY_PY%" -m memory.tools.commit_source
set "LSJ_MEMORY_RESULT=%ERRORLEVEL%"
if not "%LSJ_MEMORY_RESULT%"=="0" (
    echo Publish failed. Check the error above.
) else (
    echo Memory source commit and push complete.
)
pause
exit /b %LSJ_MEMORY_RESULT%
