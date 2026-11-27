@echo off
rem Aplica BullyFixCodeRanges + ExportPS2Functions no programa ja analisado (sem reimportar)
set GHIDRA=C:\Users\mpoli\Downloads\ghidra_12.1.2_PUBLIC_20260605\ghidra_12.1.2_PUBLIC
for %%I in ("%~dp0..") do set ROOT=%%~fI
call "%GHIDRA%\support\analyzeHeadless.bat" "%ROOT%\ghidra_proj" Bully ^
  -process SLUS_212.69 -noanalysis ^
  -scriptPath "%ROOT%\PS2Recomp\ps2xRecomp\tools\ghidra;%ROOT%\tools\ghidra" ^
  -propertiesPath "%ROOT%\tools\ghidra" ^
  -postScript BullyFixCodeRanges.java -postScript ExportPS2Functions.java < nul
