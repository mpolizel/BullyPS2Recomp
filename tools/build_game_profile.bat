@echo off
rem Igual ao build_game_nolto.bat, mas o link gera PDB (/DEBUG): nomes de funcao para o
rem profiler (tools/sample_profile.py) sem recompilar os objetos.
call "C:\Program Files\Microsoft Visual Studio\18\Insiders\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
cd /d "%~dp0..\PS2Recomp" || exit /b 1
cmake -S . -B out\build-nolto -DCMAKE_EXE_LINKER_FLAGS=/DEBUG || exit /b 1
start "" /b /low /wait cmake --build out\build-nolto --target ps2EntryRunner --parallel 8
exit /b %ERRORLEVEL%
