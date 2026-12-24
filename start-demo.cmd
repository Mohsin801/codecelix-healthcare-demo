@echo off
rem Everything with one click. The backup for the public address: start-demo.cmd ngrok
title Start Clinic Demo
cd /d "%~dp0backend"
uv run python -m app.demo start %1
pause
