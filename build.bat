@echo off
setlocal
chcp 65001 >nul
rem 与 CI 对齐: Windows 默认代码页不是 UTF-8, 不钉住时 Python 往 stdout 写中文会抛
rem UnicodeEncodeError。PYTHONUTF8 同时决定 open() 的默认编码。
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
cd /d "%~dp0"
set "BUILD_LOG=%~dp0build.log"
echo ===== %DATE% %TIME% ===== > "%BUILD_LOG%"

rem 构建环境与源码环境分开, 不是洁癖:
rem requirements.lock.txt 把 PyQt5_sip 钉在 12.19.0, 而源码用的 requirements.txt
rem 要求 >=12.20.1(为了 3.15 有预编译 wheel)。装进同一个环境会互相覆盖。
rem 想换位置(例如项目盘被安全软件限制): 设置 TA_BUILD_ENV=<目录> 再双击。
if defined TA_BUILD_ENV (
    set "BUILD_ENV=%TA_BUILD_ENV%"
) else (
    set "BUILD_ENV=%~dp0.venv-build"
)
set "BUILD_REQ=%~dp0requirements-build.lock.txt"
set "BUILD_IMPORTS=PyInstaller, PyQt5, requests, win32api, deep_translator, openpyxl"

echo [1/4] 准备构建环境并安装 requirements-build.lock.txt
set "ALT_ENV="
call scripts\venv_setup.bat "%BUILD_ENV%" "%BUILD_REQ%" "%BUILD_LOG%" "%BUILD_IMPORTS%"
rem 用单行 if 先记下备用目录: 在同一个括号块里 set 之后立刻用 %var% 会拿到旧值
rem (整块在解析时展开), 这是批处理最容易踩的坑, 所以把判断和赋值拆到行外。
if errorlevel 2 set "ALT_ENV=%TEMP%\TranslateAssistant\build-env"
if defined ALT_ENV (
    echo [WARN] 该项目目录内写文件被安全软件拦截, 典型表现是 PyQt5 的
    echo        d3dcompiler_47.dll 报 Permission denied。这与依赖版本无关。
    echo        改用 %ALT_ENV% 重试
    call scripts\venv_setup.bat "%ALT_ENV%" "%BUILD_REQ%" "%BUILD_LOG%" "%BUILD_IMPORTS%"
)
if errorlevel 1 goto fail
set "BUILD_PY=%TA_VENV_PY%"
"%BUILD_PY%" -V
"%BUILD_PY%" -V>> "%BUILD_LOG%" 2>&1
echo       构建解释器: %BUILD_PY%

echo [2/4] 检查发布配置与回归测试
"%BUILD_PY%" scripts\check_release.py
if errorlevel 1 goto fail
"%BUILD_PY%" -m unittest discover -s tests -t .>> "%BUILD_LOG%" 2>&1
if errorlevel 1 (
    echo [ERROR] 回归测试未通过, 详情见 build.log
    goto fail
)

echo [3/4] 用 TranslateAssistant.spec 打包
"%BUILD_PY%" -m PyInstaller --clean --noconfirm TranslateAssistant.spec>> "%BUILD_LOG%" 2>&1
if errorlevel 1 (
    echo [ERROR] PyInstaller 打包失败, 详情见 build.log
    goto fail
)
if not exist "%~dp0dist\TranslateAssistant.exe" (
    echo [ERROR] 打包流程结束但没有生成 dist\TranslateAssistant.exe
    goto fail
)

echo [4/4] 校验产物
powershell -NoProfile -Command "Get-Item -LiteralPath '%~dp0dist\TranslateAssistant.exe' | Select-Object FullName,@{n='MB';e={[math]::Round($_.Length/1MB,1)}},LastWriteTime | Format-List"
echo Credentials are supplied at runtime through environment variables.
exit /b 0

:fail
echo.
echo [ERROR] 打包中止。完整日志: %BUILD_LOG%
echo         依赖下载日志: build-pip.log
echo         常见原因: 没有 Python 3.14 x64 / 首次下载依赖时网络不通 / 安全软件拦截写 DLL / 回归测试红
pause
exit /b 1
