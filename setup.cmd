@echo off
setlocal
pushd "%~dp0" || exit /b 1
if exist ".venv\Scripts\python.exe" goto install
where.exe py.exe >nul 2>nul
if errorlevel 1 goto use_path
py.exe -3.12 -I -B -X utf8 -c "import struct,sys; sys.exit(struct.calcsize('P') != 8)" >nul 2>nul
if errorlevel 1 goto use_path
py.exe -3.12 -I -B -X utf8 bootstrap.py %*
goto done
:use_path
python.exe -I -B -X utf8 bootstrap.py %*
goto done
:install
".venv\Scripts\python.exe" -I -B -X utf8 bootstrap.py %*
:done
set "result=%ERRORLEVEL%"
popd
exit /b %result%
