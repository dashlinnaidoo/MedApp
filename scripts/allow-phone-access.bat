@echo off
rem Run once: lets phones and tablets on your Wi-Fi reach MediFlow on this computer
rem (API on port 8000, website on port 3000). Windows asks for permission first.
net session >nul 2>&1
if %errorlevel% neq 0 (
  powershell -Command "Start-Process '%~f0' -Verb RunAs"
  exit /b
)
netsh advfirewall firewall delete rule name="MediFlow API and website" >nul 2>&1
netsh advfirewall firewall add rule name="MediFlow API and website" dir=in action=allow protocol=TCP localport=8000,3000 profile=private,public
echo.
echo Done. Phones on the same Wi-Fi can now reach MediFlow on this computer.
pause
