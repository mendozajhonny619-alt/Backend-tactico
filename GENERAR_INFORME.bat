@echo off
setlocal
pushd "%~dp0" || exit /b 1
if exist ".venv\Scripts\python.exe" goto :venv
where py >nul 2>nul
if not errorlevel 1 goto :py
where python >nul 2>nul
if errorlevel 1 goto :missing
python -B tools\manage.py report %*
goto :done
:venv
".venv\Scripts\python.exe" -B tools\manage.py report %*
goto :done
:py
py -3 -B tools\manage.py report %*
goto :done
:missing
echo Instala Python 3.10 o posterior y vuelve a ejecutar este archivo.
popd
pause
exit /b 1
:done
set "JE_EXIT=%ERRORLEVEL%"
popd
if not "%JE_EXIT%"=="0" pause
exit /b %JE_EXIT%
