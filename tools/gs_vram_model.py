"""Offline GS local-memory model: replays the uploads of a PS2X_GIF_DUMP and decodes a texture to PNG.

  python tools/gs_vram_model.py <gif.bin> --tex0 <hex> [--upto-line N] [--out tex.png]

Uses the same swizzle tables as PS2Recomp/ps2xRuntime/include/runtime/gs/ps2_gs_*.h (parsed from the headers),
so it checks the upload/CLUT/sampling logic around them, not the tables. Supports CT32/CT16 uploads and
T8/T4 textures with CT32 CSM1 palettes (what Bully uses).
"""
import argparse
import os
import re
import struct
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HDR = os.path.join(ROOT, "PS2Recomp", "ps2xRuntime", "include", "runtime", "gs")


def table(header, name):
    text = open(os.path.join(HDR, header)).read()
    m = re.search(name + r"\s*\[[^\]]*\]\s*\[[^\]]*\]\s*=\s*\{(.*?)\};", text, re.S)
    rows = re.findall(r"\{([^{}]*)\}", m.group(1))
    return [[int(v) for v in r.replace(" ", "").split(",") if v] for r in rows]


BT32, CT32 = table("ps2_gs_psmct32.h", "blockTable32"), table("ps2_gs_psmct32.h", "columnTable32")
BT16, CT16 = table("ps2_gs_psmct16.h", "blockTable16"), table("ps2_gs_psmct16.h", "columnTable16")
BT8, CT8 = table("ps2_gs_psmt8.h", "blockTable8"), table("ps2_gs_psmt8.h", "columnTable8")
BT4, CT4 = table("ps2_gs_psmt4.h", "blockTable4"), table("ps2_gs_psmt4.h", "columnTable4")


def a32(bp, w, x, y):
    w = w or 1
    page = (bp >> 5) + (y >> 5) * w + (x >> 6)
    blk = (bp & 31) + BT32[(y >> 3) & 3][(x >> 3) & 7]
    return (page << 13) + ((blk >> 5) << 13) + (blk & 31) * 256 + CT32[y & 7][x & 7] * 4


def a16(bp, w, x, y):
    w = w or 1
    page = (bp >> 5) + (y >> 6) * w + (x >> 6)
    blk = (bp & 31) + BT16[(y >> 3) & 7][(x >> 4) & 3]
    return (page << 13) + ((blk >> 5) << 13) + (blk & 31) * 256 + ((y >> 1) & 3) * 64 + CT16[y & 1][x & 15] * 2


def a8(bp, w, x, y):
    ppr = (w >> 1) or 1
    page = (bp >> 5) + (y >> 6) * ppr + (x >> 7)
    blk = (bp & 31) + BT8[(y >> 4) & 3][(x >> 4) & 7]
    return (page << 13) + ((blk >> 5) << 13) + (blk & 31) * 256 + CT8[y & 15][x & 15]


def a4(bp, w, x, y):  # nibble address
    ppr = (w >> 1) or 1
    page = (bp >> 5) + (y >> 7) * ppr + (x >> 7)
    blk = (bp & 31) + BT4[(y >> 4) & 7][(x >> 5) & 3]
    return (page << 14) + ((blk >> 5) << 14) + (blk & 31) * 512 + CT4[y & 15][x & 31]


def packets(path):
    data = open(path, "rb").read()
    pos = 0
    while pos + 4 <= len(data):
        size = struct.unpack_from("<I", data, pos)[0]
        pos += 4
        yield data[pos:pos + size]
        pos += size


def png(path, w, h, rgba):
    raw = b"".join(b"\0" + bytes(rgba[y * w * 4:(y + 1) * w * 4]) for y in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    open(path, "wb").write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) +
                           chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dump")
    ap.add_argument("--tex0", required=True, help="TEX0 value (hex) of the draw to decode")
    ap.add_argument("--max-packets", type=int, default=3000)
    ap.add_argument("--out", default="tex.png")
    a = ap.parse_args()
    vram = bytearray(4 << 20)
    regs = {}
    xfer = None
    tex0 = int(a.tex0, 16)
    tbp, tbw, psm = tex0 & 0x3FFF, (tex0 >> 14) & 0x3F, (tex0 >> 20) & 0x3F
    for n, pkt in enumerate(packets(a.dump)):
        if n >= a.max_packets:
            break
        off = 0
        while off + 16 <= len(pkt):
            lo, hi = struct.unpack_from("<QQ", pkt, off)
            off += 16
            nloop, flg, nreg = lo & 0x7FFF, (lo >> 58) & 3, (lo >> 60) & 0xF or 16
            regl = [(hi >> (4 * i)) & 0xF for i in range(nreg)]
            if flg == 0:
                for _ in range(nloop):
                    for r in regl:
                        v, b = struct.unpack_from("<QQ", pkt, off)
                        off += 16
                        if r == 0xE:
                            regs[b & 0xFF] = v
                            if (b & 0xFF) == 0x53 and (v & 3) == 0:
                                bb, pos, rg = regs.get(0x50, 0), regs.get(0x51, 0), regs.get(0x52, 0)
                                xfer = {"dbp": (bb >> 32) & 0x3FFF, "dbw": (bb >> 48) & 0x3F, "dpsm": (bb >> 56) & 0x3F,
                                        "dx": (pos >> 32) & 0x7FF, "dy": (pos >> 48) & 0x7FF, "w": rg & 0xFFF,
                                        "h": (rg >> 32) & 0xFFF, "i": 0}
            elif flg == 1:
                off += ((nloop * nreg + 1) & ~1) * 8
            else:
                data = pkt[off:off + nloop * 16]
                off += nloop * 16
                if xfer:
                    bpp = {0: 4, 2: 2}.get(xfer["dpsm"])
                    if bpp:
                        for k in range(0, len(data) - bpp + 1, bpp):
                            i = xfer["i"]
                            if i >= xfer["w"] * xfer["h"]:
                                break
                            x, y = xfer["dx"] + i % xfer["w"], xfer["dy"] + i // xfer["w"]
                            ad = (a32 if bpp == 4 else a16)(xfer["dbp"], xfer["dbw"], x, y) & ((4 << 20) - 1)
                            vram[ad:ad + bpp] = data[k:k + bpp]
                            xfer["i"] = i + 1
    # decode the texture
    tw, th = 1 << ((tex0 >> 26) & 0xF), 1 << ((tex0 >> 30) & 0xF)
    cbp, csa = (tex0 >> 37) & 0x3FFF, (tex0 >> 56) & 0x1F
    n = 256 if psm == 0x13 else 16
    clut = []
    for e in range(n):
        s = (e & ~0x18) | ((e & 8) << 1) | ((e & 0x10) >> 1)
        ad = a32(cbp, 1, s & 15, s >> 4)
        clut.append(vram[ad:ad + 4])
    out = bytearray()
    for y in range(th):
        for x in range(tw):
            if psm == 0x13:
                idx = vram[a8(tbp, tbw, x, y) & ((4 << 20) - 1)]
            else:
                na = a4(tbp, tbw, x, y) & ((8 << 20) - 1)
                idx = (vram[na >> 1] >> ((na & 1) * 4)) & 0xF
            c = clut[idx]
            out += bytes([c[0], c[1], c[2], 255])
    png(a.out, tw, th, out)
    print("wrote", a.out, tw, th, "psm", hex(psm))


if __name__ == "__main__":
    main()
