@echo off
setlocal
set "ROOT=%~dp0"
cd /d "%ROOT%"
if not exist build mkdir build
if defined VCTOOLS call "%VCTOOLS%" >nul
if not defined VCTOOLS call "D:\vs2019\VC\Auxiliary\Build\vcvars64.bat" >nul
if errorlevel 1 (
  echo vcvars64.bat failed. Set VCTOOLS to your Visual Studio vcvars64.bat path.
  exit /b 1
)
echo [1/4] aether_hook_stub.dll
cl /nologo /std:c11 /utf-8 /O2 /W3 /D_CRT_SECURE_NO_WARNINGS /DAETHER_HOOK_EXPORTS /LD src\aether_hook_stub.c /Fe:build\aether_hook_stub.dll /Fo:build\ /link user32.lib /IMPLIB:build\aether_hook_stub.lib
if errorlevel 1 exit /b 2
echo [2/4] aether_3d_app.exe
cl /nologo /std:c11 /utf-8 /O2 /W3 /D_CRT_SECURE_NO_WARNINGS /Fe:build\aether_3d_app.exe /Fo:build\ src\aether_3d_app.c src\aeth_program.c /link build\aether_hook_stub.lib user32.lib
if errorlevel 1 exit /b 3
echo [3/4] aether_c_gpu.exe
cl /nologo /std:c11 /utf-8 /O2 /W3 /D_CRT_SECURE_NO_WARNINGS /DUNICODE /D_UNICODE /Fe:build\aether_c_gpu.exe /Fo:build\ ^
 src\main.c src\aether_gpu_core.c src\aether_pipeline.c src\aeth_cache.c src\aeth_program.c src\aeth_ai.c src\aeth_selftest.c ^
 src\win32_ui.c src\overlay.c src\pipe_server.c ^
 /link winhttp.lib crypt32.lib gdi32.lib user32.lib advapi32.lib shell32.lib
if errorlevel 1 exit /b 4
copy /y build\aether_hook_stub.dll aether_hook_stub.dll >nul
copy /y build\aether_hook_stub.lib aether_hook_stub.lib >nul
copy /y build\aether_3d_app.exe aether_3d_app.exe >nul
copy /y build\aether_c_gpu.exe aether_c_gpu.exe >nul
echo [4/4] Build complete: aether_c_gpu.exe, aether_3d_app.exe, aether_hook_stub.dll
exit /b 0
