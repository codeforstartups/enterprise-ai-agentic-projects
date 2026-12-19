@echo off
setlocal EnableDelayedExpansion
rem Vani setup: Python 3.12 + packages, all inside Vani's own folder (run by the installer; safe to run again)
cd /d "%~dp0.."
set "UV_PYTHON_INSTALL_DIR=%CD%\python"
set "UV_CACHE_DIR=%CD%\cache"
set "UV_PYTHON_PREFERENCE=only-managed"
echo ===== setup %date% %time% >> setup.log
"%~dp0uv.exe" python install 3.12 >> setup.log 2>&1
rem use the real folder, not uv's link to it (the installer may not follow links)
set "PY="
for /d %%D in ("%CD%\python\cpython-3.12.*-windows-x86_64-none") do set "PY=%%D\python.exe"
echo python: %PY% >> setup.log
if not exist .venv\Scripts\python.exe "%PY%" -m venv --without-pip .venv >> setup.log 2>&1
rem antivirus can briefly lock new files: retry a few times
set RESULT=1
for %%N in (1 2 3) do if not "!RESULT!"=="0" (
  "%~dp0uv.exe" pip install --link-mode=copy --python .venv\Scripts\python.exe -r requirements.txt >> setup.log 2>&1
  set RESULT=!errorlevel!
  if not "!RESULT!"=="0" ping -n 4 127.0.0.1 >nul
)
if not exist .env copy .env.example .env >nul
rmdir /s /q cache 2>nul
echo done (exit !RESULT!) >> setup.log
