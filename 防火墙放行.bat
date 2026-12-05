@echo off
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Please run as Administrator.
    pause
    exit /b 1
)
netsh advfirewall firewall add rule name="ChargeMap 8510" dir=in action=allow protocol=TCP localport=8510
echo Done. Port 8510 open.
pause
