@echo off
setlocal
set "edge_exit_code=1"
pushd "%~dp0" || goto launch_failed
if not exist ".env" (
    >&2 echo Missing .env. Copy .env.example to .env and configure this edge.
    popd
    goto launch_failed
)
call uv run main.py %*
set "edge_exit_code=%errorlevel%"
popd
if "%edge_exit_code%"=="0" exit /b 0

:launch_failed
>&2 echo Mini CVD reactor exited with code %edge_exit_code%.
pause
exit /b %edge_exit_code%
