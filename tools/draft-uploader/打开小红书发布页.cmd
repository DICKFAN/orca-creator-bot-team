@echo off
chcp 65001 >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0open_creator_page.ps1" -Platform xhs
if errorlevel 1 pause
