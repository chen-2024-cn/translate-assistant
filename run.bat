@echo off
setlocal
chcp 65001 >nul
rem 与 CI 对齐: Windows 默认代码页不是 UTF-8, 不钉住时 Python 往 stdout 写中文会抛
rem UnicodeEncodeError。PYTHONUTF8 同时决定 open() 的默认编码。
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
cd /d "%~dp0"
set "VENV_PY=%~dp0.venv\Scripts\python.exe"
set "ALT_PY=%TEMP%\TranslateAssistant\venv\Scripts\python.exe"
rem   run.bat               无控制台启动(推荐, 双击即可); 缺环境时先自动安装
rem   run.bat --setup       只安装/修复源码环境: py -0p, 建 .venv, 装依赖, Qt 诊断, 配凭证
rem   run.bat --credentials 只重新配置百度翻译凭证(写 Windows 用户环境变量)
rem   run.bat --console     前台启动, 保留控制台看输出(调试用)
rem   run.bat --diagnose    只跑 Qt 启动诊断, 不启动程序

rem 解释器优先级: 项目 .venv -> 安全软件拦截时降级的 %TEMP% 环境 -> 系统已装解释器
rem 必须在参数分派之前算好, 否则 --diagnose/--console 会绕过 venv 用系统解释器。
if not exist "%VENV_PY%" if exist "%ALT_PY%" set "VENV_PY=%ALT_PY%"

if /i "%~1"=="--setup" goto setup
if /i "%~1"=="--credentials" goto credentials
if /i "%~1"=="--diagnose" goto diagnose
if /i "%~1"=="--console" goto console

if exist "%VENV_PY%" goto launch
echo [SETUP] 未找到虚拟环境, 先自动安装 (首次运行需要联网) ...
set "THEN_LAUNCH=1"
goto setup

:resolve_python
rem 共用: 有 venv 就用它, 否则交给 python_env.bat 找系统解释器并校验版本/架构
if exist "%VENV_PY%" (
    set "PYTHON=%VENV_PY%"
    exit /b 0
)
call scripts\python_env.bat
exit /b %errorlevel%

:launch
call :resolve_python
if errorlevel 1 goto failed
"%PYTHON%" scripts\diagnose_qt.py --check
if errorlevel 1 goto failed

rem 首选 pythonw.exe: 它不带控制台, 与启动它的终端完全解耦
rem 用字符串替换而不是 %%~dp 拼路径: 修饰符会把连续的 p 一起吃掉,
rem 早先的 %%~dpppythonw.exe 实际得到的是 \ythonw.exe, 于是每次都退到 vbs。
set "PYW=%PYTHON:python.exe=pythonw.exe%"
if exist "%PYW%" (
    start "" "%PYW%" "%~dp0main.py"
    exit /b 0
)

rem 兜底: 环境里没有 pythonw.exe(例如某些非官方工具建的 venv) 时,
rem 用 wscript 以隐藏窗口方式启动 python.exe, 同样不会留下可见终端。
rem 把解释器路径作为参数传进去, 否则 vbs 只会找项目 .venv, 认不出降级环境。
if exist "%~dp0run_silent.vbs" (
    wscript //nologo "%~dp0run_silent.vbs" "%PYTHON%"
    exit /b 0
)

echo [WARN] 未找到 pythonw.exe, 也没有 run_silent.vbs, 退化为前台启动。
start "" "%PYTHON%" "%~dp0main.py"
exit /b 0

:console
call :resolve_python
if errorlevel 1 goto failed
"%PYTHON%" "%~dp0main.py"
exit /b %errorlevel%

:diagnose
call :resolve_python
if errorlevel 1 goto failed
"%PYTHON%" scripts\diagnose_qt.py
exit /b %errorlevel%

:credentials
powershell -ExecutionPolicy Bypass -File scripts\set_credentials.ps1
if errorlevel 1 (
    echo [ERROR] 凭证配置失败或已取消, 原有环境变量未改动。
    pause
    exit /b 1
)
echo [OK] 凭证已写入 Windows 用户环境变量; 重开终端与程序后生效。
exit /b 0

:setup
echo [1/5] 当前可用的 Python 解释器 py -0p
py -0p
if errorlevel 1 (
    echo [ERROR] 未找到 Python Launcher^(py^)。请先安装标准 CPython 3.14 x64。
    goto setup_failed
)

echo [2/5] 建虚拟环境并安装 requirements.txt
set "ALT_ENV="
call scripts\venv_setup.bat "%~dp0.venv" "%~dp0requirements.txt" "" "PyQt5.QtWidgets, pyperclip, deep_translator, requests, win32api, openpyxl"
rem 单行 if + 块外使用: 同一括号块里 set 后立刻用 %var% 拿到的是解析时的旧值。
if errorlevel 2 set "ALT_ENV=%TEMP%\TranslateAssistant\venv"
if defined ALT_ENV (
    echo [WARN] 该项目目录内写文件被安全软件拦截, 典型表现是 PyQt5 的
    echo        d3dcompiler_47.dll 报 Permission denied。这与依赖版本无关。
    echo        改用 %ALT_ENV% 重试
    call scripts\venv_setup.bat "%ALT_ENV%" "%~dp0requirements.txt" "" "PyQt5.QtWidgets, pyperclip, deep_translator, requests, win32api, openpyxl"
)
if errorlevel 1 goto setup_failed
set "VENV_PY=%TA_VENV_PY%"
echo       解释器: %VENV_PY%

echo [3/5] 校验解释器版本与架构
"%VENV_PY%" --version
"%VENV_PY%" python_runtime.py
if errorlevel 1 goto setup_failed

echo [4/5] Qt 启动诊断 (等价于 run.bat --diagnose)
"%VENV_PY%" scripts\diagnose_qt.py
if errorlevel 1 (
    echo [ERROR] Qt 诊断未通过, 先修好再启动程序。
    goto setup_failed
)

echo [5/5] 百度翻译凭证
powershell -NoProfile -Command "if ([string]::IsNullOrEmpty([Environment]::GetEnvironmentVariable('BAIDU_APPID','User'))) { exit 1 } else { exit 0 }"
if errorlevel 1 (
    echo       未检测到 BAIDU_APPID, 现在配置:
    powershell -ExecutionPolicy Bypass -File scripts\set_credentials.ps1
    if errorlevel 1 (
        echo [ERROR] 凭证配置失败或已取消。
        goto setup_failed
    )
) else (
    echo       已配置 BAIDU_APPID, 跳过; 需要更换请运行 run.bat --credentials
)

echo.
echo [OK] 源码环境就绪。
if defined THEN_LAUNCH goto launch
exit /b 0

:setup_failed
echo.
echo [ERROR] 环境安装中止, 未启动程序。
pause
exit /b 1

:failed
echo.
echo [ERROR] 启动前检查失败。
echo   1. run.bat --setup     安装或修复源码环境
echo   2. run.bat --diagnose  查看具体原因
echo   3. 日志位置: logs\translate-assistant.log
pause
exit /b 1
