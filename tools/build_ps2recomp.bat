@echo off
rem Compila o PS2Recomp (submodulo) com MSVC x64 + Ninja do Visual Studio 18 (Release).
rem Requer o patch local de ps2xRuntime/gs (__attribute__ -> macros PS2_GS_*), ver docs/NOTES.md
call "C:\Program Files\Microsoft Visual Studio\18\Insiders\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
cd /d "%~dp0..\PS2Recomp" || exit /b 1
cmake -S . -B out\build -G Ninja -DCMAKE_BUILD_TYPE=Release || exit /b 1
rem Argumento opcional: alvo (ex.: ps2_recomp). O ps2xStudio nao compila com o ImGuiFileDialog atual.
if "%~1"=="" (cmake --build out\build --parallel || exit /b 1) else (cmake --build out\build --parallel --target %1 || exit /b 1)
