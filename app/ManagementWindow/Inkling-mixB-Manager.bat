@echo off
rem Double-click to open the Inkling 2 Mini Fast mixB manager window. It starts/stops the local model (llama-server) only.
rem conhost --headless: run PowerShell with no console window (Windows Terminal ignores -WindowStyle Hidden).
start "" conhost.exe --headless powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0_internal\start-manager-window.ps1"
exit
