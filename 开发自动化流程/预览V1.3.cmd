@echo off
setlocal
pushd "%~dp0"
python -B 03_Tools\build.py 02_Config\variation.json --open
if errorlevel 1 pause
popd
endlocal
