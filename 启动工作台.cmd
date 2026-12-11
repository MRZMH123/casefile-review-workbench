@echo off
setlocal
chcp 65001 >nul
pushd "%~dp0" || goto :failed
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -c "import sys; sys.exit(sys.version_info[:2] != (3, 12) or sys.prefix == sys.base_prefix)" >nul 2>&1
    if not errorlevel 1 goto :run
)
py -3.12 -c "import sys" >nul 2>&1
if not errorlevel 1 goto :create_with_py
python -c "import sys; sys.exit(sys.version_info[:2] != (3, 12))" >nul 2>&1
if errorlevel 1 goto :missing_python
echo 正在创建项目的 Python 3.12 虚拟环境……
python -m venv ".venv"
if errorlevel 1 goto :failed
goto :run

:create_with_py
echo 正在创建项目的 Python 3.12 虚拟环境……
py -3.12 -m venv ".venv"
if errorlevel 1 goto :failed

:run
".venv\Scripts\python.exe" -X utf8 "%~n0.py"
if errorlevel 1 goto :failed
popd
exit /b 0

:missing_python
echo 未找到 Python 3.12。请先安装 Windows 版 Python 3.12，并启用 py 启动器或将 python 加入 PATH。
:failed
echo 启动未完成。处理上方提示后，可再次双击本文件。
pause
exit /b 1
