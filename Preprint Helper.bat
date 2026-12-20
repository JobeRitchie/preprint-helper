@echo off
setlocal
title Preprint Helper
rem Double-click this file, or drop a .docx on it.

set "DOC="
if not "%~1"=="" set "DOC=%~f1"
pushd "%~dp0"

rem Use the first Python that is new enough and has the packages.
set "TEST=import sys, lxml.etree, scipy.stats, reportlab, PIL; sys.exit(sys.version_info < (3, 11))"
set "PY="
for %%P in (python.exe "%USERPROFILE%\anaconda3\python.exe" "%USERPROFILE%\miniconda3\python.exe") do (
    if not defined PY %%P -c "%TEST%" >nul 2>nul && set "PY=%%P"
)
if not defined PY py -3 -c "%TEST%" >nul 2>nul && set "PY=py -3"
if defined PY goto run

rem No Python has the packages yet, so offer to add them to one that is new enough.
set "NEW=import sys; sys.exit(sys.version_info < (3, 11))"
for %%P in (python.exe "%USERPROFILE%\anaconda3\python.exe" "%USERPROFILE%\miniconda3\python.exe") do (
    if not defined PY %%P -c "%NEW%" >nul 2>nul && set "PY=%%P"
)
if not defined PY py -3 -c "%NEW%" >nul 2>nul && set "PY=py -3"
if not defined PY (
    echo Preprint Helper needs Python 3.11 or newer.
    echo Install it from https://www.python.org/downloads/ and start this file again.
    echo.
    goto end
)
echo Preprint Helper needs to install its packages once. This uses the internet.
set "ANSWER="
set /p "ANSWER=Install them now? Type Y and press Enter: "
if /i not "%ANSWER%"=="Y" goto end
%PY% -m pip install -e .
if errorlevel 1 (
    echo.
    echo The packages could not be installed.
    goto end
)
echo.

:run
%PY% -m preprint_helper.start "%DOC%"
echo.

:end
popd
pause
