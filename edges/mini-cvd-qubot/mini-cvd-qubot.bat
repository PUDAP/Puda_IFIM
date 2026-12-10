@echo off
setlocal
pushd "%~dp0" || exit /b 1
if not exist ".env" (
    >&2 echo Missing .env. Copy .env.example to .env and configure this edge.
    pause
    popd
    exit /b 1
)
set "UV=uv"
where uv >nul 2>&1
if errorlevel 1 (
    if exist "%USERPROFILE%\.local\bin\uv.exe" (
        set "UV=%USERPROFILE%\.local\bin\uv.exe"
    ) else (
        >&2 echo uv was not found. Install uv or add it to PATH.
        pause
        popd
        exit /b 1
    )
)
call "%UV%" run main.py
set "edge_exit_code=%errorlevel%"
if not "%edge_exit_code%"=="0" (
    >&2 echo Qubot edge exited with error %edge_exit_code%.
    >&2 echo Review the error above before retrying.
    pause
)
popd
exit /b %edge_exit_code%
