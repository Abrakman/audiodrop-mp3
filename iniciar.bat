@echo off
title AudioDrop - YouTube a MP3
cd /d "%~dp0"
echo Iniciando AudioDrop en http://127.0.0.1:8765 ...
start "" "http://127.0.0.1:8765"
python server.py
pause
