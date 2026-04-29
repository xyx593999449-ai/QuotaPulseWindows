@echo off
setlocal
cd /d %~dp0

REM 需要先安装 pyinstaller：
REM py -m pip install pyinstaller

py -m PyInstaller ^
  --noconfirm ^
  --windowed ^
  --name QuotaPulseWindows ^
  --onefile ^
  app.py

endlocal
