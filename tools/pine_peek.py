"""Reads EE memory from a running PCSX2 through PINE (IPC, TCP 127.0.0.1:<slot>).

  python tools/pine_peek.py [--slot 28011] [--every 1.0] [--seconds 600] addr[/len] [addr[/len] ...]

Prints one line per sample with the words at each address (hex), plus the PCSX2 status.
Used to compare the emulator's game state with the recompiled runtime (PS2X_WATCH has the same format).
"""
import argparse
import socket
import struct
import time

MSG_READ32 = 2
MSG_STATUS = 15


class Pine:
    def __init__(self, slot):
        self.s = socket.create_connection(("127.0.0.1", slot), timeout=5)

    def _call(self, payload):
        self.s.sendall(struct.pack("<I", len(payload) + 4) + payload)
        head = self._recv(4)
        size = struct.unpack("<I", head)[0]
        body = self._recv(size - 4)
        if body[0] != 0:
            raise IOError("PINE error")
        return body[1:]

    def _recv(self, n):
        out = b""
        while len(out) < n:
            chunk = self.s.recv(n - len(out))
            if not chunk:
                raise IOError("PINE closed")
            out += chunk
        return out

    def read32(self, addr):
        return struct.unpack("<I", self._call(struct.pack("<BI", MSG_READ32, addr)))[0]

    def status(self):
        return struct.unpack("<I", self._call(struct.pack("<B", MSG_STATUS)))[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slot", type=int, default=28011)
    ap.add_argument("--every", type=float, default=1.0)
    ap.add_argument("--seconds", type=float, default=600)
    ap.add_argument("spec", nargs="+")
    a = ap.parse_args()
    specs = []
    for s in a.spec:
        addr, _, ln = s.partition("/")
        specs.append((int(addr, 16), int(ln, 16) if ln else 4))
    p = Pine(a.slot)
    t0 = time.time()
    last = None
    while time.time() - t0 < a.seconds:
        parts = []
        for addr, ln in specs:
            words = [p.read32(addr + i) for i in range(0, ln, 4)]
            parts.append(f"{addr:#x}: " + " ".join(f"{w:08x}" for w in words))
        line = " | ".join(parts)
        if line != last:
            print(f"t={time.time() - t0:7.1f}s status={p.status()} {line}", flush=True)
            last = line
        time.sleep(a.every)


if __name__ == "__main__":
    main()
