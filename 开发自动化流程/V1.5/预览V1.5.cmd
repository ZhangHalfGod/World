@echo off
setlocal
pushd "%~dp0.."
if "%~1"=="" (
  python -B 03_Tools\build.py V1.5\scatter.json V1.5\scatter_limit.json --open
) else (
  python -B 03_Tools\build.py "%~f1" --open
)
if errorlevel 1 pause
popd
endlocal
