@echo off
rem Starts MediFlow: the API (with its database), the website and the phone app (Expo tunnel).
rem Each opens in its own window. Close a window or press Ctrl+C in it to stop that part.
rem "npm install" runs first each time, so new features that need new packages just work.

set "ROOT=%~dp0"
set "PATH=C:\Program Files\nodejs;%APPDATA%\npm;%PATH%"

rem Point the phone app at this computer's current Wi-Fi address (it can change).
powershell -NoProfile -ExecutionPolicy Bypass -File "%ROOT%scripts\set-phone-address.ps1"

start "MediFlow API" /D "%ROOT%api" cmd /k ".venv\Scripts\activate.bat && uvicorn app.main:app --reload --host 0.0.0.0"

start "MediFlow Website" /D "%ROOT%web" cmd /k "npm install --no-audit --no-fund && npm run dev"

start "MediFlow Phone App" /D "%ROOT%mobile" cmd /k "npm install --no-audit --no-fund && (if not exist node_modules\@expo\ngrok npm install --no-save @expo/ngrok@^4.1.0) && npx expo start --tunnel ngrok"

echo.
echo MediFlow is starting in three windows.
echo   Website on this computer:  http://localhost:3000
echo   Website on a phone or tablet on the same Wi-Fi (staff, patient portal and kiosk):
for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /c:"IPv4"') do for /f "tokens=*" %%b in ("%%a") do echo     http://%%b:3000
echo   Phone app: type the exps:// address from the "MediFlow Phone App" window into Expo Go.
echo   Sign-in codes print in the "MediFlow API" window.
echo If the phone app says "Failed to connect to ...:8000", run scripts\allow-phone-access.bat once
echo   (it lets phones on your Wi-Fi through the Windows firewall), and check the phone is on the same Wi-Fi.
echo If the phone app says the tunnel took too long, press Ctrl+C in that window and run:
echo   npx expo start --tunnel ngrok
echo.
pause
