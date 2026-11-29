"""Decodes the texture of each distinct draw state in a PS2X_GIF_DUMP at the moment it is drawn.

  python tools/gs_draw_textures.py <gif.bin> <out_dir> [--max-packets N] [--box x0,y0,x1,y1]

Replays uploads with tools/gs_vram_model.py, and for every new TEX0 seen on a textured vertex writes
<out_dir>/<n>_<tex0>.png (4x upscaled) plus index.txt with the screen box of the draws that used it. --box keeps
only textures whose draws overlap that GS-coordinate rectangle (e.g. the middle of the screen).
"""
import argparse
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gs_vram_model as m  # noqa: E402


def decode(vram, tex0, scale=4):
    tbp, tbw, psm = tex0 & 0x3FFF, (tex0 >> 14) & 0x3F, (tex0 >> 20) & 0x3F
    tw, th = 1 << ((tex0 >> 26) & 0xF), 1 << ((tex0 >> 30) & 0xF)
    tw, th = min(tw, 512), min(th, 512)
    cbp = (tex0 >> 37) & 0x3FFF
    if psm not in (0x13, 0x14, 0x00):
        return None
    clut = []
    if psm in (0x13, 0x14):
        for e in range(256 if psm == 0x13 else 16):
            s = (e & ~0x18) | ((e & 8) << 1) | ((e & 0x10) >> 1)
            ad = m.a32(cbp, 1, s & 15, s >> 4) & ((4 << 20) - 1)
            clut.append(bytes(vram[ad:ad + 4]))
    px = bytearray()
    for y in range(th):
        for x in range(tw):
            if psm == 0x13:
                c = clut[vram[m.a8(tbp, tbw, x, y) & ((4 << 20) - 1)]]
            elif psm == 0x14:
                na = m.a4(tbp, tbw, x, y) & ((8 << 20) - 1)
                c = clut[(vram[na >> 1] >> ((na & 1) * 4)) & 0xF]
            else:
                ad = m.a32(tbp, tbw, x, y) & ((4 << 20) - 1)
                c = bytes(vram[ad:ad + 4])
            px += bytes([c[0], c[1], c[2], 255])
    big = bytearray()
    for y in range(th * scale):
        row = px[(y // scale) * tw * 4:(y // scale + 1) * tw * 4]
        for x in range(tw * scale):
            big += row[(x // scale) * 4:(x // scale) * 4 + 4]
    return tw * scale, th * scale, big


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dump")
    ap.add_argument("out")
    ap.add_argument("--max-packets", type=int, default=100000)
    ap.add_argument("--box", default="")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    box = [float(v) for v in a.box.split(",")] if a.box else None
    vram = bytearray(4 << 20)
    regs = {}
    xfer = None
    prim = 0
    seen = {}
    order = []
    for n, pkt in enumerate(m.packets(a.dump)):
        if n >= a.max_packets:
            break
        off = 0
        while off + 16 <= len(pkt):
            lo, hi = struct.unpack_from("<QQ", pkt, off)
            off += 16
            nloop, flg, nreg = lo & 0x7FFF, (lo >> 58) & 3, (lo >> 60) & 0xF or 16
            rl = [(hi >> (4 * i)) & 0xF for i in range(nreg)]
            if (lo >> 46) & 1:
                prim = (lo >> 47) & 0x7FF
            if flg == 0:
                for _ in range(nloop):
                    for r in rl:
                        v, b = struct.unpack_from("<QQ", pkt, off)
                        off += 16
                        if r == 0xE:
                            regs[b & 0xFF] = v
                            if (b & 0xFF) == 0:
                                prim = v & 0x7FF
                            if (b & 0xFF) == 0x53 and (v & 3) == 0:
                                bb, pos, rg = regs.get(0x50, 0), regs.get(0x51, 0), regs.get(0x52, 0)
                                xfer = dict(dbp=(bb >> 32) & 0x3FFF, dbw=(bb >> 48) & 0x3F, dpsm=(bb >> 56) & 0x3F,
                                            dx=(pos >> 32) & 0x7FF, dy=(pos >> 48) & 0x7FF, w=rg & 0xFFF,
                                            h=(rg >> 32) & 0xFFF, i=0)
                        elif r == 0:
                            prim = v & 0x7FF
                        elif r in (4, 5) and (prim >> 4) & 1:
                            ctx = (prim >> 9) & 1
                            tex0 = regs.get(0x06 + ctx, 0)
                            x, y = (v & 0xFFFF) / 16.0, ((v >> 32) & 0xFFFF) / 16.0
                            if tex0 not in seen:
                                seen[tex0] = {"box": [x, y, x, y], "img": decode(vram, tex0), "n": len(order)}
                                order.append(tex0)
                            bx = seen[tex0]["box"]
                            bx[0], bx[1], bx[2], bx[3] = min(bx[0], x), min(bx[1], y), max(bx[2], x), max(bx[3], y)
            elif flg == 1:
                off += ((nloop * nreg + 1) & ~1) * 8
            else:
                data = pkt[off:off + nloop * 16]
                off += nloop * 16
                if xfer:
                    bpp = {0: 4, 2: 2}.get(xfer["dpsm"])
                    if not bpp:
                        continue
                    for k in range(0, len(data) - bpp + 1, bpp):
                        i = xfer["i"]
                        if i >= xfer["w"] * xfer["h"]:
                            break
                        xx, yy = xfer["dx"] + i % xfer["w"], xfer["dy"] + i // xfer["w"]
                        ad = (m.a32 if bpp == 4 else m.a16)(xfer["dbp"], xfer["dbw"], xx, yy) & ((4 << 20) - 1)
                        vram[ad:ad + bpp] = data[k:k + bpp]
                        xfer["i"] = i + 1
    with open(os.path.join(a.out, "index.txt"), "w") as idx:
        for t in order:
            e = seen[t]
            bx = e["box"]
            if box and (bx[2] < box[0] or bx[0] > box[2] or bx[3] < box[1] or bx[1] > box[3]):
                continue
            name = "%03d_%016x.png" % (e["n"], t)
            if e["img"]:
                m.png(os.path.join(a.out, name), *e["img"])
            idx.write("%s psm=%#x box=(%.0f,%.0f)-(%.0f,%.0f)\n" % (name, (t >> 20) & 0x3F, *bx))
    print(open(os.path.join(a.out, "index.txt")).read())


if __name__ == "__main__":
    main()
