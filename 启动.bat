@echo off
title ChargeMap - Charging Station Map
cd /d "%~dp0"
echo Starting ChargeMap ...
python run.py
if errorlevel 1 pause
