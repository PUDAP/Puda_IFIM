@echo off
setlocal
pushd "%~dp0" || exit /b 1
if not exist ".env" (
    >&2 echo Missing .env. Copy .env.example to .env and configure this edge.
    popd
    exit /b 1
)
if not exist "..\mini_cvd_force_sensor\.env" (
    >&2 echo Missing mini_cvd_force_sensor\.env. Configure both force sensors before starting the combined Edge host.
    popd
    exit /b 1
)
call uv run --locked main.py
set "edge_exit_code=%errorlevel%"
popd
exit /b %edge_exit_code%
