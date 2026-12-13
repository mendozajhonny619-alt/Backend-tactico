@echo off
setlocal
pushd "%~dp0" || exit /b 1
where py >nul 2>nul
if not errorlevel 1 goto :py
where python >nul 2>nul
if errorlevel 1 goto :missing
python tools\manage.py install --start %*
goto :done
:py
py -3 tools\manage.py install --start %*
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
