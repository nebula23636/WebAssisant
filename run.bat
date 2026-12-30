@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo [webassistant] 没有找到 .venv 虚拟环境，请先双击运行 setup.bat 安装依赖。
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" "run.py"
exit /b 0
