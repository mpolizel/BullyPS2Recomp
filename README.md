# BullyPS2Recomp

Static recompilation of **Bully** (PlayStation 2, NTSC-U, SLUS-212.69) into a native Windows program, built on
[PS2Recomp](https://github.com/ran-j/PS2Recomp) with [paraLLEl-GS](https://github.com/Arntzen-Software/parallel-gs)
for graphics.

Recompilação estática do **Bully** de PS2 para um programa nativo de Windows. *Notas de desenvolvimento em
português em [docs/NOTES.md](docs/NOTES.md).*

> **No game files are included.** This repository holds only tools, configuration and patches. You need your own
> copy of the game (Bully USA, SLUS-212.69, v1.02); the recompiled code is generated locally from it and must not be
> redistributed.

## Status — 0.0.1-rc (release candidate)

- Boots from the ISO into a PS2-style shell (browser, system configuration, controls), plays the intro, the
  cutscenes and the open-world gameplay at full speed (60 vblanks/s) on a modern desktop CPU.
- Graphics on the GPU through paraLLEl-GS: real 16x supersampling with 2560x1792 output ("4x"), area-averaged to
  the window, FXAA and FSR 1 RCAS sharpening, native 16:9 widescreen.
- VU1 recompiled to C++ (PCSX2 microVU-style fast mode; `PS2X_VU1_EXACT=1` for the exact one).
- Options menu (F2): resolution, aspect, upscale/sharpness, anti-aliasing, background blur (depth of field, off by
  default), 60 FPS game patch (experimental, off: the game slows down), volume, controls.
- Known issues: the 60 FPS patch is not sustainable yet; some loading screens hit an unmapped address the runtime
  now tolerates; the game's memory layout differs from PCSX2 (PCSX2 RAM cheats do not apply). See docs/NOTES.md.

## Requirements

- Windows 10/11 x64, a Vulkan 1.3 GPU (tested on an RTX 5070), a fast multi-core CPU.
- Visual Studio 18 (2026) with the C++ workload (MSVC x64 + Ninja), Python 3, Git.
- Ghidra 12.1.2 with the *ghidra-emotionengine-reloaded* extension (function export).
- A `glslangValidator` (any recent one; used once to rebuild one paraLLEl-GS shader).
- Your own dump of Bully (USA) as an ISO.

## Building (outline)

1. Clone with the submodule: `git clone --recursive https://github.com/mpolizel/BullyPS2Recomp`
2. Apply the local runtime/recompiler changes: `git -C PS2Recomp apply ../patches/ps2recomp-local.patch`
3. paraLLEl-GS, outside this repository: clone it (tested at `cc6184a`), apply
   `patches/parallel-gs-quad-scanout.patch`, then `python tools/pgs_inject_sample_circuit.py` (set `PGS_DIR` and
   `GLSLANG` if your paths differ).
4. Put the game's main ELF in `game/SLUS_212.69` (and its `OLF` overlays in `game/OLF`), then follow the pipeline in
   [docs/NOTES.md](docs/NOTES.md) ("Ordem do pipeline"): Ghidra export, analyzer, `ps2_recomp recomp/config.toml`,
   `tools/stage_output.py`, overlays, `python tools/vu1_recomp.py` for the VU1 microcode images.
5. Build: `tools\build_game_nolto.bat` (configure once with `-DPS2X_PARALLEL_GS_DIR=<paraLLEl-GS checkout>`).
6. Run `ps2EntryRunner.exe` and pick the ISO in the browser, or pass the ELF and ISO on the command line.

The paths in `recomp/config.toml` and the tool scripts are the author's; adjust them to your machine.

## License

MIT for the code in this repository (see LICENSE). PS2Recomp and paraLLEl-GS keep their own licenses. Bully is a
trademark of Take-Two Interactive / Rockstar Games; this project is not affiliated with them.
