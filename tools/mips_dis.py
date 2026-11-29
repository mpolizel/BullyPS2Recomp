"""Minimal MIPS (R3000/R5900 subset) disassembler for quick diagnostics.

  python tools/mips_dis.py <file> <file_offset_hex> <count> [vaddr_hex]

Covers the common integer ops; anything else prints as .word.
"""
import struct
import sys

R = ['zero', 'at', 'v0', 'v1', 'a0', 'a1', 'a2', 'a3', 't0', 't1', 't2', 't3', 't4', 't5', 't6', 't7',
     's0', 's1', 's2', 's3', 's4', 's5', 's6', 's7', 't8', 't9', 'k0', 'k1', 'gp', 'sp', 'fp', 'ra']
I_OPS = {8: 'addi', 9: 'addiu', 10: 'slti', 11: 'sltiu', 12: 'andi', 13: 'ori', 14: 'xori', 25: 'daddiu'}
MEM = {32: 'lb', 33: 'lh', 35: 'lw', 36: 'lbu', 37: 'lhu', 40: 'sb', 41: 'sh', 43: 'sw', 55: 'ld', 63: 'sd'}
BR = {4: 'beq', 5: 'bne', 6: 'blez', 7: 'bgtz', 20: 'beql', 21: 'bnel'}
SPECIAL = {0: 'sll', 2: 'srl', 3: 'sra', 8: 'jr', 9: 'jalr', 12: 'syscall', 16: 'mfhi', 18: 'mflo', 24: 'mult',
           25: 'multu', 26: 'div', 27: 'divu', 32: 'add', 33: 'addu', 34: 'sub', 35: 'subu', 36: 'and', 37: 'or',
           38: 'xor', 39: 'nor', 42: 'slt', 43: 'sltu', 45: 'daddu'}


def dis(w, pc):
    op, rs, rt, rd, sh, fn = w >> 26, (w >> 21) & 31, (w >> 16) & 31, (w >> 11) & 31, (w >> 6) & 31, w & 63
    imm = w & 0xFFFF
    simm = imm - 0x10000 if imm & 0x8000 else imm
    if w == 0:
        return 'nop'
    if op == 0 and fn in SPECIAL:
        n = SPECIAL[fn]
        if fn in (0, 2, 3):
            return f'{n} {R[rd]},{R[rt]},{sh}'
        if fn == 8:
            return f'jr {R[rs]}'
        if fn == 9:
            return f'jalr {R[rd]},{R[rs]}'
        if fn == 12:
            return 'syscall'
        if fn in (16, 18):
            return f'{n} {R[rd]}'
        if fn in (24, 25, 26, 27):
            return f'{n} {R[rs]},{R[rt]}'
        return f'{n} {R[rd]},{R[rs]},{R[rt]}'
    if op == 1:
        return f'{"bltz" if rt == 0 else "bgez" if rt == 1 else "regimm" + str(rt)} {R[rs]},{pc + 4 + simm * 4:#x}'
    if op in (2, 3):
        return f'{"j" if op == 2 else "jal"} {((pc + 4) & 0xF0000000) | ((w & 0x3FFFFFF) << 2):#x}'
    if op in BR:
        return f'{BR[op]} {R[rs]},{R[rt]},{pc + 4 + simm * 4:#x}'
    if op == 15:
        return f'lui {R[rt]},{imm:#x}'
    if op in I_OPS:
        return f'{I_OPS[op]} {R[rt]},{R[rs]},{simm if op in (8, 9, 10, 11, 25) else hex(imm)}'
    if op in MEM:
        return f'{MEM[op]} {R[rt]},{simm}({R[rs]})'
    return f'.word {w:08x}'


def main():
    d = open(sys.argv[1], 'rb').read()
    off, n = int(sys.argv[2], 16), int(sys.argv[3])
    va = int(sys.argv[4], 16) if len(sys.argv) > 4 else off
    for i in range(n):
        w = struct.unpack_from('<I', d, off + i * 4)[0]
        print(f'{va + i * 4:08x}: {w:08x}  {dis(w, va + i * 4)}')


if __name__ == '__main__':
    main()
