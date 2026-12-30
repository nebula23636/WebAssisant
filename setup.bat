@echo off
chcp 65001 >nul
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo [webassistant] 未找到 Python，请先安装 Python 3.10+ 并勾选 Add to PATH。
  pause
  exit /b 1
)
echo 正在创建虚拟环境 .venv ...
python -m venv .venv
if errorlevel 1 ( echo 创建虚拟环境失败 & pause & exit /b 1 )
echo 正在安装 PySide6 + pythonnet（首次需要几分钟）...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install PySide6 pythonnet
if errorlevel 1 ( echo 安装失败，请检查网络或代理 & pause & exit /b 1 )
echo.
echo 安装完成，双击 run.bat 启动。
echo 提示：浏览器内核用系统的 WebView2（Win11 自带，Win10 装过 Edge 一般也有）。
pause
