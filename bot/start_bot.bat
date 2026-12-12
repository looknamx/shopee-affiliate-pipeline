@echo off
cd /d "%~dp0"

:loop
echo [%date% %time%] Starting Shopee Affiliate Discord Bot... >> "%~dp0bot.log"
"C:\Users\looknam\AppData\Local\Programs\Python\Python313\python.exe" -u bot.py >> "%~dp0bot.log" 2>&1
echo [%date% %time%] Bot stopped or disconnected. Restarting in 10 seconds... >> "%~dp0bot.log"
timeout /t 10 /nobreak > nul
goto loop
