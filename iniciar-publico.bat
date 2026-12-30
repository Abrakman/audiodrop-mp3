@echo off
title AudioDrop - Acceso Publico (localhost.run)
cd /d "%~dp0"

echo [1/2] Iniciando servidor local AudioDrop en http://127.0.0.1:8765 ...
start "AudioDrop Server" /min cmd /c "python server.py"

timeout /t 2 /nobreak >nul

echo [2/2] Abriendo tunel HTTPS publico con localhost.run ...
echo Copia la URL https://....lhr.life que aparecera abajo para abrir AudioDrop desde cualquier sitio.
echo (Manten esta ventana abierta mientras quieras usarla remotamente.)
echo.
ssh -o StrictHostKeyChecking=no -o ServerAliveInterval=30 -o ServerAliveCountMax=3 -R 80:127.0.0.1:8765 nokey@localhost.run
pause
