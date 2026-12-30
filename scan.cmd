@echo off
rem Запуск сканера: scan.cmd check-config | test-notify | once [--no-notify] | run
cd /d "%~dp0"
py -3 -m avito_scanner.cli %*
