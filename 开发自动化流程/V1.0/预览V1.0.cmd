@echo off
setlocal
pushd "%~dp0.."
if "%~1"=="" (
  python -B 03_Tools\build.py V1.0\array.json V1.0\grid.json --open
) else (
  python -B 03_Tools\build.py "%~f1" --open
)
if errorlevel 1 pause
popd
endlocal
