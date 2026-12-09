@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [知域 ZhiYu] 正在启动 MAR 后端 + 网页展示台 + Android/Wear OS 真实双模拟器...
python start_zhiyu.py --with-emulators %*
pause
