@echo off
rem Importa o SLUS_212.69 no Ghidra (R5900), analisa e exporta recomp\config.toml + recomp\functions.csv
set GHIDRA=C:\Users\mpoli\Downloads\ghidra_12.1.2_PUBLIC_20260605\ghidra_12.1.2_PUBLIC
rem Ghidra rejeita caminhos com "..", entao resolve a raiz do projeto para absoluto
for %%I in ("%~dp0..") do set ROOT=%%~fI
call "%GHIDRA%\support\analyzeHeadless.bat" "%ROOT%\ghidra_proj" Bully ^
  -import "%ROOT%\game\SLUS_212.69" -overwrite ^
  -processor "r5900:LE:32:default" ^
  -scriptPath "%ROOT%\PS2Recomp\ps2xRecomp\tools\ghidra;%ROOT%\tools\ghidra" ^
  -propertiesPath "%ROOT%\tools\ghidra" ^
  -postScript BullyFixCodeRanges.java -postScript ExportPS2Functions.java < nul
