"""Profiler por amostragem para o ps2EntryRunner (Windows, sem dependencias).

  python tools/sample_profile.py [--seconds 20] [--rate 1000] [--top 40] [--process ps2EntryRunner.exe]

Acha o processo, escolhe a thread com mais CPU (a que executa o jogo), e N vezes por segundo
a pausa, le o RIP e a retoma. Os enderecos sao resolvidos para nomes de funcao pela DbgHelp
usando o PDB ao lado do .exe (gere com tools/build_game_profile.bat: link com /DEBUG).
Imprime as funcoes mais amostradas (tempo "proprio", sem pilha).
"""
import argparse
import collections
import ctypes
import ctypes.wintypes as wt
import os
import sys
import time

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
# The Debugging Tools' dbghelp reads current PDBs (line tables included); the system one may be older.
_DBGHELP_CANDIDATES = ["C:/Program Files (x86)/Windows Kits/10/Debuggers/x64/dbghelp.dll", "dbghelp"]
dbghelp = None
for _cand in _DBGHELP_CANDIDATES:
    try:
        dbghelp = ctypes.WinDLL(_cand, use_last_error=True)
        break
    except OSError:
        continue

TH32CS_SNAPPROCESS, TH32CS_SNAPTHREAD = 0x2, 0x4
PROCESS_ALL = 0x1F0FFF
THREAD_ALL = 0x1F03FF
CONTEXT_CONTROL = 0x100001


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wt.DWORD),
                ("cntThreads", wt.DWORD), ("th32ParentProcessID", wt.DWORD),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", wt.DWORD), ("szExeFile", ctypes.c_wchar * 260)]


class THREADENTRY32(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ThreadID", wt.DWORD),
                ("th32OwnerProcessID", wt.DWORD), ("tpBasePri", ctypes.c_long),
                ("tpDeltaPri", ctypes.c_long), ("dwFlags", wt.DWORD)]


def find_pid(name):
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    e = PROCESSENTRY32W(); e.dwSize = ctypes.sizeof(e)
    ok = k32.Process32FirstW(snap, ctypes.byref(e))
    while ok:
        if e.szExeFile.lower() == name.lower():
            k32.CloseHandle(snap)
            return e.th32ProcessID
        ok = k32.Process32NextW(snap, ctypes.byref(e))
    k32.CloseHandle(snap)
    return None


def threads_of(pid):
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0)
    e = THREADENTRY32(); e.dwSize = ctypes.sizeof(e)
    out = []
    ok = k32.Thread32First(snap, ctypes.byref(e))
    while ok:
        if e.th32OwnerProcessID == pid:
            out.append(e.th32ThreadID)
        ok = k32.Thread32Next(snap, ctypes.byref(e))
    k32.CloseHandle(snap)
    return out


def thread_cpu(h):
    c, x, k, u = wt.FILETIME(), wt.FILETIME(), wt.FILETIME(), wt.FILETIME()
    k32.GetThreadTimes(h, ctypes.byref(c), ctypes.byref(x), ctypes.byref(k), ctypes.byref(u))
    return ((k.dwHighDateTime << 32) | k.dwLowDateTime) + ((u.dwHighDateTime << 32) | u.dwLowDateTime)


def busiest_thread(pid, window=1.0):
    hs = {}
    for tid in threads_of(pid):
        h = k32.OpenThread(THREAD_ALL, False, tid)
        if h:
            hs[tid] = (h, thread_cpu(h))
    time.sleep(window)
    best = max(hs, key=lambda t: thread_cpu(hs[t][0]) - hs[t][1])
    for tid, (h, _) in hs.items():
        if tid != best:
            k32.CloseHandle(h)
    return best, hs[best][0]


class Symbolizer:
    def __init__(self, hproc):
        self.h = hproc
        dbghelp.SymSetOptions(0x2 | 0x4 | 0x10)  # UNDNAME | DEFERRED_LOADS | LOAD_LINES off-ish
        if not dbghelp.SymInitializeW(hproc, None, True):
            raise OSError(ctypes.get_last_error(), "SymInitialize")
        self.buf = ctypes.create_string_buffer(88 + 1024)
        self.cache = {}

    def name(self, addr):
        if addr in self.cache:
            return self.cache[addr]
        ctypes.memset(self.buf, 0, len(self.buf))
        ctypes.c_uint32.from_buffer(self.buf, 0).value = 88       # SizeOfStruct
        ctypes.c_uint32.from_buffer(self.buf, 80).value = 1000    # MaxNameLen
        disp = ctypes.c_uint64()
        if dbghelp.SymFromAddr(self.h, ctypes.c_uint64(addr), ctypes.byref(disp), self.buf):
            nlen = ctypes.c_uint32.from_buffer(self.buf, 76).value
            n = self.buf.raw[84:84 + nlen].decode("ascii", "replace")
        else:
            n = f"?? 0x{addr:x}"
        self.cache[addr] = n
        return n


def named_thread(pid, name):
    k32.GetThreadDescription.argtypes = [wt.HANDLE, ctypes.POINTER(ctypes.c_wchar_p)]
    for tid in threads_of(pid):
        h = k32.OpenThread(THREAD_ALL, False, tid)
        if not h:
            continue
        desc = ctypes.c_wchar_p()
        k32.GetThreadDescription(h, ctypes.byref(desc))
        if (desc.value or "") == name:
            return tid, h
        k32.CloseHandle(h)
    sys.exit(f"thread {name} nao encontrada")


def threads_mode(pid, seconds):
    k32.GetThreadDescription.argtypes = [wt.HANDLE, ctypes.POINTER(ctypes.c_wchar_p)]
    hs = {}
    for tid in threads_of(pid):
        h = k32.OpenThread(THREAD_ALL, False, tid)
        if h:
            hs[tid] = (h, thread_cpu(h))
    time.sleep(seconds)
    rows = []
    for tid, (h, before) in hs.items():
        name = ctypes.c_wchar_p()
        k32.GetThreadDescription(h, ctypes.byref(name))
        rows.append(((thread_cpu(h) - before) / (seconds * 1e7) * 100.0, tid, name.value or ""))
    for pct, tid, name in sorted(rows, reverse=True)[:16]:
        print(f"{pct:6.1f}%  {tid:6}  {name}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--process", default="ps2EntryRunner.exe")
    ap.add_argument("--seconds", type=float, default=20)
    ap.add_argument("--rate", type=int, default=1000)
    ap.add_argument("--top", type=int, default=40)
    ap.add_argument("--stacks", action="store_true",
                    help="caminha a pilha (StackWalk64) e agrega as cadeias de funcoes do jogo (FUN_/entry_/ovl_)")
    ap.add_argument("--hoststacks", default="", help="com --stacks: agrega as cadeias de funcoes do runtime das amostras cuja funcao mais interna contem este texto (* = todas)")
    ap.add_argument("--inclusive", action="store_true", help="com --stacks: tempo inclusivo por funcao (amostras em que ela aparece em qualquer ponto da pilha)")
    ap.add_argument("--map", default="", help="arquivo .map do link (/MAP): resolve os enderecos com as funcoes estaticas tambem")
    ap.add_argument("--lines", default="", help="linhas de codigo-fonte mais amostradas das funcoes cujo nome contem este texto")
    ap.add_argument("--name", default="", help="amostra a thread com este nome (GetThreadDescription) em vez da mais ocupada")
    ap.add_argument("--threads", action="store_true", help="so lista o uso de CPU por thread (com nome) e sai")
    a = ap.parse_args()

    pid = find_pid(a.process)
    if a.threads and pid:
        return threads_mode(pid, a.seconds)
    if not pid:
        sys.exit(f"{a.process} nao esta rodando")
    hproc = k32.OpenProcess(PROCESS_ALL, False, pid)
    tid, hthr = busiest_thread(pid) if not a.name else named_thread(pid, a.name)
    sym = Symbolizer(hproc)

    ctx = (ctypes.c_byte * (1232 + 16))()
    base = (ctypes.addressof(ctx) + 15) & ~15
    ctypes.c_uint32.from_address(base + 0x30).value = CONTEXT_CONTROL

    if a.stacks:
        return stacks_mode(a, pid, hproc, tid, hthr, sym)
    rips = collections.Counter()
    end = time.perf_counter() + a.seconds
    period = 1.0 / a.rate
    samples = 0
    while time.perf_counter() < end:
        if k32.SuspendThread(hthr) != 0xFFFFFFFF:
            ctypes.c_uint32.from_address(base + 0x30).value = CONTEXT_CONTROL
            if k32.GetThreadContext(hthr, ctypes.c_void_p(base)):
                rips[ctypes.c_uint64.from_address(base + 0xF8).value] += 1
                samples += 1
            k32.ResumeThread(hthr)
        time.sleep(period)

    funcs = collections.Counter()
    if a.map:
        import bisect, re
        entries = []
        preferred = 0x140000000
        pat = re.compile(r"^\s*[0-9a-fA-F]{4}:[0-9a-fA-F]{8}\s+(\S+)\s+([0-9a-fA-F]{16})")
        for line in open(a.map, encoding="ascii", errors="replace"):
            if "Preferred load address is" in line:
                preferred = int(line.split()[-1], 16)
            m = pat.match(line)
            if m:
                entries.append((int(m.group(2), 16), m.group(1)))
        entries.sort()
        addrs = [e[0] for e in entries]
        get_base = dbghelp.SymGetModuleBase64
        get_base.restype = ctypes.c_uint64
        get_base.argtypes = [wt.HANDLE, ctypes.c_uint64]
        for rip, n in rips.items():
            base = get_base(hproc, rip)
            name = None
            if base:
                va = rip - base + preferred
                i = bisect.bisect_right(addrs, va) - 1
                if i >= 0:
                    name = entries[i][1]
            funcs[name or sym.name(rip)] += n
    else:
        for rip, n in rips.items():
            funcs[sym.name(rip)] += n
    print(f"pid {pid} thread {tid}: {samples} amostras em {a.seconds:.0f} s")
    for name, n in funcs.most_common(a.top):
        print(f"{100.0 * n / max(1, samples):6.2f}%  {n:6d}  {name}")
    if a.lines:
        # IMAGEHLP_LINE64 (x64): SizeOfStruct@0, Key@8, LineNumber@16, FileName@24, Address@32; 40 bytes.
        get_line = dbghelp.SymGetLineFromAddr64
        get_line.argtypes = [wt.HANDLE, ctypes.c_uint64, ctypes.POINTER(wt.DWORD), ctypes.c_void_p]
        line_buf = (ctypes.c_byte * 40)()
        lines = collections.Counter()
        total = 0
        for rip, n in rips.items():
            if a.lines not in sym.name(rip):
                continue
            total += n
            ctypes.memset(line_buf, 0, 40)
            ctypes.c_uint32.from_buffer(line_buf, 0).value = 40
            disp = wt.DWORD()
            if get_line(hproc, rip, ctypes.byref(disp), ctypes.addressof(line_buf)):
                number = ctypes.c_uint32.from_buffer(line_buf, 16).value
                fname = ctypes.c_char_p(ctypes.c_uint64.from_buffer(line_buf, 24).value).value.decode("ascii", "replace")
                lines[(fname, number)] += n
            else:
                lines[("?", 0)] += n
        cache = {}
        print(f"== linhas ({total} amostras em funcoes com '{a.lines}')")
        for (fname, number), n in lines.most_common(a.top):
            if fname not in cache:
                try:
                    cache[fname] = open(fname, encoding="utf-8", errors="replace").read().splitlines()
                except OSError:
                    cache[fname] = []
            src = cache[fname][number - 1].strip() if 0 < number <= len(cache[fname]) else ""
            print(f"{100.0 * n / max(1, total):6.2f}%  {os.path.basename(fname)}:{number}  {src[:110]}")


GUEST_PREFIXES = ("FUN_", "entry_", "ovl_", "thunk_")


def stacks_mode(a, pid, hproc, tid, hthr, sym):
    CONTEXT_FULL = 0x10000B
    ctx = (ctypes.c_byte * (1232 + 16))()
    base = (ctypes.addressof(ctx) + 15) & ~15
    frame = (ctypes.c_byte * 512)()
    walk = dbghelp.StackWalk64
    walk.argtypes = [wt.DWORD, wt.HANDLE, wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                     ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
    fta = ctypes.cast(dbghelp.SymFunctionTableAccess64, ctypes.c_void_p)
    gmb = ctypes.cast(dbghelp.SymGetModuleBase64, ctypes.c_void_p)
    chains = collections.Counter()
    self_guest = collections.Counter()
    end = time.perf_counter() + a.seconds
    samples = 0
    while time.perf_counter() < end:
        if k32.SuspendThread(hthr) == 0xFFFFFFFF:
            continue
        try:
            ctypes.c_uint32.from_address(base + 0x30).value = CONTEXT_FULL
            if not k32.GetThreadContext(hthr, ctypes.c_void_p(base)):
                continue
            ctypes.memset(frame, 0, 512)
            fb = ctypes.addressof(frame)
            for off, reg in ((0, 0xF8), (32, 0xA0), (48, 0x98)):
                ctypes.c_uint64.from_address(fb + off).value = ctypes.c_uint64.from_address(base + reg).value
                ctypes.c_uint32.from_address(fb + off + 12).value = 3  # AddrModeFlat
            pcs = []
            for _ in range(96):
                if not walk(0x8664, hproc, hthr, fb, base, None, fta, gmb, None):
                    break
                pc = ctypes.c_uint64.from_address(fb).value
                if pc == 0:
                    break
                pcs.append(pc)
        finally:
            k32.ResumeThread(hthr)
        samples += 1
        names = [sym.name(pc).split("_0x")[0] for pc in pcs]
        if a.inclusive:
            for n in set(names):
                chains[n] += 1
            time.sleep(1.0 / a.rate)
            continue
        if a.hoststacks:
            if names and (a.hoststacks == "*" or a.hoststacks in names[0]):
                host = [n for n in names if not n.startswith(GUEST_PREFIXES)][:10]
                chains[" <- ".join(host)] += 1
            time.sleep(1.0 / a.rate)
            continue
        guest = [n for n in names if n.startswith(GUEST_PREFIXES)]
        if guest:
            self_guest[guest[0]] += 1
            chains[" <- ".join(guest[:12])] += 1
        time.sleep(1.0 / a.rate)
    print(f"pid {pid} thread {tid}: {samples} amostras (pilha) em {a.seconds:.0f} s")
    print("== funcao do jogo mais interna")
    for n, c in self_guest.most_common(a.top):
        print(f"{100.0 * c / max(1, samples):6.2f}%  {n}")
    print("== cadeias (mais interna <- chamadores)")
    for n, c in chains.most_common(a.top):
        print(f"{100.0 * c / max(1, samples):6.2f}%  {n}")


if __name__ == "__main__":
    main()
