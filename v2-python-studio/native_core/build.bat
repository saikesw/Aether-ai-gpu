@echo off
setlocal
cd /d "%~dp0"
if not defined VCINSTALLDIR (
    if exist "D:\vs2019\VC\Auxiliary\Build\vcvars64.bat" call "D:\vs2019\VC\Auxiliary\Build\vcvars64.bat" >nul
)
if not defined VCINSTALLDIR (
    echo MSVC vcvars64.bat not found. Edit native_core\build.bat with your Visual Studio path.
    exit /b 1
)
if not exist build mkdir build
cl /nologo /std:c11 /O2 /W3 /LD aether_gpu_core.c /Fe:build\aether_gpu_core.dll /Fo:build\ /link gdi32.lib user32.lib /IMPLIB:build\aether_gpu_core.lib
if errorlevel 1 exit /b 1
copy /y build\aether_gpu_core.dll aether_gpu_core.dll >nul
echo Built native_core\aether_gpu_core.dll
endlocal
