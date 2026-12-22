@echo off
setlocal
pushd "%~dp0"
python -B 03_Tools\build.py 02_Config\stack.json 02_Config\alignment.json --open
if errorlevel 1 pause
popd
endlocal
