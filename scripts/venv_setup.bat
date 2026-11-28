@echo off
rem 共用的虚拟环境准备: 建 venv + 装依赖 + 回报解释器路径。
rem 用法(必须在项目根目录调用):
rem   call scripts\venv_setup.bat <目标目录> <requirements 文件> <日志> <import 表达式>
rem 成功: errorlevel 0, 返回 TA_VENV_PY=<python.exe 全路径>
rem 依赖被安全软件拦截(写入 Permission denied): errorlevel 2 -- 调用方决定是否换目录重试
rem 其他失败: errorlevel 1
rem
rem 为什么需要 errorlevel 2: 某些终端安全产品会按文件名拦写 DLL(如 d3dcompiler_47.dll、
rem version.dll), 在项目目录里建 venv 装 PyQt5 必然失败, 但换到 %LOCALAPPDATA% 就成功。
rem 这是环境策略, 不是依赖问题, 必须区分开, 否则用户只会看到一句 OSError 无从下手。
setlocal enabledelayedexpansion
set "TA_TARGET=%~1"
set "TA_REQ=%~2"
set "TA_LOG=%~3"
set "TA_IMPORT=%~4"
set "TA_PIP_LOG=%~dp0..\build-pip.log"
set "TA_VENV_PY="
set "TA_CREATED=0"

if not exist "%TA_TARGET%\Scripts\python.exe" (
    echo       创建虚拟环境: %TA_TARGET%
    py -3.14 -m venv "%TA_TARGET%"
    if errorlevel 1 (
        echo [ERROR] py -3.14 -m venv 失败。当前可用解释器:
        py -0p
        endlocal
        exit /b 1
    )
    set "TA_CREATED=1"
) else (
    echo       已存在: %TA_TARGET%
)
set "TA_PY=%TA_TARGET%\Scripts\python.exe"

"%TA_PY%" -c "import sys; sys.exit(0 if sys.version_info[:2] == (3, 14) else 1)"
if errorlevel 1 (
    echo [ERROR] 该环境不是 Python 3.14。删除 %TA_TARGET% 后重跑可重建。
    endlocal
    exit /b 1
)

"%TA_PY%" -c "import %TA_IMPORT%" >nul 2>&1
if not errorlevel 1 (
    echo       依赖已就绪, 跳过下载。
    endlocal & set "TA_VENV_PY=%TA_PY%"
    exit /b 0
)

echo       下载依赖(首次需要联网), 日志: %TA_PIP_LOG%
"%TA_PY%" -m pip install --only-binary=:all: -r "%TA_REQ%" > "%TA_PIP_LOG%" 2>&1
if errorlevel 1 (
    echo [ERROR] 依赖安装失败, 末尾日志:
    powershell -NoProfile -Command "Get-Content -LiteralPath '%TA_PIP_LOG%' -Tail 8" 2>nul
    findstr /C:"Permission denied" "%TA_PIP_LOG%" >nul 2>&1
    if not errorlevel 1 (
        rem 半成品虚拟环境会骗过下次的"已存在"判断, 导致启动时才炸 ImportError。
        rem 只删本次刚建的那个, 用户自己准备的既有环境不动。
        if "%TA_CREATED%"=="1" (
            echo       清理本次创建的半成品环境: %TA_TARGET%
            rmdir /s /q "%TA_TARGET%"
        )
        endlocal
        exit /b 2
    )
    endlocal
    exit /b 1
)

endlocal & set "TA_VENV_PY=%TA_PY%"
exit /b 0
