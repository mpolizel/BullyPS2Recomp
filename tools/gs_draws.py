"""Summarizes GS draws from a PS2X_GIF_DUMP file (every GIF packet the GS received, in order).

  python tools/gs_draws.py <gif.bin> [--frames N] [--skip-frames K]

(A <dump>.tags file from PS2X_GIF_DUMP adds the EE pc/ra that sent each packet.)
Tracks the registers set through A+D/REGLIST/PACKED (PRIM, FRAME, ZBUF, TEST, TEX0, ALPHA, FOGCOL, SCISSOR) and
prints one line per run of primitives with the same state: prim type, vertex count, screen bounding box, frame/
texture base pointers, depth test, alpha blend. A frame ends at a FRAME_1 change back to the first display buffer
or when the line count gets large; use it to compare what is drawn (and in which order) with what should be.
"""
import argparse
import struct

PRIM_NAMES = ["point", "line", "lstrip", "tri", "tstrip", "tfan", "sprite", "?"]
REG_NAMES = {0x00: "PRIM", 0x06: "TEX0_1", 0x07: "TEX0_2", 0x3D: "FOGCOL", 0x40: "SCISSOR_1", 0x42: "ALPHA_1",
             0x43: "ALPHA_2", 0x47: "TEST_1", 0x48: "TEST_2", 0x4C: "FRAME_1", 0x4D: "FRAME_2", 0x4E: "ZBUF_1",
             0x4F: "ZBUF_2", 0x18: "XYOFFSET_1", 0x19: "XYOFFSET_2", 0x1A: "PRMODECONT", 0x1B: "PRMODE"}


def packets(path):
    data = open(path, "rb").read()
    pos = 0
    while pos + 4 <= len(data):
        size = struct.unpack_from("<I", data, pos)[0]
        pos += 4
        yield data[pos:pos + size]
        pos += size


class State:
    def __init__(self):
        self.regs = {}
        self.prim = 0
        self.run = None
        self.lines = []
        self.tag = None

    def flush(self):
        if self.run and self.run["verts"]:
            self.lines.append(self.run)
        self.run = None

    def key(self):
        ctx = (self.prim >> 9) & 1
        g = lambda base: self.regs.get(base + ctx, 0)
        return (self.prim, g(0x4C), g(0x4E), g(0x47), g(0x06), g(0x42), self.regs.get(0x3D, 0))

    def set_reg(self, reg, value):
        if reg == 0x00:
            self.prim = value & 0x7FF
        elif reg == 0x1B:
            pass
        self.regs[reg] = value
        if reg == 0x53:  # TRXDIR: an upload starts
            self.flush()
            b = self.regs.get(0x50, 0)
            r = self.regs.get(0x52, 0)
            self.lines.append({"upload": True, "dbp": (b >> 32) & 0x3FFF, "dbw": (b >> 48) & 0x3F,
                               "dpsm": (b >> 56) & 0x3F, "w": r & 0xFFF, "h": (r >> 32) & 0xFFF, "dir": value & 3,
                               "tag": self.tag})
        if reg in REG_NAMES and reg not in (0x01, 0x02, 0x03):
            self.flush()

    def vertex(self, x, y, z, kick):
        k = self.key()
        if self.run is None or self.run["key"] != k:
            self.flush()
            self.run = {"key": k, "verts": 0, "kicks": 0, "x0": 1e9, "y0": 1e9, "x1": -1e9, "y1": -1e9, "z0": 1 << 32,
                        "z1": -1, "tag": self.tag}
        r = self.run
        r["verts"] += 1
        r["kicks"] += kick
        r["x0"], r["x1"] = min(r["x0"], x), max(r["x1"], x)
        r["y0"], r["y1"] = min(r["y0"], y), max(r["y1"], y)
        r["z0"], r["z1"] = min(r["z0"], z), max(r["z1"], z)


def parse(pkt, st):
    off = 0
    while off + 16 <= len(pkt):
        lo, hi = struct.unpack_from("<QQ", pkt, off)
        off += 16
        nloop = lo & 0x7FFF
        flg = (lo >> 58) & 3
        nreg = (lo >> 60) & 0xF or 16
        regs = [(hi >> (4 * i)) & 0xF for i in range(nreg)]
        if (lo >> 46) & 1:
            st.set_reg(0x00, (lo >> 47) & 0x7FF)
        if flg == 0:
            for _ in range(nloop):
                for r in regs:
                    if off + 16 > len(pkt):
                        return
                    a, b = struct.unpack_from("<QQ", pkt, off)
                    off += 16
                    if r == 0x0E:
                        st.set_reg(b & 0xFF, a)
                    elif r == 0x00:
                        st.set_reg(0x00, a & 0x7FF)
                    elif r in (4, 5, 12, 13):
                        x = (a & 0xFFFF) / 16.0
                        y = ((a >> 32) & 0xFFFF) / 16.0
                        z = (b >> 4) & 0xFFFFFF if r in (4, 12) else b & 0xFFFFFFFF
                        kick = 0 if r in (12, 13) or ((b >> 47) & 1) else 1
                        st.vertex(x, y, z, kick)
        elif flg == 1:
            n = nloop * nreg
            for i in range(n):
                v = struct.unpack_from("<Q", pkt, off + i * 8)[0]
                r = regs[i % nreg]
                if r in (5, 13):
                    st.vertex((v & 0xFFFF) / 16.0, ((v >> 16) & 0xFFFF) / 16.0, v >> 32, 1 if r == 5 else 0)
                elif r == 0:
                    st.set_reg(0, v & 0x7FF)
                elif r not in (1, 2, 3, 15):
                    pass
            off += ((n + 1) & ~1) * 8
        else:
            off += nloop * 16
        if (lo >> 15) & 1 and off >= len(pkt):
            break


def describe(run):
    tag = run.get("tag")
    return describe_body(run) + (f" pc={tag[0]:x} ra={tag[1]:x} th={tag[2] & 0xFFFF:04x}" if tag else "")


def describe_body(run):
    if run.get("upload"):
        return f"UPLOAD dbp={run['dbp']:#x} dbw={run['dbw']} dpsm={run['dpsm']:#x} {run['w']}x{run['h']} dir={run['dir']}"
    prim, frame, zbuf, test, tex0, alpha, fogcol = run["key"]
    ptype = PRIM_NAMES[prim & 7]
    flags = "".join(n for n, b in (("G", 3), ("T", 4), ("F", 5), ("A", 6)) if prim >> b & 1)
    fbp = (frame & 0x1FF) * 32
    fbmsk = frame >> 32
    zbp = (zbuf & 0x1FF) * 32
    zmsk = (zbuf >> 32) & 1
    zte = (test >> 16) & 1
    ztst = (test >> 17) & 3
    ate = test & 1
    tbp = tex0 & 0x3FFF
    tpsm = (tex0 >> 20) & 0x3F
    texinfo = (f"tbw={(tex0 >> 14) & 0x3F} tw={1 << ((tex0 >> 26) & 0xF)} th={1 << ((tex0 >> 30) & 0xF)} "
               f"tcc={(tex0 >> 34) & 1} tfx={(tex0 >> 35) & 3} cbp={(tex0 >> 37) & 0x3FFF:#x} cpsm={(tex0 >> 51) & 0xF:#x} "
               f"csm={(tex0 >> 55) & 1} csa={(tex0 >> 56) & 0x1F} cld={(tex0 >> 61) & 7}")
    return (f"{ptype:6}{flags:4} v={run['verts']:5} k={run['kicks']:5} box=({run['x0']:.0f},{run['y0']:.0f})-"
            f"({run['x1']:.0f},{run['y1']:.0f}) z={run['z0']:#x}-{run['z1']:#x} fbp={fbp:#x} fbmsk={fbmsk:#x} "
            f"zbp={zbp:#x} zmsk={zmsk} zte={zte} ztst={ztst} ate={ate} tbp={tbp:#x} psm={tpsm:#x} alpha={alpha:#x} {texinfo}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dump")
    ap.add_argument("--max-lines", type=int, default=400)
    a = ap.parse_args()
    st = State()
    # <dump>.tags (if present): EE pc, ra and host thread per packet, shown on each line.
    try:
        tags = open(a.dump + ".tags", "rb").read()
    except OSError:
        tags = b""
    for i, pkt in enumerate(packets(a.dump)):
        st.tag = struct.unpack_from("<III", tags, i * 12) if (i + 1) * 12 <= len(tags) else None
        parse(pkt, st)
        if len(st.lines) >= a.max_lines:
            break
    st.flush()
    for r in st.lines[:a.max_lines]:
        print(describe(r))


if __name__ == "__main__":
    main()
