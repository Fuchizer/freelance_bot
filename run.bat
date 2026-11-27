@echo off
chcp 65001 >nul
cd /d "%~dp0"
python -m pip install -r requirements.txt
if not exist .env (copy .env.example .env & notepad .env)
python bot.py
pause
