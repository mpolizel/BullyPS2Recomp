"""Checks the GS VRAM saved with PS2X_GIF_DUMP (<dump>.vram) against the offline model's replay of the uploads.

  python tools/gs_vram_check.py <gif.bin>

Replays every host->local transfer in the dump (CT32/CT16) with tools/gs_vram_model.py's address functions,
then compares the final value of each uploaded byte with the runtime's VRAM. Mismatches mean the runtime
writes uploads to the wrong place (or something overwrote them); a clean result points at texture sampling.
"""
import struct
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gs_vram_model as m  # noqa: E402


def main():
    dump = sys.argv[1]
    ours = open(dump + '.vram', 'rb').read()
    model = {}
    regs = {}
    xfer = None
    uploads = []
    for pkt in m.packets(dump):
        off = 0
        while off + 16 <= len(pkt):
            lo, hi = struct.unpack_from('<QQ', pkt, off)
            off += 16
            nloop, flg, nreg = lo & 0x7FFF, (lo >> 58) & 3, (lo >> 60) & 0xF or 16
            rl = [(hi >> (4 * i)) & 0xF for i in range(nreg)]
            if flg == 0:
                for _ in range(nloop):
                    for r in rl:
                        v, b = struct.unpack_from('<QQ', pkt, off)
                        off += 16
                        if r == 0xE:
                            regs[b & 0xFF] = v
                            if (b & 0xFF) == 0x53 and (v & 3) == 0:
                                bb, pos, rg = regs.get(0x50, 0), regs.get(0x51, 0), regs.get(0x52, 0)
                                xfer = dict(dbp=(bb >> 32) & 0x3FFF, dbw=(bb >> 48) & 0x3F, dpsm=(bb >> 56) & 0x3F,
                                            dx=(pos >> 32) & 0x7FF, dy=(pos >> 48) & 0x7FF, w=rg & 0xFFF,
                                            h=(rg >> 32) & 0xFFF, i=0)
                                uploads.append(xfer)
            elif flg == 1:
                off += ((nloop * nreg + 1) & ~1) * 8
            else:
                data = pkt[off:off + nloop * 16]
                off += nloop * 16
                if xfer:
                    bpp = {0: 4, 2: 2}.get(xfer['dpsm'])
                    if not bpp:
                        continue
                    for k in range(0, len(data) - bpp + 1, bpp):
                        i = xfer['i']
                        if i >= xfer['w'] * xfer['h']:
                            break
                        x, y = xfer['dx'] + i % xfer['w'], xfer['dy'] + i // xfer['w']
                        ad = (m.a32 if bpp == 4 else m.a16)(xfer['dbp'], xfer['dbw'], x, y) & ((4 << 20) - 1)
                        for j in range(bpp):
                            model[ad + j] = (data[k + j], xfer)
                        xfer['i'] = i + 1
    bad = {}
    for ad, (val, x) in model.items():
        if ours[ad] != val:
            key = (x['dbp'], x['dpsm'], x['w'], x['h'])
            bad[key] = bad.get(key, 0) + 1
    print('uploads', len(uploads), 'bytes checked', len(model), 'mismatching bytes', sum(bad.values()))
    for k, v in sorted(bad.items(), key=lambda kv: -kv[1])[:20]:
        print('  dbp=%#x dpsm=%#x %dx%d: %d bytes differ' % (k[0], k[1], k[2], k[3], v))


if __name__ == '__main__':
    main()
