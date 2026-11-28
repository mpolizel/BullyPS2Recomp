"""Lista enderecos do ELF principal que precisam ser funcao e que o Ghidra nao achou sozinho.

  python tools/gen_extra_entries.py > tools/ghidra/bully_extra_entries.txt

Fontes:
- alvos de J/JAL dos overlays OLF para o ELF principal (ex.: setlocale@0x107DB8, que o
  ELF nunca chama, so os overlays);
- enderecos de funcoes de biblioteca reconhecidas pelo ps2_analyzer (stubs e entry_points);
- ponteiros guardados nas areas de DADOS que apontam para codigo fora de qualquer funcao do
  mapa atual (recomp/functions.csv): funcoes so alcancadas por ponteiro (vtables, callbacks,
  thunks como 0x00100310). Alvos no MEIO de funcoes (casos de switch) ficam de fora.
Lidos pelo tools/ghidra/BullyFixCodeRanges.java.
"""
import bisect
import csv
import os
import re
import struct

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CODE = [(0x100000, 0x53E7F8), (0x5CA700, 0x5D29A8)]
DATA = [(0x53E7F8, 0x5CA700), (0x5D29A8, 0x5E4800)]


def in_code(a):
    return a % 4 == 0 and any(lo <= a < hi for lo, hi in CODE)


def main():
    out = {}
    olf = os.path.join(ROOT, "game", "OLF")
    for f in sorted(os.listdir(olf)):
        d = open(os.path.join(olf, f), "rb").read()
        tsz = struct.unpack_from("<I", d, 12)[0]
        for o in range(0x40, 0x40 + tsz, 4):
            w = struct.unpack_from("<I", d, o)[0]
            if w >> 26 in (2, 3):
                t = (w & 0x3FFFFFF) << 2
                if in_code(t):
                    out.setdefault(t, f"overlay {f}")
    toml = os.path.join(ROOT, "recomp", "analyzer", "analyzer.toml")
    if os.path.exists(toml):
        for name, addr in re.findall(r'"([^"@]+)@0x([0-9A-Fa-f]+)"', open(toml).read()):
            a = int(addr, 16)
            if in_code(a):
                out[a] = name
    # ponteiros em dados -> codigo, so os que caem fora de qualquer funcao conhecida
    elf = open(os.path.join(ROOT, "game", "SLUS_212.69"), "rb").read()
    phoff = struct.unpack_from("<I", elf, 28)[0]
    _, off, va = struct.unpack_from("<3I", elf, phoff)
    rd = lambda a: struct.unpack_from("<I", elf, off + a - va)[0]
    fcsv = os.path.join(ROOT, "recomp", "functions.csv")
    if os.path.exists(fcsv):
        rows = list(csv.DictReader(open(fcsv)))
        starts = {int(r["Start"], 16) for r in rows}
        funcs = sorted((int(r["Start"], 16), int(r["End"], 16)) for r in rows
                       if not r["Name"].startswith(("entry_", "caseD", "LAB_")))
        fs = [f[0] for f in funcs]

        def inside(a):
            i = bisect.bisect_right(fs, a) - 1
            return i >= 0 and funcs[i][0] < a < funcs[i][1]

        for lo, hi in DATA:
            for a in range(lo, hi, 4):
                t = rd(a)
                if in_code(t) and t != CODE[0][0] and t not in starts and not inside(t) and rd(t) != 0:
                    out.setdefault(t, "data-pointer")
    for a in sorted(out):
        print(f"0x{a:08X} {out[a]}")


if __name__ == "__main__":
    main()
