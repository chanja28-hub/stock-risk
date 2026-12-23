@echo off
title Stockloan RMS - High-Speed Mobile Launcher v4
cd /d "%~dp0"

echo ====================================================================
echo   [Stockloan RMS Dashboard] High-Speed PC + Mobile Launcher v4
echo ====================================================================
echo.

rem 1. Verify app.py and Python
if not exist "app.py" goto NO_APP
where python >nul 2>&1
if errorlevel 1 goto NO_PYTHON

rem 2. Fast cleanup of existing cloudflared and port 8501 listener
echo [1/4] Cleaning up old tunnel and port 8501 process...
taskkill /F /IM cloudflared.exe >nul 2>&1
for /f "tokens=5" %%a in ('netstat -aon ^| findstr ":8501 " ^| findstr "LISTENING"') do taskkill /F /PID %%a >nul 2>&1

rem 3. Start Streamlit server with low-overhead flags
echo [2/4] Starting Streamlit Dashboard Server on 127.0.0.1:8501...
start "RMS_Server" cmd /k "python -m streamlit run app.py --server.address 0.0.0.0 --server.port 8501 --server.headless true --server.fileWatcherType none --browser.gatherUsageStats false"

rem Single lightweight Python TCP wait loop - polls every 0.3s up to 25s, zero PowerShell spawn overhead
python -c "import socket,time,sys; [sys.exit(0) for _ in range(80) if not (socket.socket().connect_ex(('127.0.0.1',8501)) and (time.sleep(0.3) or True))]; sys.exit(1)"
if errorlevel 1 goto SERVER_TIMEOUT
goto SERVER_READY

:SERVER_TIMEOUT
echo [WARNING] Server took longer than 25s to open port 8501.
echo Please check the RMS_Server window for any Python errors.
echo Continuing to tunnel step...

:SERVER_READY
echo       -> Dashboard server is ready at http://127.0.0.1:8501
echo.

rem 4. Locate valid cloudflared.exe larger than 10MB
set "CF_BIN="
call :CHECK_CF "%~dp0cloudflared.exe"
if defined CF_BIN goto FOUND_CF
call :CHECK_CF "%USERPROFILE%\cloudflared.exe"
if defined CF_BIN goto FOUND_CF
call :CHECK_CF "%USERPROFILE%\Downloads\cloudflared.exe"
if defined CF_BIN goto FOUND_CF
call :CHECK_CF "%USERPROFILE%\Desktop\cloudflared.exe"
if defined CF_BIN goto FOUND_CF

if exist "%~dp0cloudflared.exe" del /f /q "%~dp0cloudflared.exe" >nul 2>&1

echo [3/4] Downloading cloudflared.exe - first time only...
curl.exe -f -L -s -o "%~dp0cloudflared.exe" "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
call :CHECK_CF "%~dp0cloudflared.exe"
if defined CF_BIN goto FOUND_CF

echo       -> curl download failed, retrying via PowerShell...
if exist "%~dp0cloudflared.exe" del /f /q "%~dp0cloudflared.exe" >nul 2>&1
powershell -NoProfile -Command "Invoke-WebRequest -Uri 'https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe' -OutFile '%~dp0cloudflared.exe'"
call :CHECK_CF "%~dp0cloudflared.exe"
if defined CF_BIN goto FOUND_CF
goto DL_FAIL

:FOUND_CF
echo [3/4] Using verified cloudflared: %CF_BIN%
echo.

rem 5. Launch Cloudflare Tunnel with automatic QUIC/HTTP2 fallback on 127.0.0.1:8501
echo [4/4] Opening Mobile/External HTTPS Tunnel to http://127.0.0.1:8501...
echo ====================================================================
echo  Copy the [ https://xxxx.trycloudflare.com ] URL shown below
echo  and open it on your smartphone or external PC.
echo  * Keep BOTH black windows open while using. Press Ctrl+C to stop.
echo ====================================================================
echo.

echo [Attempt 1/3] Protocol: auto - QUIC/HTTP2 auto-negotiation...
"%CF_BIN%" tunnel --protocol auto --edge-ip-version 4 --url http://127.0.0.1:8501
if %errorlevel%==0 goto DONE

echo.
echo [Attempt 2/3] Auto mode exited with error. Switching to HTTP2...
timeout /t 2 /nobreak > nul
"%CF_BIN%" tunnel --protocol http2 --edge-ip-version 4 --url http://127.0.0.1:8501
if %errorlevel%==0 goto DONE

echo.
echo [Attempt 3/3] HTTP2 exited with error. Switching to QUIC...
timeout /t 2 /nobreak > nul
"%CF_BIN%" tunnel --protocol quic --edge-ip-version 4 --url http://127.0.0.1:8501
if %errorlevel%==0 goto DONE

echo.
echo [ERROR] All tunnel protocols failed. Check firewall or wait 2-3 min if rate-limited.
echo * Same Wi-Fi access is still available via Network URL in the RMS_Server window.
pause
exit /b 1

:DONE
echo.
echo Tunnel stopped cleanly.
pause
exit /b 0

:CHECK_CF
if not exist "%~1" exit /b 1
set "CF_SIZE=%~z1"
if not defined CF_SIZE exit /b 1
if %CF_SIZE% LSS 10000000 exit /b 1
set "CF_BIN=%~1"
exit /b 0

:NO_APP
echo [ERROR] app.py was not found in this folder: %~dp0
echo Please put start_rms_mobile.bat in the SAME folder as app.py.
echo Files in this folder ending with .py:
dir /b *.py 2>nul
echo.
pause
exit /b 1

:NO_PYTHON
echo [ERROR] python command was not found in PATH.
echo Please check your Python installation.
echo.
pause
exit /b 1

:DL_FAIL
echo [ERROR] Failed to download a valid cloudflared.exe.
echo Please download it manually in your browser and save as cloudflared.exe here:
echo https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe
echo.
pause
exit /b 1
