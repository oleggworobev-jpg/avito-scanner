@echo off
rem Запуск Telegram-бота с командами /status, /last, /find, /pause, /resume
cd /d "%~dp0"
py -3 -m bot.main %*
