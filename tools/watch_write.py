"""Watchpoint de hardware em um endereco do guest: quem escreve ali?

  python tools/watch_write.py <guest_addr> [--rdram 0x...] [--seconds 60] [--max 40] [--size 4]

Se anexa ao ps2EntryRunner como depurador, liga DR0 (escrita, 1/2/4/8 bytes) em
rdram_host + guest_addr em todas as threads e, a cada disparo, registra o RIP resolvido
para nome de funcao (PDB via tools/build_game_profile.bat) e o valor escrito.
O endereco host da RAM do guest sai no log do runner: "[mem] rdram host=0x...".
"""
import argparse
import collections
import ctypes
import ctypes.wintypes as wt
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sample_profile import (k32, dbghelp, find_pid, threads_of, Symbolizer,  # noqa: E402
                            PROCESS_ALL, THREAD_ALL)

CONTEXT_DEBUG_REGISTERS = 0x100010
CONTEXT_FULL_DBG = 0x10001F  # control|integer|segments|float|debug
EXCEPTION_DEBUG_EVENT, CREATE_THREAD_DEBUG_EVENT, EXIT_PROCESS_DEBUG_EVENT = 1, 2, 5
EXCEPTION_SINGLE_STEP, EXCEPTION_BREAKPOINT = 0x80000004, 0x80000003
DBG_CONTINUE, DBG_EXCEPTION_NOT_HANDLED = 0x00010002, 0x80010001


class DEBUG_EVENT(ctypes.Structure):
    _fields_ = [("dwDebugEventCode", wt.DWORD), ("dwProcessId", wt.DWORD), ("dwThreadId", wt.DWORD),
                ("u", ctypes.c_uint64 * 21)]  # uniao alinhada em 8 (offset 16 no x64)


def ctx_buf():
    raw = (ctypes.c_byte * (1232 + 16))()
    base = (ctypes.addressof(raw) + 15) & ~15
    return raw, base


def set_dr0(tid, host_addr, size, enable=True):
    h = k32.OpenThread(THREAD_ALL, False, tid)
    if not h:
        return False
    raw, base = ctx_buf()
    ctypes.c_uint32.from_address(base + 0x30).value = CONTEXT_DEBUG_REGISTERS
    k32.SuspendThread(h)
    ok = k32.GetThreadContext(h, ctypes.c_void_p(base))
    if ok:
        ctypes.c_uint64.from_address(base + 0x48).value = host_addr  # Dr0
        len_bits = {1: 0, 2: 1, 8: 2, 4: 3}[size]
        dr7 = (1 | (1 << 16) | (len_bits << 18)) if enable else 0  # L0, RW0=01 (write), LEN0
        ctypes.c_uint64.from_address(base + 0x70).value = dr7      # Dr7
        ok = k32.SetThreadContext(h, ctypes.c_void_p(base))
    k32.ResumeThread(h)
    k32.CloseHandle(h)
    return bool(ok)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("guest_addr", type=lambda s: int(s, 0))
    ap.add_argument("--rdram", type=lambda s: int(s, 0))
    ap.add_argument("--log", default=None, help="log do runner para achar '[mem] rdram host='")
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--max", type=int, default=40)
    ap.add_argument("--size", type=int, default=4)
    ap.add_argument("--process", default="ps2EntryRunner.exe")
    a = ap.parse_args()

    rdram = a.rdram
    if rdram is None and a.log:
        m = re.search(r"\[mem\] rdram host=0x([0-9a-f]+)", open(a.log, errors="replace").read())
        rdram = int(m.group(1), 16) if m else None
    if rdram is None:
        sys.exit("informe --rdram ou --log com a linha '[mem] rdram host='")
    pid = find_pid(a.process)
    if not pid:
        sys.exit(f"{a.process} nao esta rodando")
    host = rdram + (a.guest_addr & 0x01FFFFFF)

    if not k32.DebugActiveProcess(pid):
        sys.exit(f"DebugActiveProcess falhou: {ctypes.get_last_error()}")
    k32.DebugSetProcessKillOnExit(False)
    hproc = k32.OpenProcess(PROCESS_ALL, False, pid)
    sym = Symbolizer(hproc)

    armed = set()
    hits = collections.Counter()
    shown = 0
    ev = DEBUG_EVENT()
    end = time.time() + a.seconds
    try:
        next_arm = 0.0
        while time.time() < end and shown < a.max:
            # o runtime troca de thread do guest lancando excecoes C++: chegam milhares de eventos
            # por segundo, entao arma as threads periodicamente em vez de esperar ociosidade
            if time.time() >= next_arm:
                for tid in threads_of(pid):
                    if tid not in armed and set_dr0(tid, host, a.size):
                        armed.add(tid)
                next_arm = time.time() + 0.5
            if not k32.WaitForDebugEvent(ctypes.byref(ev), 200):
                continue
            cont = DBG_CONTINUE
            if ev.dwDebugEventCode == EXCEPTION_DEBUG_EVENT:
                code = ctypes.c_uint32.from_buffer(ev.u, 0).value
                if code == EXCEPTION_SINGLE_STEP:
                    h = k32.OpenThread(THREAD_ALL, False, ev.dwThreadId)
                    raw, base = ctx_buf()
                    ctypes.c_uint32.from_address(base + 0x30).value = CONTEXT_FULL_DBG
                    k32.GetThreadContext(h, ctypes.c_void_p(base))
                    rip = ctypes.c_uint64.from_address(base + 0xF8).value
                    ctypes.c_uint64.from_address(base + 0x68).value = 0  # limpa Dr6
                    k32.SetThreadContext(h, ctypes.c_void_p(base))
                    k32.CloseHandle(h)
                    val = ctypes.c_uint32()
                    k32.ReadProcessMemory(hproc, ctypes.c_void_p(host), ctypes.byref(val), 4, None)
                    name = sym.name(rip)
                    hits[name] += 1
                    if hits[name] <= 3:
                        print(f"write 0x{val.value:08x} by {name} (rip 0x{rip:x}, thread {ev.dwThreadId})", flush=True)
                        # pilha heuristica: valores na pilha que resolvem para funcoes conhecidas
                        rsp = ctypes.c_uint64.from_address(base + 0x98).value
                        stack = (ctypes.c_uint64 * 256)()
                        k32.ReadProcessMemory(hproc, ctypes.c_void_p(rsp), stack, ctypes.sizeof(stack), None)
                        frames = []
                        for v in stack:
                            if 0x7ff000000000 <= v < 0x7fffffffffff:
                                n = sym.name(v)
                                if not n.startswith("??") and n not in frames:
                                    frames.append(n)
                            if len(frames) >= 10:
                                break
                        print("    stack: " + " <- ".join(frames), flush=True)
                        shown += 1
                elif code != EXCEPTION_BREAKPOINT:
                    cont = DBG_EXCEPTION_NOT_HANDLED
            elif ev.dwDebugEventCode == CREATE_THREAD_DEBUG_EVENT:
                # arma na criacao: threads curtas escrevem antes do proximo ciclo de 0,5 s
                if set_dr0(ev.dwThreadId, host, a.size):
                    armed.add(ev.dwThreadId)
            elif ev.dwDebugEventCode == EXIT_PROCESS_DEBUG_EVENT:
                break
            k32.ContinueDebugEvent(ev.dwProcessId, ev.dwThreadId, cont)
    finally:
        # desliga o watchpoint antes de soltar: sem depurador, o disparo derrubaria o processo
        for tid in threads_of(pid):
            set_dr0(tid, 0, 4, enable=False)
        k32.DebugActiveProcessStop(pid)
    print(f"threads armadas: {len(armed)}; host 0x{host:x}")
    print("resumo:")
    for name, n in hits.most_common(20):
        print(f"  {n:6d}  {name}")


if __name__ == "__main__":
    main()
