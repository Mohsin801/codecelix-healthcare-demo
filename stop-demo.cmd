@echo off
title Stop Clinic Demo
cd /d "%~dp0backend"
uv run python -m app.demo stop
if errorlevel 1 pause
