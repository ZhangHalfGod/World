@echo off
setlocal
pushd "%~dp0"
if "%~1"=="" (
  python -B 03_Tools\build.py 02_Config\array.json 02_Config\grid.json 02_Config\pivots.json --open
) else (
  python -B 03_Tools\build.py "%~f1" --open
)
if errorlevel 1 pause
popd
endlocal
