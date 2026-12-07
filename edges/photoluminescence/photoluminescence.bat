@echo off
setlocal
pushd "%~dp0" || exit /b 1
if not exist ".env" (
    >&2 echo Missing .env. Copy .env.example to .env and configure this edge.
    popd
    exit /b 1
)
where uv.exe >nul 2>&1
if errorlevel 1 (
    if not exist "%USERPROFILE%\.local\bin\uv.exe" (
        >&2 echo uv.exe was not found. Install uv or add it to PATH.
        popd
        exit /b 1
    )
    set "PATH=%USERPROFILE%\.local\bin;%PATH%"
)
uv.exe run main.py
set "edge_exit_code=%errorlevel%"
popd
exit /b %edge_exit_code%
