@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo 首次运行，正在创建虚拟环境并安装依赖...
    python -m venv .venv
    if errorlevel 1 (
        echo 创建虚拟环境失败，请确认已安装 Python 3.10+ 并加入 PATH。
        pause
        exit /b 1
    )
    ".venv\Scripts\pip.exe" install -r requirements.txt
    if errorlevel 1 (
        echo 依赖安装失败，请检查网络连接后重试。
        pause
        exit /b 1
    )
)

echo 正在启动 Bili2NCM (B站歌单转网易云)...
echo 启动后会自动打开浏览器，关闭此窗口即可退出服务。
echo.
".venv\Scripts\python.exe" "main.py"
pause
