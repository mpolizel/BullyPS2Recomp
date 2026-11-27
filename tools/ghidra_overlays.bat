@echo off
rem Importa cada overlay (recomp\overlays\elf\*.elf, gerados por tools\olf_to_elf.py) no Ghidra (R5900),
rem analisa e exporta recomp\overlays\<NOME>\config.toml + functions.csv. So para desenvolvimento:
rem o usuario final recebe os configs prontos no repositorio.
setlocal enabledelayedexpansion
set GHIDRA=C:\Users\mpoli\Downloads\ghidra_12.1.2_PUBLIC_20260605\ghidra_12.1.2_PUBLIC
for %%I in ("%~dp0..") do set ROOT=%%~fI
for %%F in ("%ROOT%\recomp\overlays\elf\*.elf") do (
  set NAME=%%~nF
  if not exist "%ROOT%\recomp\overlays\!NAME!" mkdir "%ROOT%\recomp\overlays\!NAME!"
  echo === !NAME!
  call "%GHIDRA%\support\analyzeHeadless.bat" "%ROOT%\ghidra_proj" BullyOverlays ^
    -import "%%~fF" -overwrite ^
    -processor "r5900:LE:32:default" ^
    -scriptPath "%ROOT%\PS2Recomp\ps2xRecomp\tools\ghidra" ^
    -postScript ExportPS2Functions.java "%ROOT%\recomp\overlays\!NAME!\config.toml" "%ROOT%\recomp\overlays\!NAME!\functions.csv" < nul
)
