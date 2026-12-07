@echo off
rem Debug only: opens a console and keeps start_electron.ps1 logs.
rem For daily use, open the desktop shortcut or the VBS launcher.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_electron.ps1"
if errorlevel 1 pause

