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
dbghelp = ctypes.WinDLL("dbghelp", use_last_error=True)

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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--process", default="ps2EntryRunner.exe")
    ap.add_argument("--seconds", type=float, default=20)
    ap.add_argument("--rate", type=int, default=1000)
    ap.add_argument("--top", type=int, default=40)
    a = ap.parse_args()

    pid = find_pid(a.process)
    if not pid:
        sys.exit(f"{a.process} nao esta rodando")
    hproc = k32.OpenProcess(PROCESS_ALL, False, pid)
    tid, hthr = busiest_thread(pid)
    sym = Symbolizer(hproc)

    ctx = (ctypes.c_byte * (1232 + 16))()
    base = (ctypes.addressof(ctx) + 15) & ~15
    ctypes.c_uint32.from_address(base + 0x30).value = CONTEXT_CONTROL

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
    for rip, n in rips.items():
        funcs[sym.name(rip)] += n
    print(f"pid {pid} thread {tid}: {samples} amostras em {a.seconds:.0f} s")
    for name, n in funcs.most_common(a.top):
        print(f"{100.0 * n / max(1, samples):6.2f}%  {n:6d}  {name}")


if __name__ == "__main__":
    main()
