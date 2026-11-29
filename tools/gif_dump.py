"""Parses PATH1 packets written by PS2X_XGKICK_DUMP and prints a summary of what VU1 sends to the GS.

  python tools/gif_dump.py <dump.bin> [--packets N] [--verbose]

For each packet: GIF tags (NLOOP, FLG, PRIM, REGS) and the range of the XYZ2/XYZ3 vertices (pixels, after the
/16 fixed-point). Vertices far outside the 4096x4096 GS window or huge per-triangle spans point at VU1 math.
"""
import argparse
import struct

REG_NAMES = {0: "PRIM", 1: "RGBAQ", 2: "ST", 3: "UV", 4: "XYZF2", 5: "XYZ2", 6: "TEX0_1", 7: "TEX0_2",
             8: "CLAMP_1", 9: "CLAMP_2", 10: "FOG", 12: "XYZF3", 13: "XYZ3", 14: "A+D", 15: "NOP"}


def packets(path):
    data = open(path, "rb").read()
    pos = 0
    while pos + 4 <= len(data):
        size = struct.unpack_from("<I", data, pos)[0]
        pos += 4
        yield data[pos:pos + size]
        pos += size


def parse(pkt, verbose):
    off = 0
    out = []
    while off + 16 <= len(pkt):
        lo, hi = struct.unpack_from("<QQ", pkt, off)
        off += 16
        nloop = lo & 0x7FFF
        eop = (lo >> 15) & 1
        pre = (lo >> 46) & 1
        prim = (lo >> 47) & 0x7FF
        flg = (lo >> 58) & 3
        nreg = (lo >> 60) & 0xF or 16
        regs = [(hi >> (4 * i)) & 0xF for i in range(nreg)]
        xs, ys, kicks, adcs = [], [], 0, 0
        if flg == 0:
            for _ in range(nloop):
                for r in regs:
                    if off + 16 > len(pkt):
                        break
                    a, b = struct.unpack_from("<QQ", pkt, off)
                    off += 16
                    if r in (4, 5, 12, 13):
                        x = (a & 0xFFFF) / 16.0
                        y = ((a >> 32) & 0xFFFF) / 16.0
                        adc = (b >> 47) & 1 if r in (4, 5) else 1
                        xs.append(x)
                        ys.append(y)
                        adcs += adc
                        kicks += 1 - adc
        elif flg == 1:
            off += ((nloop * nreg + 1) & ~1) * 8
        else:
            off += nloop * 16
        desc = (f"  tag nloop={nloop} flg={flg} eop={eop} pre={pre} prim={prim:#05x}(type {prim & 7}) "
                f"regs={','.join(REG_NAMES.get(r, hex(r)) for r in regs)}")
        if xs:
            desc += (f"  verts={len(xs)} kick={kicks} adc={adcs} x=[{min(xs):.1f},{max(xs):.1f}] "
                     f"y=[{min(ys):.1f},{max(ys):.1f}]")
            if verbose:
                desc += "\n    " + " ".join(f"({x:.0f},{y:.0f})" for x, y in list(zip(xs, ys))[:24])
        out.append(desc)
        if eop:
            break
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dump")
    ap.add_argument("--packets", type=int, default=20)
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    for i, pkt in enumerate(packets(a.dump)):
        if i >= a.packets:
            break
        print(f"packet {i}: {len(pkt)} bytes")
        for line in parse(pkt, a.verbose):
            print(line)


if __name__ == "__main__":
    main()
