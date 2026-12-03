"""Recompiles VU1 microcode images (dumped with PS2X_VU1_PROGRAMS) to C++ for ps2xRuntime.

  python tools/vu1_recomp.py <out_dir> <image.bin> [<image.bin> ...]

Writes <out_dir>/vu1img_<hash>.cpp per image and <out_dir>/vu1img_registry.cpp. The hash is the FNV-1a 64 of the
16 KB image (the runtime picks the recompiled function when the VU1 code memory hashes the same). Semantics follow
ps2xRuntime/src/lib/vu/vu1_recomp.h, which mirrors VU1Interpreter; an image that uses an instruction outside the
supported set is still generated but its unsupported pairs abort the run (PS2X_VU1_RECOMP_CHECK reports it).
The generated code is derived from game data: it lives in src/runner (not in the public repository).
"""
import os
import re
import struct
import sys

LANES = [("x", 8), ("y", 4), ("z", 2), ("w", 1)]


def fnv64(data):
    h = 1469598103934665603
    for b in data:
        h = ((h ^ b) * 1099511628211) & 0xFFFFFFFFFFFFFFFF
    return h


def imm11(w):
    v = w & 0x7FF
    return v - 0x800 if v & 0x400 else v


def lanes_of(dest):
    return [k for k, (_, bit) in enumerate(LANES) if dest & bit]


class Pair:
    def __init__(self, pc, lower, upper):
        self.pc, self.lower, self.upper = pc, lower, upper
        self.ibit = bool(upper >> 31 & 1)
        self.ebit = bool(upper >> 30 & 1)
        self.dbit = bool(upper >> 28 & 1)
        self.tbit = bool(upper >> 27 & 1)
        self.up = upper & 0x07FFFFFF
        # reads/writes for stall and quirks
        self.vf_reads = []      # (reg, lanemask)
        self.vi_reads = set()
        self.acc_read = 0
        self.fdiv = False       # DIV/SQRT/RSQRT/WAITQ wait for a busy FDIV
        self.xgkick = False
        self.reads_q = False      # upper uses Q
        self.reads_flags = False  # lower reads MAC/STATUS/CLIP
        self.unsupported = None


class Gen:
    def __init__(self, code, fast=False):
        self.code = code
        # Fast (PCSX2 microVU style) variant: pipeline stalls are computed per block at generation time (registers
        # written before the block count as ready) and no ready cycles are tracked at runtime; flag entries are
        # kept only for FMACs a MAC reader, a jump or the program's end can observe (compute_noflag_fast).
        self.fast = fast
        self.flags_needed = True
        self.noflag = set()  # pcs whose FMAC flag entry is dropped (see compute_noflag)

    # ---------------- upper ----------------
    def upper(self, p, out):
        """Emits code computing the upper op; returns (write_kind, reg, dest, latency) for the commit step."""
        w = p.up
        op = w & 0x3F
        dest = (w >> 21) & 0xF
        ft, fs, fd = (w >> 16) & 31, (w >> 11) & 31, (w >> 6) & 31
        bcn = "xyzw"

        def rd(reg, mask):
            if reg != 0 and mask:
                p.vf_reads.append((reg, mask))

        def operands(a_expr, b_expr, need_acc, mask=None):
            if mask is None:
                mask = dest
            ks = [k for k, (_, bit) in enumerate(LANES) if mask & bit]
            if "st.q" in b_expr:
                p.reads_q = True
            pass  # A, B, C, R are function-scope scratch
            if "[k]" in b_expr:
                for k in ks:
                    out.append(f"            A[{k}] = vu1rc::N({a_expr.replace('[k]', f'[{k}]')}); B[{k}] = vu1rc::N({b_expr.replace('[k]', f'[{k}]')});")
            else:
                out.append(f"            {{ const float b = vu1rc::N({b_expr});" + "".join(f" B[{k}] = b;" for k in ks) + " }")
                for k in ks:
                    out.append(f"            A[{k}] = vu1rc::N({a_expr.replace('[k]', f'[{k}]')});")
            if need_acc:
                for k in ks:
                    out.append(f"            C[{k}] = vu1rc::N(st.acc[{k}]);")

        def known(key_reg, mask):
            norm = getattr(self, "_norm", set())
            if key_reg == 0:
                return True
            return all(((key_reg, k) in norm) for k in lanes_of(mask))

        def lean(expr):
            # nv(st.vf[r]) -> plain load when the dest lanes of r are known normalized; N(st.vf[r][l]) likewise.
            expr = re.sub(r"vu1rc::nv\(st\.vf\[(\d+)\]\)",
                          lambda m: f"_mm_loadu_ps(st.vf[{m.group(1)}])" if known(int(m.group(1)), dest) else m.group(0), expr)
            expr = re.sub(r"vu1rc::N\(st\.vf\[(\d+)\]\[(\d)\]\)",
                          lambda m: f"st.vf[{m.group(1)}][{m.group(2)}]"
                          if known(int(m.group(1)), LANES[int(m.group(2))][1]) else m.group(0), expr)
            return expr

        def vfmac(kind, b_vec, need_acc):
            if "st.q" in b_vec:
                p.reads_q = True
            norm = getattr(self, "_norm", set())
            acc_known = all((("acc", k) in norm) for k in lanes_of(dest))
            acc_vec = ("_mm_loadu_ps(st.acc)" if acc_known else "vu1rc::nv(st.acc)") if need_acc else "_mm_setzero_ps()"
            b_vec = lean(b_vec)
            nf = ", false" if p.pc in self.noflag else ""
            a_vec = lean(f"vu1rc::nv(st.vf[{fs}])")
            fn = "fmacvRelaxed" if self.fast else "fmacvFast"
            out.append(f"            _mm_store_ps(R, vu1rc::{fn}<vu1rc::Op::{kind}, {dest}{nf}>(c, cyc, {a_vec}, {b_vec}, {acc_vec}));")

        fmac_ops = {0: "Add", 1: "Sub", 2: "Madd", 3: "Msub", 6: "Mul"}
        if op < 0x1C and (op >> 2) in fmac_ops:  # bc forms (MAX/MINI handled below)
            kind = fmac_ops[op >> 2]
            bc = op & 3
            rd(fs, dest)
            rd(ft, 8 >> bc)
            if kind in ("Madd", "Msub"):
                p.acc_read |= dest
            vfmac(kind, "_mm_set1_ps(vu1rc::N(st.vf[%d][%d]))" % (ft, bc), kind in ("Madd", "Msub"))
            return ("vf", fd, dest, 4)
        if op < 0x18 and (op >> 2) in (4, 5):  # MAXbc / MINIbc
            bc = op & 3
            rd(fs, dest)
            rd(ft, 8 >> bc)
            cmp = ">" if (op >> 2) == 4 else "<"
            pass  # R is function-scope scratch
            out.append(f"            {{ const float b = vu1rc::N(st.vf[{ft}][{bc}]); for (int k = 0; k < 4; ++k) {{ const float a = vu1rc::N(st.vf[{fs}][k]); R[k] = (a {cmp} b) ? a : b; }} }}")
            return ("vfraw", fd, dest, 4)
        qi = {0x1C: ("Mul", "q"), 0x1E: ("Mul", "i"), 0x20: ("Add", "q"), 0x21: ("Madd", "q"), 0x22: ("Add", "i"),
              0x23: ("Madd", "i"), 0x24: ("Sub", "q"), 0x25: ("Msub", "q"), 0x26: ("Sub", "i"), 0x27: ("Msub", "i")}
        if op in qi:
            kind, src = qi[op]
            rd(fs, dest)
            if kind in ("Madd", "Msub"):
                p.acc_read |= dest
            vfmac(kind, "vu1rc::nv1(st.%s)" % src, kind in ("Madd", "Msub"))
            return ("vf", fd, dest, 4)
        if op in (0x1D, 0x1F):  # MAXi / MINIi
            rd(fs, dest)
            cmp = ">" if op == 0x1D else "<"
            pass  # R is function-scope scratch
            out.append(f"            {{ const float b = vu1rc::N(st.i); for (int k = 0; k < 4; ++k) {{ const float a = vu1rc::N(st.vf[{fs}][k]); R[k] = (a {cmp} b) ? a : b; }} }}")
            return ("vfraw", fd, dest, 4)
        three = {0x28: "Add", 0x29: "Madd", 0x2A: "Mul", 0x2C: "Sub", 0x2D: "Msub", 0x2E: "OpMsub"}
        if op in three:
            kind = three[op]
            rd(fs, dest)
            rd(ft, 0xE if op == 0x2E else dest)
            if kind in ("Madd", "Msub", "OpMsub"):
                p.acc_read |= dest
            if kind == "OpMsub":
                operands("st.vf[%d][k]" % fs, "st.vf[%d][k]" % ft, True, 0xE | dest)
                out.append(f"            vu1rc::fmac<vu1rc::Op::{kind}, {dest}{', false' if p.pc in self.noflag else ''}>(c, A, B, C, R);")
            else:
                vfmac(kind, "vu1rc::nv(st.vf[%d])" % ft, kind in ("Madd", "Msub"))
            return ("vf", fd, dest, 4)
        if op in (0x2B, 0x2F):  # MAX / MINI
            rd(fs, dest)
            rd(ft, dest)
            cmp = ">" if op == 0x2B else "<"
            pass  # R is function-scope scratch
            out.append(f"            for (int k = 0; k < 4; ++k) {{ const float a = vu1rc::N(st.vf[{fs}][k]), b = vu1rc::N(st.vf[{ft}][k]); R[k] = (a {cmp} b) ? a : b; }}")
            return ("vfraw", fd, dest, 4)
        if op >= 0x3C:
            sp = (w & 3) | ((w >> 4) & 0x7C)
            acc_ops = {0: "Add", 1: "Sub", 2: "Madd", 3: "Msub", 6: "Mul"}
            if (sp < 0x10 or 0x18 <= sp < 0x1C) and (sp >> 2) in acc_ops:
                kind = acc_ops[sp >> 2]
                bc = sp & 3
                rd(fs, dest)
                rd(ft, 8 >> bc)
                if kind in ("Madd", "Msub"):
                    p.acc_read |= dest
                vfmac(kind, "_mm_set1_ps(vu1rc::N(st.vf[%d][%d]))" % (ft, bc), kind in ("Madd", "Msub"))
                return ("acc", 0, dest, 1)
            acc_qi = {0x1C: ("Mul", "q"), 0x1E: ("Mul", "i"), 0x20: ("Add", "q"), 0x21: ("Madd", "q"),
                      0x22: ("Add", "i"), 0x23: ("Madd", "i"), 0x24: ("Sub", "q"), 0x25: ("Msub", "q"),
                      0x26: ("Sub", "i"), 0x27: ("Msub", "i")}
            if sp in acc_qi:
                kind, src = acc_qi[sp]
                rd(fs, dest)
                if kind in ("Madd", "Msub"):
                    p.acc_read |= dest
                vfmac(kind, "vu1rc::nv1(st.%s)" % src, kind in ("Madd", "Msub"))
                return ("acc", 0, dest, 1)
            acc3 = {0x28: "Add", 0x29: "Madd", 0x2A: "Mul", 0x2C: "Sub", 0x2D: "Msub", 0x2E: "OpMula"}
            if sp in acc3:
                kind = acc3[sp]
                rd(fs, dest)
                rd(ft, 0xE if sp == 0x2E else dest)
                if kind in ("Madd", "Msub"):
                    p.acc_read |= dest
                if kind == "OpMula":
                    operands("st.vf[%d][k]" % fs, "st.vf[%d][k]" % ft, False, 0xE | dest)
                    out.append(f"            vu1rc::fmac<vu1rc::Op::{kind}, {dest}{', false' if p.pc in self.noflag else ''}>(c, A, B, C, R);")
                else:
                    vfmac(kind, "vu1rc::nv(st.vf[%d])" % ft, kind in ("Madd", "Msub"))
                return ("acc", 0, dest, 1)
            if 0x10 <= sp <= 0x13:  # ITOF
                rd(fs, dest)
                scale = [1.0, 16.0, 4096.0, 32768.0][sp & 3]
                pass  # R is function-scope scratch
                out.append(f"            for (int k = 0; k < 4; ++k) {{ int32_t iv; std::memcpy(&iv, &st.vf[{fs}][k], 4); R[k] = static_cast<float>(iv)" + ("" if scale == 1.0 else f" / {scale}f") + "; }")
                return ("vfraw", ft, dest, 4)
            if 0x14 <= sp <= 0x17:  # FTOI
                rd(fs, dest)
                scale = [1.0, 16.0, 4096.0, 32768.0][sp & 3]
                pass  # R is function-scope scratch
                out.append(f"            for (int k = 0; k < 4; ++k) {{ const int32_t iv = vu1rc::floatToInt(vu1rc::N(st.vf[{fs}][k]), {scale}f); std::memcpy(&R[k], &iv, 4); }}")
                return ("vfraw", ft, dest, 4)
            if sp == 0x1D:  # ABS
                rd(fs, dest)
                pass  # R is function-scope scratch
                out.append(f"            for (int k = 0; k < 4; ++k) R[k] = std::fabs(vu1rc::N(st.vf[{fs}][k]));")
                return ("vfraw", ft, dest, 4)
            if sp == 0x1F:  # CLIP
                rd(fs, 0xE)
                rd(ft, 0x1)
                out.append(f"            vu1rc::clip(c, cyc, st.vf[{fs}], st.vf[{ft}]);")
                return None
            if sp in (0x2F, 0x30):
                return None
            p.unsupported = "upper special %#x" % sp
            return None
        p.unsupported = "upper op %#x" % op
        return None

    # ---------------- lower ----------------
    def lower(self, p, out):
        """Emits the lower op. Returns dict with writes/branch info."""
        w = p.lower
        res = {"vf": None, "vi": None, "branch": None}
        if w in (0, 0x8000033C):
            return res
        op = (w >> 25) & 0x7F
        it, is_, id_ = (w >> 16) & 15, (w >> 11) & 15, (w >> 6) & 15
        ft, fs = (w >> 16) & 31, (w >> 11) & 31
        dest = (w >> 21) & 0xF
        im = imm11(w)
        target = (p.pc + 8 + im * 8) & 0x3FFF

        def rvi(r):
            if r:
                p.vi_reads.add(r)

        def vi(r):
            return "0" if r == 0 else f"st.vi[{r}]"

        def bvi(r):  # branch read with the "old value after IALU" quirk
            if r == 0:
                return "0"
            if self.fast:
                # Resolved at generation time: only the previous pair of the same block can leave the quirk pending
                # (a block entered with one pending reads the new value; relaxed, as in PCSX2's microVU).
                return "BKV" if self._bkprev == r else f"st.vi[{r}]"
            return f"(c.bkReg == {r} ? c.bkVal : st.vi[{r}])"

        if op == 0x00:  # LQ
            rvi(is_)
            out.append(f"            std::memcpy(L, st.vf[{ft}], 16); vu1rc::load(c, vu1rc::addr(c, {vi(is_)} + ({im})), L);")
            res["vf"] = (ft, dest, 4, "L")
            return res
        if op == 0x01:  # SQ
            rvi(it)
            p.vf_reads.append((fs, dest)) if fs else None
            out.append(f"            vu1rc::store(c, cyc, vu1rc::addr(c, {vi(it)} + ({im})), st.vf[{fs}], {dest});")
            return res
        if op == 0x04:  # ILW
            rvi(is_)
            comp = 0 if dest & 8 else 1 if dest & 4 else 2 if dest & 2 else 3
            out.append(f"            IV = st.vi[{it}]; {{ const uint32_t a = vu1rc::addr(c, {vi(is_)} + ({im})); if (a + 16u <= c.memSize) {{ uint32_t v; std::memcpy(&v, c.mem + a + {comp * 4}, 4); IV = static_cast<int16_t>(v & 0xFFFF); }} }}")
            res["vi"] = (it, 4, False)
            return res
        if op == 0x05:  # ISW
            rvi(is_)
            rvi(it)
            out.append(f"            vu1rc::storeInt(c, cyc, vu1rc::addr(c, {vi(is_)} + ({im})), {vi(it)}, {dest});")
            return res
        if op in (0x08, 0x09):  # IADDIU / ISUBIU
            rvi(is_)
            imm15 = (w & 0x7FF) | ((w >> 10) & 0x7800)
            sign = "+" if op == 0x08 else "-"
            out.append(f"            IV = static_cast<int16_t>({vi(is_)} {sign} {imm15});")
            res["vi"] = (it, 1, True)
            return res
        if op in (0x10, 0x12, 0x13):  # FCEQ / FCAND / FCOR
            p.reads_flags = True
            imm = w & 0xFFFFFF
            expr = {0x10: f"(st.clip & 0xFFFFFFu) == {imm}u", 0x12: f"(st.clip & {imm}u) != 0u",
                    0x13: f"((st.clip | {imm}u) & 0xFFFFFFu) == 0xFFFFFFu"}[op]
            out.append(f"            IV = ({expr}) ? 1 : 0;")
            res["vi"] = (1, 1, False)
            return res
        if op in (0x18, 0x1A, 0x1B):  # FMEQ / FMAND / FMOR
            p.reads_flags = True
            rvi(is_)
            expr = {0x18: f"((st.mac & 0xFFFFu) == static_cast<uint32_t>(static_cast<uint16_t>({vi(is_)}))) ? 1 : 0",
                    0x1A: f"static_cast<int32_t>(st.mac & static_cast<uint32_t>(static_cast<uint16_t>({vi(is_)})))",
                    0x1B: f"static_cast<int32_t>(st.mac | static_cast<uint32_t>(static_cast<uint16_t>({vi(is_)})))"}[op]
            out.append(f"            IV = {expr};")
            res["vi"] = (it, 1, False)
            return res
        if op == 0x1C:  # FCGET
            p.reads_flags = True
            out.append("            IV = static_cast<int32_t>(st.clip & 0x0FFFu);")
            res["vi"] = (it, 1, False)
            return res
        if op == 0x20:  # B
            res["branch"] = ("always", target, None)
            return res
        if op == 0x21:  # BAL
            out.append(f"            IV = {(p.pc + 16) // 8};")
            res["vi"] = (it, 1, False)
            res["branch"] = ("always", target, None)
            return res
        if op in (0x24, 0x25):  # JR / JALR
            rvi(is_)
            out.append(f"            JT = (static_cast<uint32_t>(static_cast<uint16_t>({bvi(is_)})) * 8u) & 0x3FFFu;")
            if op == 0x25:
                out.append(f"            IV = {(p.pc + 16) // 8};")
                res["vi"] = (it, 1, False)
            res["branch"] = ("jump", None, "JT")
            return res
        if op in (0x28, 0x29, 0x2C, 0x2D, 0x2E, 0x2F):
            rvi(is_)
            if op in (0x28, 0x29):
                rvi(it)
            a = f"static_cast<int16_t>({bvi(is_)})"
            b = f"static_cast<int16_t>({bvi(it)})"
            cond = {0x28: f"{a} == {b}", 0x29: f"{a} != {b}", 0x2C: f"{a} < 0", 0x2D: f"{a} > 0",
                    0x2E: f"{a} <= 0", 0x2F: f"{a} >= 0"}[op]
            out.append(f"            BT = {cond};")
            res["branch"] = ("cond", target, "BT")
            return res
        if op != 0x40:
            p.unsupported = "lower op %#x" % op
            return res
        f = w & 0x3F
        if f in (0x30, 0x31, 0x34, 0x35):
            rvi(is_)
            rvi(it)
            expr = {0x30: f"static_cast<int16_t>({vi(is_)} + {vi(it)})", 0x31: f"static_cast<int16_t>({vi(is_)} - {vi(it)})",
                    0x34: f"({vi(is_)} & {vi(it)})", 0x35: f"({vi(is_)} | {vi(it)})"}[f]
            out.append(f"            IV = {expr};")
            res["vi"] = (id_, 1, True)
            return res
        if f == 0x32:  # IADDI
            rvi(is_)
            v = (w >> 6) & 31
            v = v - 32 if v & 16 else v
            out.append(f"            IV = static_cast<int16_t>({vi(is_)} + ({v}));")
            res["vi"] = (it, 1, True)
            return res
        if f < 0x3C:
            p.unsupported = "lower %#x" % f
            return res
        sp = (w & 3) | ((w >> 4) & 0x7C)
        fsf, ftf = (w >> 21) & 3, (w >> 23) & 3
        if sp in (0x30, 0x31):  # MOVE / MR32
            p.vf_reads.append((fs, 0xF if sp == 0x31 else dest)) if fs else None
            if sp == 0x30:
                out.append(f"            std::memcpy(L, st.vf[{fs}], 16);")
            else:
                out.append(f"            L[0] = st.vf[{fs}][1]; L[1] = st.vf[{fs}][2]; L[2] = st.vf[{fs}][3]; L[3] = st.vf[{fs}][0];")
            res["vf"] = (ft, dest, 4, "L")
            return res
        if sp in (0x34, 0x36):  # LQI / LQD
            rvi(is_)
            if sp == 0x34:
                out.append(f"            std::memcpy(L, st.vf[{ft}], 16); vu1rc::load(c, (static_cast<uint32_t>(static_cast<uint16_t>({vi(is_)})) * 16u) & (c.memSize - 1u), L);")
                out.append(f"            IV = static_cast<int16_t>({vi(is_)} + 1);" if is_ else "            IV = 0;")
            else:
                out.append(f"            IV = static_cast<int16_t>({vi(is_)} - 1);" if is_ else "            IV = 0;")
                out.append(f"            std::memcpy(L, st.vf[{ft}], 16); vu1rc::load(c, (static_cast<uint32_t>(static_cast<uint16_t>(IV)) * 16u) & (c.memSize - 1u), L);")
            res["vf"] = (ft, dest, 4, "L")
            if is_:
                res["vi"] = (is_, 1, True)
            return res
        if sp in (0x35, 0x37):  # SQI / SQD
            rvi(it)
            p.vf_reads.append((fs, dest)) if fs else None
            if sp == 0x35:
                out.append(f"            vu1rc::store(c, cyc, (static_cast<uint32_t>(static_cast<uint16_t>({vi(it)})) * 16u) & (c.memSize - 1u), st.vf[{fs}], {dest});")
                out.append(f"            IV = static_cast<int16_t>({vi(it)} + 1);" if it else "            IV = 0;")
            else:
                out.append(f"            IV = static_cast<int16_t>({vi(it)} - 1);" if it else "            IV = 0;")
                out.append(f"            vu1rc::store(c, cyc, (static_cast<uint32_t>(static_cast<uint16_t>(IV)) * 16u) & (c.memSize - 1u), st.vf[{fs}], {dest});")
            if it:
                res["vi"] = (it, 1, True)
            return res
        if sp == 0x38:  # DIV
            p.vf_reads.append((fs, 8 >> fsf)) if fs else None
            p.vf_reads.append((ft, 8 >> ftf)) if ft else None
            p.fdiv = True
            out.append(f"            vu1rc::div(c, st.vf[{fs}][{fsf}], st.vf[{ft}][{ftf}]);")
            return res
        if sp == 0x39:  # SQRT
            p.vf_reads.append((ft, 8 >> ftf)) if ft else None
            p.fdiv = True
            out.append(f"            vu1rc::sqrt(c, st.vf[{ft}][{ftf}]);")
            return res
        if sp == 0x3A:  # RSQRT
            p.vf_reads.append((fs, 8 >> fsf)) if fs else None
            p.vf_reads.append((ft, 8 >> ftf)) if ft else None
            p.fdiv = True
            out.append(f"            vu1rc::rsqrt(c, st.vf[{fs}][{fsf}], st.vf[{ft}][{ftf}]);")
            return res
        if sp == 0x3B:  # WAITQ
            p.fdiv = True
            return res
        if sp == 0x3C:  # MTIR
            p.vf_reads.append((fs, 8 >> fsf)) if fs else None
            out.append(f"            {{ uint32_t v; std::memcpy(&v, &st.vf[{fs}][{fsf}], 4); IV = static_cast<int16_t>(v & 0xFFFF); }}")
            res["vi"] = (it, 1, True)
            return res
        if sp == 0x3D:  # MFIR
            rvi(is_)
            out.append(f"            {{ const int32_t v = static_cast<int16_t>({vi(is_)} & 0xFFFF); float f; std::memcpy(&f, &v, 4); L[0] = L[1] = L[2] = L[3] = f; }}")
            res["vf"] = (ft, dest, 4, "L")
            return res
        if sp in (0x3E, 0x3F):  # ILWR / ISWR
            rvi(is_)
            if sp == 0x3E:
                comp = 0 if dest & 8 else 1 if dest & 4 else 2 if dest & 2 else 3
                out.append(f"            IV = st.vi[{it}]; {{ const uint32_t a = (static_cast<uint32_t>(static_cast<uint16_t>({vi(is_)})) * 16u) & (c.memSize - 1u); if (a + 16u <= c.memSize) {{ uint32_t v; std::memcpy(&v, c.mem + a + {comp * 4}, 4); IV = static_cast<int16_t>(v & 0xFFFF); }} }}")
                res["vi"] = (it, 4, False)
            else:
                rvi(it)
                out.append(f"            vu1rc::storeInt(c, cyc, (static_cast<uint32_t>(static_cast<uint16_t>({vi(is_)})) * 16u) & (c.memSize - 1u), {vi(it)}, {dest});")
            return res
        if sp in (0x68, 0x69):  # XTOP / XITOP
            out.append(f"            IV = static_cast<int32_t>(c.{'top' if sp == 0x68 else 'itop'} & 0x3FFu);")
            res["vi"] = (it, 1, False)
            return res
        if sp == 0x6C:  # XGKICK
            rvi(is_)
            p.xgkick = True
            out.append(f"            vu1rc::startKick(c, st.vi[{is_}]);")
            return res
        p.unsupported = "lower special %#x" % sp
        return res

    # ---------------- pair ----------------
    # Static stall analysis. Inside a basic block (entered only at the start), a read can stall only if its
    # register was written in the block fewer than `latency` pairs earlier (every pair takes >= 1 cycle), or it
    # was written before the block and we are in its first (latency - 1) pairs. Longest latencies: VF 4, VI 4
    # (ILW), ACC 1. Only those reads keep a runtime readiness check.
    PRE_BLOCK_SAFE = 3

    def needs_check(self, blk, key):
        k = blk["k"]
        if key in blk["w"]:
            j, lat = blk["w"][key]
            return k - j < lat
        return k < self.PRE_BLOCK_SAFE

    def emit_pair(self, p, out, blk, ind="        "):
        body = []
        self._norm = blk.setdefault("n", set())
        self._bkprev = blk.get("bk")
        if p.dbit or p.tbit:
            p.unsupported = p.unsupported or "D/T bit"
        uw = self.upper(p, body)
        lres = {"vf": None, "vi": None, "branch": None}
        if not p.ibit:
            lres = self.lower(p, body)
        if p.unsupported:
            out.append(f"{ind}c.cyc = cyc; c.unsupported = true; st.pc = {p.pc:#x}u; return {p.pc:#x}u; // {p.unsupported}")
            blk["k"] += 1
            return lres
        out.append(f"{ind}{{")
        first_line = len(out)
        conds = []
        vf_lanes = {}
        for reg, mask in p.vf_reads:
            for k, (_, bit) in enumerate(LANES):
                if mask & bit and reg != 0 and self.needs_check(blk, ("vf", reg, k)):
                    vf_lanes.setdefault(reg, set()).add(k)
        grouped = []
        for reg, ks in vf_lanes.items():
            for k in sorted(ks):
                conds.append(f"c.vfRdy[{reg}][{k}]")
        for r in sorted(p.vi_reads):
            if self.needs_check(blk, ("vi", r)):
                conds.append(f"c.viRdy[{r}]")
        for k, (_, bit) in enumerate(LANES):
            if p.acc_read & bit and self.needs_check(blk, ("acc", k)):
                conds.append(f"c.accRdy[{k}]")
        if self.fast:
            keys = [("vf", reg, k) for reg, mask in p.vf_reads if reg != 0
                    for k, (_, bit) in enumerate(LANES) if mask & bit]
            keys += [("vi", r) for r in p.vi_reads]
            keys += [("acc", k) for k, (_, bit) in enumerate(LANES) if p.acc_read & bit]
            stall = max([blk["r"].get(key, 0) - blk["t"] for key in keys] + [0])
            if stall:
                out.append(f"{ind}    cyc += {stall};")
                blk["t"] += stall
            conds = []
        for reg, lane_mask in grouped:
            out.append(f"{ind}    cyc = vu1rc::readyMax<{lane_mask}>(c.vfRdy[{reg}], cyc);")
        for x in dict.fromkeys(conds):
            out.append(f"{ind}    if ({x} > cyc) cyc = {x};")
        if p.fdiv:
            out.append(f"{ind}    if (c.qBusy && c.qRdy > cyc) cyc = c.qRdy;")
        body_text = "\n".join(body)
        # Helpers that take the pair's cycle as an argument (or ignore it) do not need c.cyc stored first.
        cyc_free = ("Op", "fmacvFast", "fmacvRelaxed", "cv", "cv1", "clip", "store", "storeInt", "addr", "load", "nv", "nv1", "N", "floatToInt")
        helpers = set(re.findall(r"vu1rc::(\w+)", body_text))
        needs_ctx = bool(helpers - set(cyc_free)) or p.fdiv or p.reads_q or p.reads_flags or p.xgkick
        if needs_ctx:
            out.append(f"{ind}    c.cyc = cyc;")
        if p.reads_flags:
            out.append(f"{ind}    vu1rc::commitDue(c);")
        elif p.fdiv or p.reads_q:
            out.append(f"{ind}    vu1rc::commitQ(c);")  # Q alone: flags stay queued
        if p.xgkick:
            out.append(f"{ind}    if (c.kick) {{ vu1rc::waitKick(c); cyc = c.cyc; vu1rc::commitDue(c); }}")
        out.append(f"{ind}    {{")
        out.extend(ind + l for l in body)
        if p.ibit:
            out.append(f"{ind}        {{ uint32_t imm = {p.lower:#010x}u; float f; std::memcpy(&f, &imm, 4); st.i = vu1rc::N(f); }}")
        k_now = blk["k"]
        upper_reg = None
        if uw:
            kind, reg, dest, lat = uw
            if kind in ("vf", "vfraw") and reg != 0:
                upper_reg = reg
                out.extend(self.vf_writeback(ind, reg, dest, lat, "R"))
                for k in lanes_of(dest):
                    blk["w"][("vf", reg, k)] = (k_now, lat)
                    if kind == "vf":
                        blk["n"].add((reg, k))
                    else:
                        blk["n"].discard((reg, k))
            elif kind == "acc":
                for k, (_, bit) in enumerate(LANES):
                    if dest & bit:
                        out.append(f"{ind}        st.acc[{k}] = R[{k}]; c.accRdy[{k}] = cyc + 1;")
                        blk["w"][("acc", k)] = (k_now, 1)
                        blk["n"].add(("acc", k))
        if lres["vf"]:
            reg, dest, lat, src = lres["vf"]
            if reg != 0 and reg != upper_reg:
                out.extend(self.vf_writeback(ind, reg, dest, lat, src))
                for k in lanes_of(dest):
                    blk["w"][("vf", reg, k)] = (k_now, lat)
                    blk["n"].discard((reg, k))
        if lres["vi"] and lres["vi"][0] != 0:
            reg, lat, quirk = lres["vi"]
            if self.fast:
                if quirk:
                    out.append(f"{ind}        BKV = st.vi[{reg}]; st.vi[{reg}] = IV;")
                    blk["bk"] = reg
                else:
                    out.append(f"{ind}        st.vi[{reg}] = IV;")
                    blk["bk"] = None
            elif quirk:
                out.append(f"{ind}        c.bkVal = st.vi[{reg}]; st.vi[{reg}] = IV; c.viRdy[{reg}] = cyc + {lat}; c.bkReg = {reg};")
                blk["bk0"] = False
            else:
                out.append(f"{ind}        st.vi[{reg}] = IV; c.viRdy[{reg}] = cyc + {lat};" + ("" if blk.get("bk0") else " c.bkReg = 0;"))
                blk["bk0"] = True
            blk["w"][("vi", reg)] = (k_now, lat)
        elif self.fast:
            blk["bk"] = None
        elif not blk.get("bk0"):
            out.append(f"{ind}        c.bkReg = 0;")
            blk["bk0"] = True
        out.append(f"{ind}    }}")
        out.append(f"{ind}    cyc += 1;")
        out.append(f"{ind}}}")
        if self.fast:
            # Ready cycles are static: record them for the rest of the block and drop the runtime stores.
            t0 = blk["t"]
            for key, (j, lat) in blk["w"].items():
                if j == k_now:
                    blk["r"][key] = t0 + lat
            for i in range(first_line, len(out)):
                out[i] = self.RDY_STORE.sub("", out[i])
                # Operand normalization becomes a clamp (denormals: MXCSR DAZ around fast programs).
                out[i] = out[i].replace("vu1rc::nv(", "vu1rc::cv(").replace("vu1rc::nv1(", "vu1rc::cv1(")
            blk["t"] += 1
        blk["k"] += 1
        return lres

    RDY_STORE = re.compile(r" ?c\.(?:vfRdy\[\d+\]\[\d\]|viRdy\[\d+\]|accRdy\[\d\]) = cyc \+ \d+;")

    @staticmethod
    def new_blk():
        return {"k": 0, "w": {}, "n": set(), "t": 0, "r": {}}

    @staticmethod
    def copy_blk(b):
        return {"k": b["k"], "w": dict(b["w"]), "n": set(b["n"]), "t": b["t"], "r": dict(b["r"]),
                **({"bk0": b["bk0"]} if "bk0" in b else {}), **({"bk": b["bk"]} if "bk" in b else {})}

    @staticmethod
    def merge_groups(name, funcs, targets, max_lines):
        """Neighbouring blocks share a function of at most ~max_lines lines (VU1_RECOMP_GROUP, default 1000; 0 = one function per
        block): exits to a block of the same group jump straight to its label, the rest return to the dispatcher.
        Whole-program functions defeated the optimizer; groups keep functions small enough while most block exits
        (loops, fall-through) skip the call and the prologue's callee-saved spills."""
        header_starts = ("uint64_t cyc = c.cyc;", "alignas(16) float A[4]", "int32_t IV = 0;", "int32_t BKV = 0;", "bool BT = false;",
                         "uint32_t JT = 0;", "(void)A;")
        groups, cur, size = [], [], 0
        for f in funcs:
            if cur and size + len(f) > max_lines:
                groups.append(cur)
                cur, size = [], 0
            cur.append(f)
            size += len(f)
        if cur:
            groups.append(cur)
        pc_of = lambda f: int(f[0].split("_b")[-1].split("(")[0], 16)
        group_of = {}
        for gi, g in enumerate(groups):
            for f in g:
                group_of[pc_of(f)] = gi
        lab = lambda pc: f"L_{pc:04x}"
        exit_const = re.compile(r"c\.cyc = cyc; return (0x[0-9a-fA-F]+)u;")
        exit_cond = re.compile(r"c\.cyc = cyc; return (\w+) \? (0x[0-9a-fA-F]+)u : (0x[0-9a-fA-F]+)u;")
        lines = []
        # Fast variant, opt-in (VU1_RECOMP_LOCAL_REGS=1; measured slower, 4.61 -> 4.91 ns per cycle: MSVC keeps the
        # array in memory and the copies cost): each group works on a local copy of the VF/VI/ACC registers, loaded at entry and stored back
        # before every return. The copy's address never escapes, so the compiler keeps registers in host registers
        # and drops the reloads that stores through other pointers (VU memory, the context) forced on st.vf.
        local_regs = name.endswith("_fast") and os.environ.get("VU1_RECOMP_LOCAL_REGS", "0") == "1"
        reg_sub = re.compile(r"\bst\.(vf|vi|acc)\b")
        flush = ("{ std::memcpy(st.vf, vf, sizeof vf); std::memcpy(st.vi, vi, sizeof vi); "
                 "std::memcpy(st.acc, acc, sizeof acc); } ")
        for gi, g in enumerate(groups):
            def jump(pc):
                return f"goto {lab(pc)};" if group_of.get(pc) == gi else f"return {pc:#x}u;"
            lines.append(f"static __declspec(noinline) uint32_t {name}_g{gi}(Vu1Rc &c, VU1State &st, uint32_t pc)")
            lines.append("{")
            lines.append("    uint64_t cyc = c.cyc;")
            lines.append("    alignas(16) float A[4] = {}, B[4] = {}, C[4] = {}, R[4] = {}, L[4] = {};")
            lines.append("    int32_t IV = 0;")
            lines.append("    int32_t BKV = 0;")
            lines.append("    bool BT = false;")
            lines.append("    uint32_t JT = 0;")
            lines.append("    (void)A; (void)B; (void)C; (void)R; (void)L; (void)IV; (void)BKV; (void)BT; (void)JT;")
            if local_regs:
                lines.append("    alignas(16) float vf[32][4]; std::memcpy(vf, st.vf, sizeof vf);")
                lines.append("    int32_t vi[16]; std::memcpy(vi, st.vi, sizeof vi);")
                lines.append("    alignas(16) float acc[4]; std::memcpy(acc, st.acc, sizeof acc);")
            lines.append("    switch (pc)")
            lines.append("    {")
            for f in g:
                lines.append(f"    case {pc_of(f):#x}: goto {lab(pc_of(f))};")
            lines.append("    default: c.unsupported = true; st.pc = pc; return pc;")
            lines.append("    }")
            for f in g:
                lines.append(f"{lab(pc_of(f))}:")
                lines.append("    {")
                for line in f[2:-1]:
                    if line.strip().startswith(header_starts):
                        continue
                    if "return" in line and "c.unsupported = true" not in line and "0x10000u" not in line:
                        m = exit_cond.search(line)
                        if m:
                            line = line[:m.start()] + f"c.cyc = cyc; if ({m.group(1)}) {{ {jump(int(m.group(2), 16))} }} {jump(int(m.group(3), 16))}" + line[m.end():]
                        else:
                            m = exit_const.search(line)
                            if m:
                                line = line[:m.start()] + "c.cyc = cyc; " + jump(int(m.group(1), 16)) + line[m.end():]
                    if local_regs:
                        line = reg_sub.sub(lambda mm: mm.group(1), line)
                        if "return" in line:
                            line = re.sub(r"\breturn\b", flush + "return", line)
                    lines.append(line)
                lines.append("    }")
            lines.append("}")
            lines.append("")
        lines.append(f"uint32_t {name}(Vu1Rc &c, uint32_t pc)")
        lines.append("{")
        lines.append("    VU1State &st = *c.st;")
        lines.append("    for (;;)")
        lines.append("    {")
        lines.append("        uint32_t r;")
        lines.append("        switch (pc)")
        lines.append("        {")
        for pc in sorted(targets):
            if pc in group_of:
                lines.append(f"        case {pc:#x}: r = {name}_g{group_of[pc]}(c, st, pc); break;")
        lines.append("        default: c.unsupported = true; st.pc = pc; return pc;")
        lines.append("        }")
        lines.append("        if (c.unsupported) return st.pc;")
        lines.append("        if (r & 0x10000u) return r & 0x3FFFu;")
        lines.append("        pc = r;")
        lines.append("    }")
        lines.append("}")
        return "\n".join(lines)

    @staticmethod
    def merge_blocks(name, funcs, targets):
        """All blocks of the program in one function: a block's exit jumps straight to the next block's label (or
        through the pc switch for computed targets) instead of returning to a dispatch loop, so there is no call,
        prologue (callee-saved XMM spills) or reload of the context per block. Opt-in: VU1_RECOMP_MERGE=1."""
        header_starts = ("uint64_t cyc = c.cyc;", "alignas(16) float A[4]", "int32_t IV = 0;", "int32_t BKV = 0;", "bool BT = false;",
                         "uint32_t JT = 0;", "(void)A;")
        lab = lambda pc: f"L_{pc:04x}"

        def jump(pc):
            return f"goto {lab(pc)};" if pc in targets else f"pc = {pc:#x}u; goto dispatch;"

        exit_const = re.compile(r"c\.cyc = cyc; return (0x[0-9a-fA-F]+)u;")
        exit_cond = re.compile(r"c\.cyc = cyc; return (\w+) \? (0x[0-9a-fA-F]+)u : (0x[0-9a-fA-F]+)u;")
        exit_var = re.compile(r"c\.cyc = cyc; return (\w+);")
        exit_end = re.compile(r"return 0x10000u \| (0x[0-9a-fA-F]+)u;")
        lines = [f"uint32_t {name}(Vu1Rc &c, uint32_t pc)", "{",
                 "    VU1State &st = *c.st;",
                 "    uint64_t cyc = c.cyc;",
                 "    alignas(16) float A[4] = {}, B[4] = {}, C[4] = {}, R[4] = {}, L[4] = {};",
                 "    int32_t IV = 0;",
                 "    int32_t BKV = 0;",
                 "    bool BT = false;",
                 "    uint32_t JT = 0;",
                 "    (void)A; (void)B; (void)C; (void)R; (void)L; (void)IV; (void)BKV; (void)BT; (void)JT;",
                 "dispatch:",
                 "    switch (pc)",
                 "    {"]
        for pc in sorted(targets):
            lines.append(f"    case {pc:#x}: goto {lab(pc)};")
        lines.append("    default: c.cyc = cyc; c.unsupported = true; st.pc = pc; return pc;")
        lines.append("    }")
        for f in funcs:
            sig = f[0]
            pc = int(sig.split("_b")[-1].split("(")[0], 16)
            lines.append(f"{lab(pc)}:")
            lines.append("    {")
            for line in f[2:-1]:
                if line.strip().startswith(header_starts):
                    continue
                if "return" in line and "c.unsupported = true" not in line:
                    m = exit_end.search(line)
                    if m:
                        line = line[:m.start()] + f"return {m.group(1)}u;" + line[m.end():]
                    else:
                        m = exit_cond.search(line)
                        if m:
                            line = line[:m.start()] + f"c.cyc = cyc; if ({m.group(1)}) {jump(int(m.group(2), 16))} {jump(int(m.group(3), 16))}" + line[m.end():]
                        else:
                            m = exit_const.search(line)
                            if m:
                                line = line[:m.start()] + "c.cyc = cyc; " + jump(int(m.group(1), 16)) + line[m.end():]
                            else:
                                m = exit_var.search(line)
                                if m:
                                    line = line[:m.start()] + f"c.cyc = cyc; pc = {m.group(1)}; goto dispatch;" + line[m.end():]
                lines.append(line)
            lines.append("    }")
        lines.append("}")
        return "\n".join(lines)

    @staticmethod
    def localize_ready(func):
        """Ready cycles a block touches become locals (loaded at entry, stored back before every return): kept in
        registers instead of a store per written lane and a store-forwarded load per check."""
        pat = re.compile(r"c\.(vfRdy\[(\d+)\]\[(\d)\]|viRdy\[(\d+)\]|accRdy\[(\d)\])")
        names = {}
        written = set()

        def local(m):
            if m.group(2) is not None:
                n = f"rv{m.group(2)}_{m.group(3)}"
            elif m.group(4) is not None:
                n = f"ri{m.group(4)}"
            else:
                n = f"ra{m.group(5)}"
            names[n] = "c." + m.group(1)
            return n

        body = []
        for i, line in enumerate(func):
            if i < 2 or line == "}":
                body.append(line)
                continue
            new = pat.sub(local, line)
            for n in names:
                if (n + " = cyc") in new:
                    written.add(n)
            body.append(new)
        if not names:
            return func
        # Only the ones a check reads need their entry value; written-only ones are always written before the
        # block's normal exits (an early exit is an abort or the program's end, after which they are never read).
        read = set()
        for line in body:
            for n in names:
                if ("(" + n + " > cyc)") in line:
                    read.add(n)
        decl = ["    uint64_t " + ", ".join((f"{n} = {src}" if n in read else f"{n} = 0") for n, src in sorted(names.items())) + ";"]
        flush = " ".join(f"{names[n]} = {n};" for n in sorted(written))
        out = body[:2] + decl
        for line in body[2:]:
            if flush and "return" in line:
                stripped = line.lstrip()
                out.append(line[:len(line) - len(stripped)] + flush + " " + stripped)
            else:
                out.append(line)
        return out

    @staticmethod
    def vf_writeback(ind, reg, dest, lat, src):
        """Writes the dest lanes of src into VF reg as one vector store: per-lane stores followed by the next
        pair's 16-byte load of the register failed store-to-load forwarding (a stall on nearly every pair)."""
        lanes = lanes_of(dest)
        if not lanes:
            return []
        value = f"_mm_load_ps({src})"
        if len(lanes) < 4:
            imm = sum(1 << k for k in lanes)
            value = f"_mm_blend_ps(_mm_loadu_ps(st.vf[{reg}]), {value}, {imm})"
        lines = [f"{ind}        _mm_storeu_ps(st.vf[{reg}], {value});"]
        lines.append(f"{ind}        " + " ".join(f"c.vfRdy[{reg}][{k}] = cyc + {lat};" for k in lanes))
        return lines

    def pair_at(self, pc):
        lo, up = struct.unpack_from("<II", self.code, pc)
        return Pair(pc, lo, up)

    def block_starts(self):
        """Pcs where control can arrive other than by falling through: block boundaries and dispatch targets."""
        targets = {0}
        for pc in range(0, 0x4000, 8):
            p = self.pair_at(pc)
            if p.ebit:
                targets.add((pc + 16) & 0x3FFF)
            if p.ibit:
                continue
            w = p.lower
            op = (w >> 25) & 0x7F
            if op in (0x20, 0x21, 0x28, 0x29, 0x2C, 0x2D, 0x2E, 0x2F):
                targets.add((pc + 8 + imm11(w) * 8) & 0x3FFF)
                targets.add((pc + 16) & 0x3FFF)
            if op in (0x24, 0x25):
                targets.add((pc + 16) & 0x3FFF)
            if op == 0x08 and ((w >> 11) & 15) == 0:  # iaddiu vi, vi0, imm: possible jump address for JR
                imm15 = (w & 0x7FF) | ((w >> 10) & 0x7800)
                if imm15 * 8 < 0x4000:
                    targets.add(imm15 * 8)
        return targets

    def classify(self, pc):
        """(pushes a MAC/STATUS flag entry, reads MAC, ends the straight line (branch), E-bit) for the pair at pc."""
        p = self.pair_at(pc)
        tmp = []
        saved, self.noflag = self.noflag, set()
        try:
            self.upper(p, tmp)
        except Exception:
            tmp = []
        self.noflag = saved
        text = "\n".join(tmp)
        pushes = ("vu1rc::fmacvFast<" in text or "vu1rc::fmacvRelaxed<" in text or "vu1rc::fmacv<" in text or "vu1rc::fmac<" in text) and ((p.up >> 21) & 0xF) != 0
        reader = branch = False
        if not p.ibit:
            op = (p.lower >> 25) & 0x7F
            reader = op in (0x18, 0x1A, 0x1B)  # FMEQ / FMAND / FMOR (STATUS readers and FSSET are unsupported)
            branch = op in (0x20, 0x21, 0x24, 0x25, 0x28, 0x29, 0x2C, 0x2D, 0x2E, 0x2F)
        return pushes, reader, branch, p.ebit

    def compute_noflag(self, targets):
        """FMACs whose flag entry nothing can observe. Along a straight line of pairs (entered only at its start), an
        FMAC's MAC/STATUS are visible from 4 cycles after it until 4 cycles after the next FMAC; every pair takes at
        least a cycle, so if no MAC reader sits between it and 3 pairs past the next FMAC, and that window stays on
        the line, its entry can be dropped: the next FMAC overwrites MAC and the current STATUS bits, and its sticky
        bits are folded into that FMAC's entry (Vu1Rc::foldSticky). A pair on several lines must qualify on all."""
        cache = {}

        def cls(pc):
            if pc not in cache:
                cache[pc] = self.classify(pc)
            return cache[pc]

        verdicts = {}
        for start in sorted(targets):
            line, pc = [], start
            while True:
                line.append(pc)
                _, _, branch, ebit = cls(pc)
                if ebit or branch:
                    line.append((pc + 8) & 0x3FFF)  # E-bit successor or delay slot
                    break
                pc += 8
                if pc >= 0x4000 or pc in targets:
                    break
            info = [cls(x) for x in line]
            pushers = [i for i, f in enumerate(info) if f[0]]
            for n, a in enumerate(pushers):
                ok = False
                if n + 1 < len(pushers):
                    b = pushers[n + 1]
                    ok = b + 3 <= len(line) - 1 and not any(info[k][1] for k in range(a + 1, b + 4))
                verdicts.setdefault(line[a], []).append(ok)
        self.noflag = {pc for pc, v in verdicts.items() if all(v)}
        return len(self.noflag), len(verdicts)

    def compute_noflag_fast(self, targets):
        """Keeps a flag entry only for FMACs whose MAC/STATUS some observer can see. Observers: MAC readers, the
        E-bit delay slot (flags carry into the next program) and JR/JALR (their targets' predecessors are unknown).
        From each observer, every backward path keeps the pushers it meets until it has passed one at least 4
        pairs back: that one has committed whatever the stalls (every pair takes >= 1 cycle) and hides all older
        ones. Predecessors: pc - 8 always (a superset is only more conservative) and each branch's delay slot for
        its target. Dropped FMACs fold their sticky bits into the next kept entry (Vu1Rc::foldSticky)."""
        cache = {}

        def cls(pc):
            if pc not in cache:
                cache[pc] = self.classify(pc)
            return cache[pc]

        preds = {}
        observers = []
        for pc in range(0, 0x4000, 8):
            p = self.pair_at(pc)
            pushes, reader, branch, ebit = cls(pc)
            if reader:
                observers.append(pc)
            if ebit:
                observers.append((pc + 8) & 0x3FFF)
            if p.ibit:
                continue
            op = (p.lower >> 25) & 0x7F
            if op in (0x24, 0x25):
                observers.append((pc + 8) & 0x3FFF)
            if op in (0x20, 0x21, 0x28, 0x29, 0x2C, 0x2D, 0x2E, 0x2F):
                preds.setdefault((pc + 8 + imm11(p.lower) * 8) & 0x3FFF, set()).add((pc + 8) & 0x3FFF)
        keep = set()
        for obs in observers:
            # state: (pc, distance in pairs back from the observer, capped at 4)
            seen = set()
            stack = [(obs, 0)]
            while stack:
                pc, d = stack.pop()
                if (pc, d) in seen:
                    continue
                seen.add((pc, d))
                if d > 0 and cls(pc)[0]:
                    keep.add(pc)
                    if d >= 4:
                        continue
                nd = min(d + 1, 4)
                prev = [pc - 8] if pc >= 8 else []
                for q in prev + sorted(preds.get(pc, ())):
                    stack.append((q, nd))
        pushers = {pc for pc in range(0, 0x4000, 8) if cls(pc)[0]}
        self.noflag = pushers - keep
        return len(self.noflag), len(pushers)

    def generate(self, name):
        """One C++ function per basic block (small frames, cyc in a register) plus a dispatch loop. A block returns
        the next pc, 0x10000 | pc when the program ended (E-bit), or anything with c.unsupported set."""
        targets = self.block_starts()
        if self.fast:
            dropped, fmacs = self.compute_noflag_fast(targets)
        else:
            dropped, fmacs = self.compute_noflag(targets)
        print(f"{name}: flag entries dropped for {dropped} of {fmacs} FMAC pairs")
        funcs = []
        cur = None

        def open_block(pc):
            nonlocal cur
            cur = [f"static __declspec(noinline) uint32_t {name}_b{pc:04x}(Vu1Rc &c, VU1State &st)", "{",
                   "    uint64_t cyc = c.cyc;",
                   "    alignas(16) float A[4] = {}, B[4] = {}, C[4] = {}, R[4] = {}, L[4] = {};",
                   "    int32_t IV = 0;",
                   "    int32_t BKV = 0;",
                   "    bool BT = false;",
                   "    uint32_t JT = 0;",
                   "    (void)A; (void)B; (void)C; (void)R; (void)L; (void)IV; (void)BKV; (void)BT; (void)JT;"]
            funcs.append(cur)

        def close_block(next_pc):
            if cur is not None:
                cur.append(f"        c.cyc = cyc; return {next_pc:#x}u;")
                cur.append("}")

        blk = self.new_blk()
        open_pc = None
        for pc in range(0, 0x4000, 8):
            p = self.pair_at(pc)
            if pc in targets:
                if open_pc is not None:
                    close_block(pc)
                open_block(pc)
                open_pc = pc
                blk = self.new_blk()
            if cur is None:
                continue  # not reachable before the first block start
            out = cur
            if p.ebit:
                inline = self.copy_blk(blk)
                lres = self.emit_pair(p, out, inline)
                q = self.pair_at((pc + 8) & 0x3FFF)
                qres = self.emit_pair(q, out, inline)
                if lres["branch"] or qres["branch"]:
                    out.append(f"        c.cyc = cyc; c.unsupported = true; st.pc = {pc:#x}u; return {pc:#x}u; // branch at E-bit")
                    continue
                out.append(f"        c.cyc = cyc; vu1rc::flush(c); st.pc = {(pc + 16) & 0x3FFF:#x}u; return 0x10000u | {(pc + 16) & 0x3FFF:#x}u;")
                blk = self.new_blk()
                continue
            lres = self.emit_pair(p, out, blk)
            br = lres["branch"]
            if not br:
                if pc + 8 >= 0x4000:
                    out.append("        c.cyc = cyc; return 0u;")
                continue
            q = self.pair_at((pc + 8) & 0x3FFF)
            if q.ebit:
                out.append(f"        c.cyc = cyc; c.unsupported = true; st.pc = {pc:#x}u; return {pc:#x}u; // E-bit in delay slot")
                continue
            inline = self.copy_blk(blk)
            qres = self.emit_pair(q, out, inline)
            if qres["branch"]:
                out.append(f"        c.cyc = cyc; c.unsupported = true; st.pc = {pc:#x}u; return {pc:#x}u; // branch in delay slot")
                continue
            kind, target, var = br
            after = (pc + 16) & 0x3FFF
            if kind == "always":
                out.append(f"        c.cyc = cyc; return {target:#x}u;")
            elif kind == "cond":
                out.append(f"        c.cyc = cyc; return {var} ? {target:#x}u : {after:#x}u;")
            else:
                out.append(f"        c.cyc = cyc; return {var};")
            blk = self.new_blk()
        if cur is not None:
            close_block(0)
        funcs = [self.localize_ready(f) for f in funcs]
        # Whole-program merge (VU1_RECOMP_MERGE=1) made MSVC give up optimizing the giant function: 7.7 -> 40 ns per
        # VU1 cycle. Kept for experiments; one function per block is the default.
        if os.environ.get("VU1_RECOMP_MERGE") == "1":
            return self.merge_blocks(name, funcs, targets)
        group_lines = int(os.environ.get("VU1_RECOMP_GROUP", "1000"))
        if group_lines > 0:
            return self.merge_groups(name, funcs, targets, group_lines)
        lines = []
        for f in funcs:
            lines.extend(f)
            lines.append("")
        lines.append(f"uint32_t {name}(Vu1Rc &c, uint32_t pc)")
        lines.append("{")
        lines.append("    VU1State &st = *c.st;")
        lines.append("    for (;;)")
        lines.append("    {")
        lines.append("        uint32_t r;")
        lines.append("        switch (pc)")
        lines.append("        {")
        for pc in sorted(targets):
            lines.append(f"        case {pc:#x}: r = {name}_b{pc:04x}(c, st); break;")
        lines.append("        default: c.unsupported = true; st.pc = pc; return pc;")
        lines.append("        }")
        lines.append("        if (c.unsupported) return st.pc;")
        lines.append("        if (r & 0x10000u) return r & 0x3FFFu;")
        lines.append("        pc = r;")
        lines.append("    }")
        lines.append("}")
        return "\n".join(lines)


def main():
    out_dir = sys.argv[1]
    images = sys.argv[2:]
    entries = []
    for path in images:
        code = open(path, "rb").read()
        if len(code) != 0x4000:
            raise SystemExit(f"{path}: expected a 16 KB image")
        h = fnv64(code)
        name = f"vu1img_{h:016x}"
        src = ['// Generated by tools/vu1_recomp.py from a VU1 microcode image of the game. Do not edit.',
               '#include "../lib/vu/vu1_recomp.h"', '',
               '#if defined(_MSC_VER)', '#pragma warning(disable: 4102 4189 4702)', '#endif', '']
        src.append(Gen(code).generate(name))
        src.append("")
        src.append(Gen(code, fast=True).generate(name + "_fast"))
        open(os.path.join(out_dir, name + ".cpp"), "w").write("\n".join(src) + "\n")
        entries.append((h, name))
        print("wrote", name)
    reg = ['// Generated by tools/vu1_recomp.py. Do not edit.', '#include "../lib/vu/vu1_recomp.h"', '']
    for h, name in entries:
        reg.append(f"uint32_t {name}(Vu1Rc &c, uint32_t pc);")
        reg.append(f"uint32_t {name}_fast(Vu1Rc &c, uint32_t pc);")
    reg.append("")
    reg.append("const Vu1RecompImage g_vu1RecompImages[] = {")
    for h, name in entries:
        reg.append(f"    {{0x{h:016x}ull, {name}, {name}_fast}},")
    if not entries:
        reg.append("    {0, nullptr, nullptr},")
    reg.append("};")
    reg.append(f"const uint32_t g_vu1RecompImageCount = {len(entries)}u;")
    open(os.path.join(out_dir, "vu1img_registry.cpp"), "w").write("\n".join(reg) + "\n")


if __name__ == "__main__":
    main()
