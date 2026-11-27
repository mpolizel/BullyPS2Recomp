@echo off
rem Build do jogo SEM LTO (o que o usuario final vai usar): /GL e /LTCG desligados.
rem Roda com prioridade OCIOSA (idle) e com poucos jobs: com 16 cl.exe a 100% (mesmo em
rem BelowNormal) + Defender escaneando os arquivos gerados, o Windows ficou sem resposta.
rem   set BUILD_JOBS=N   forca o numero de jobs (padrao: metade das threads, no maximo 8)
call "C:\Program Files\Microsoft Visual Studio\18\Insiders\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
cd /d "%~dp0..\PS2Recomp" || exit /b 1
if defined BUILD_JOBS (set JOBS=%BUILD_JOBS%) else (set /a JOBS=%NUMBER_OF_PROCESSORS%/2)
if %JOBS% GTR 8 if not defined BUILD_JOBS set JOBS=8
if %JOBS% LSS 1 set JOBS=1
echo build jobs=%JOBS% prioridade=idle
rem Configura so na primeira vez: com ~100 mil fontes o configure+generate leva ~8 min, e o
rem Ninja ja reconfigura sozinho quando um CMakeLists ou o glob de fontes muda.
if not exist out\build-nolto\build.ninja (
  cmake -S . -B out\build-nolto -G Ninja -DCMAKE_BUILD_TYPE=Release -DPS2X_ENABLE_LTO=OFF || exit /b 1
)
start "" /b /low /wait cmake --build out\build-nolto --target ps2EntryRunner --parallel %JOBS%
exit /b %ERRORLEVEL%
