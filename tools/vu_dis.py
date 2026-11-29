"""Disassembles VU1 microcode from a PS2X_VU1_SNAP snapshot (or a raw code file).

  python tools/vu_dis.py <snapshot.bin> [--start PC] [--count N] [--regs]

Snapshot layout (ps2_runtime.cpp): u32 startPC, top, itop; f32 vf[32][4]; i32 vi[16]; f32 acc[4], q, p, i;
16 KB code; 16 KB data. Prints upper/lower pairs with E/I/M/D/T bits; --regs prints VF/VI registers.
"""
import argparse
import struct

BC = "xyzw"


def dest(w):
    d = (w >> 21) & 0xF
    return "".join(c for c, b in zip("xyzw", (8, 4, 2, 1)) if d & b)


def upper(w):
    op = w & 0x3F
    ft, fs, fd = (w >> 16) & 31, (w >> 11) & 31, (w >> 6) & 31
    d = dest(w)
    bc = BC[op & 3]
    tab = {0: "add", 1: "sub", 2: "madd", 3: "msub", 4: "max", 5: "mini", 6: "mul"}
    if op < 0x1C:
        return f"{tab[op >> 2]}{bc}.{d} vf{fd}, vf{fs}, vf{ft}{bc}"
    named = {0x1C: ("mulq", "q"), 0x1D: ("maxi", "i"), 0x1E: ("muli", "i"), 0x1F: ("minii", "i"),
             0x20: ("addq", "q"), 0x21: ("maddq", "q"), 0x22: ("addi", "i"), 0x23: ("maddi", "i"),
             0x24: ("subq", "q"), 0x25: ("msubq", "q"), 0x26: ("subi", "i"), 0x27: ("msubi", "i")}
    if op in named:
        n, s = named[op]
        return f"{n}.{d} vf{fd}, vf{fs}, {s}"
    three = {0x28: "add", 0x29: "madd", 0x2A: "mul", 0x2B: "max", 0x2C: "sub", 0x2D: "msub", 0x2E: "opmsub",
             0x2F: "mini"}
    if op in three:
        return f"{three[op]}.{d} vf{fd}, vf{fs}, vf{ft}"
    if op >= 0x3C:
        sp = (w & 3) | ((w >> 4) & 0x7C)
        b = BC[sp & 3]
        acc = {0: "adda", 1: "suba", 2: "madda", 3: "msuba", 6: "mula"}
        if sp < 0x10 or 0x18 <= sp < 0x1C:
            return f"{acc[sp >> 2]}{b}.{d} acc, vf{fs}, vf{ft}{b}"
        if 0x10 <= sp < 0x14:
            return f"itof{[0, 4, 12, 15][sp & 3]}.{d} vf{ft}, vf{fs}"
        if 0x14 <= sp < 0x18:
            return f"ftoi{[0, 4, 12, 15][sp & 3]}.{d} vf{ft}, vf{fs}"
        n = {0x1C: f"mulaq.{d} acc, vf{fs}, q", 0x1D: f"abs.{d} vf{ft}, vf{fs}", 0x1E: f"mulai.{d} acc, vf{fs}, i",
             0x1F: f"clipw.xyz vf{fs}, vf{ft}w", 0x20: f"addaq.{d} acc, vf{fs}, q", 0x21: f"maddaq.{d} acc, vf{fs}, q",
             0x22: f"addai.{d} acc, vf{fs}, i", 0x23: f"maddai.{d} acc, vf{fs}, i", 0x24: f"subaq.{d} acc, vf{fs}, q",
             0x25: f"msubaq.{d} acc, vf{fs}, q", 0x26: f"subai.{d} acc, vf{fs}, i", 0x27: f"msubai.{d} acc, vf{fs}, i",
             0x28: f"adda.{d} acc, vf{fs}, vf{ft}", 0x29: f"madda.{d} acc, vf{fs}, vf{ft}",
             0x2A: f"mula.{d} acc, vf{fs}, vf{ft}", 0x2C: f"suba.{d} acc, vf{fs}, vf{ft}",
             0x2D: f"msuba.{d} acc, vf{fs}, vf{ft}", 0x2E: f"opmula.{d} acc, vf{fs}, vf{ft}", 0x2F: "nop", 0x30: "nop"}
        return n.get(sp, f"?upper sp={sp:#x}")
    return f"?upper {w:#010x}"


def imm11(w):
    v = w & 0x7FF
    return v - 0x800 if v & 0x400 else v


def lower(w, pc):
    if w in (0, 0x8000033C):
        return "nop"
    op = (w >> 25) & 0x7F
    it, is_, id_ = (w >> 16) & 31, (w >> 11) & 31, (w >> 6) & 31
    d = dest(w)
    tgt = lambda: f"{(pc + 8 + imm11(w) * 8):#06x}"
    simple = {0x00: f"lq.{d} vf{it}, {imm11(w)}(vi{is_})", 0x01: f"sq.{d} vf{is_}, {imm11(w)}(vi{it})",
              0x04: f"ilw.{d} vi{it}, {imm11(w)}(vi{is_})", 0x05: f"isw.{d} vi{it}, {imm11(w)}(vi{is_})",
              0x08: f"iaddiu vi{it}, vi{is_}, {(w & 0x7FF) | ((w >> 10) & 0x7800)}",
              0x09: f"isubiu vi{it}, vi{is_}, {(w & 0x7FF) | ((w >> 10) & 0x7800)}",
              0x10: f"fceq vi1, {w & 0xFFFFFF:#x}", 0x11: f"fcset {w & 0xFFFFFF:#x}",
              0x12: f"fcand vi1, {w & 0xFFFFFF:#x}", 0x13: f"fcor vi1, {w & 0xFFFFFF:#x}",
              0x14: f"fseq vi{it}", 0x15: "fsset", 0x16: f"fsand vi{it}, {((w >> 21) & 1) << 11 | (w & 0x7FF):#x}",
              0x17: f"fsor vi{it}", 0x18: f"fmeq vi{it}, vi{is_}", 0x1A: f"fmand vi{it}, vi{is_}",
              0x1B: f"fmor vi{it}, vi{is_}", 0x1C: f"fcget vi{it}"}
    if op in simple:
        return simple[op]
    br = {0x20: "b", 0x21: f"bal vi{it},", 0x24: f"jr vi{is_}", 0x25: f"jalr vi{it}, vi{is_}",
          0x28: f"ibeq vi{it}, vi{is_},", 0x29: f"ibne vi{it}, vi{is_},", 0x2C: f"ibltz vi{is_},",
          0x2D: f"ibgtz vi{is_},", 0x2E: f"iblez vi{is_},", 0x2F: f"ibgez vi{is_},"}
    if op in br:
        return br[op] if op in (0x24, 0x25) else f"{br[op]} {tgt()}"
    if op == 0x40:
        f = w & 0x3F
        if f < 0x3C:
            n = {0x30: "iadd", 0x31: "isub", 0x34: "iand", 0x35: "ior"}
            if f in n:
                return f"{n[f]} vi{id_}, vi{is_}, vi{it}"
            if f == 0x32:
                v = (w >> 6) & 31
                return f"iaddi vi{it}, vi{is_}, {v - 32 if v & 16 else v}"
            return f"?lower1 {w:#010x}"
        f2 = (w & 3) | ((w >> 4) & 0x7C)
        fsf, ftf = BC[(w >> 21) & 3], BC[(w >> 23) & 3]
        n = {0x30: f"move.{d} vf{it}, vf{is_}", 0x31: f"mr32.{d} vf{it}, vf{is_}",
             0x34: f"lqi.{d} vf{it}, (vi{is_}++)", 0x35: f"sqi.{d} vf{is_}, (vi{it}++)",
             0x36: f"lqd.{d} vf{it}, (--vi{is_})", 0x37: f"sqd.{d} vf{is_}, (--vi{it})",
             0x38: f"div q, vf{is_}{fsf}, vf{it}{ftf}", 0x39: f"sqrt q, vf{it}{ftf}",
             0x3A: f"rsqrt q, vf{is_}{fsf}, vf{it}{ftf}", 0x3B: "waitq", 0x3C: f"mtir vi{it}, vf{is_}{fsf}",
             0x3D: f"mfir.{d} vf{it}, vi{is_}", 0x3E: f"ilwr.{d} vi{it}, (vi{is_})", 0x3F: f"iswr.{d} vi{it}, (vi{is_})",
             0x40: f"rnext.{d} vf{it}, r", 0x41: f"rget.{d} vf{it}, r", 0x42: f"rinit r, vf{is_}{fsf}",
             0x43: f"rxor r, vf{is_}{fsf}", 0x64: f"mfp.{d} vf{it}, p", 0x68: f"xtop vi{it}", 0x69: f"xitop vi{it}",
             0x6C: f"xgkick vi{is_}", 0x70: f"esadd p, vf{is_}", 0x71: f"ersadd p, vf{is_}",
             0x72: f"eleng p, vf{is_}", 0x73: f"erleng p, vf{is_}", 0x74: f"eatanxy p, vf{is_}",
             0x75: f"eatanxz p, vf{is_}", 0x76: f"esum p, vf{is_}", 0x77: f"ersqrt p, vf{is_}{fsf}",
             0x78: f"esqrt p, vf{is_}{fsf}", 0x79: f"esin p, vf{is_}{fsf}", 0x7A: f"ercpr p, vf{is_}{fsf}",
             0x7B: "waitp", 0x7C: f"eatan p, vf{is_}{fsf}", 0x7D: f"eexp p, vf{is_}{fsf}"}
        return n.get(f2, f"?lower2 {f2:#x}")
    return f"?lower {w:#010x}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("snap")
    ap.add_argument("--start", type=lambda s: int(s, 0))
    ap.add_argument("--count", type=int, default=200)
    ap.add_argument("--regs", action="store_true")
    ap.add_argument("--data", help="qword range a:b (hex) of VU1 data to print as floats")
    ap.add_argument("--code", action="store_true", help="the file is a raw 16 KB code image (PS2X_VU1_PROGRAMS)")
    a = ap.parse_args()
    raw = open(a.snap, "rb").read()
    if a.code:
        raw = bytes(12 + 512 + 64 + 28) + raw + bytes(16384)
    start_pc, top, itop = struct.unpack_from("<3I", raw, 0)
    off = 12
    vf = [struct.unpack_from("<4f", raw, off + i * 16) for i in range(32)]
    off += 512
    vi = struct.unpack_from("<16i", raw, off)
    off += 64
    acc = struct.unpack_from("<4f", raw, off)
    q, p, i = struct.unpack_from("<3f", raw, off + 16)
    off += 28
    code = raw[off:off + 16384]
    data = raw[off + 16384:off + 32768]
    print(f"startPC={start_pc:#06x} top={top:#x} itop={itop:#x} q={q} p={p} i={i}")
    if a.regs:
        for n in range(32):
            print(f"vf{n:<2} " + " ".join(f"{v:12.5g}" for v in vf[n]))
        print("vi " + " ".join(f"{n}:{v & 0xFFFF:#x}" for n, v in enumerate(vi)))
        print("acc", acc)
    if a.data:
        s, e = (int(x, 16) for x in a.data.split(":"))
        for qw in range(s, e):
            fl = struct.unpack_from("<4f", data, qw * 16)
            ints = struct.unpack_from("<4I", data, qw * 16)
            print(f"{qw:#05x}: " + " ".join(f"{v:12.5g}" for v in fl) + "   " + " ".join(f"{v:08x}" for v in ints))
    pc = a.start if a.start is not None else start_pc
    for _ in range(a.count):
        lo, up = struct.unpack_from("<II", code, pc)
        flags = "".join(c for c, b in zip("IEMDT", (31, 30, 29, 28, 27)) if up >> b & 1)
        if up >> 31 & 1:
            low = f"loi {struct.unpack('<f', struct.pack('<I', lo))[0]:g}"
        else:
            low = lower(lo, pc)
        print(f"{pc:#06x} {flags:3} {upper(up & 0x07FFFFFF):40} {low}")
        pc += 8
        if pc >= 16384:
            break


if __name__ == "__main__":
    main()
