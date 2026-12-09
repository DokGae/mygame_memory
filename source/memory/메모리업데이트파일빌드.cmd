@echo off
setlocal
cd /d "%~dp0.."
"..\.venv\Scripts\python.exe" -m memory.tools.build_memory
if errorlevel 1 (
    echo Build failed. Nothing was published.
) else (
    echo Build complete: dist\memory
    echo Run the commit/publish launcher when ready to publish.
)
pause
