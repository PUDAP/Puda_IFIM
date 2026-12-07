@echo off
setlocal
set "edge_exit_code=1"
pushd "%~dp0" || goto failed
if not exist ".env" (
    >&2 echo Missing .env. Copy .env.example to .env and configure this edge.
    popd
    goto failed
)
where uv.exe >nul 2>&1
if errorlevel 1 if exist "%USERPROFILE%\.local\bin\uv.exe" set "PATH=%USERPROFILE%\.local\bin;%PATH%"
call uv run --locked main.py
set "edge_exit_code=%errorlevel%"
popd
if "%edge_exit_code%"=="0" exit /b 0

:failed
>&2 echo Dobot MG400 edge exited with code %edge_exit_code%.
pause
exit /b %edge_exit_code%
