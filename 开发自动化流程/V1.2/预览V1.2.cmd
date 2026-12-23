@echo off
setlocal
pushd "%~dp0.."
if "%~1"=="" (
  python -B 03_Tools\build.py V1.2\stack.json V1.2\alignment.json --open
) else (
  python -B 03_Tools\build.py "%~f1" --open
)
if errorlevel 1 pause
popd
endlocal
