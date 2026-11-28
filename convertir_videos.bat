@echo off
chcp 65001 > nul
title VideoExplorer - Conversor de Vídeos
echo Iniciando script de conversión...
python "%~dp0convertir_videos.py"
pause
