"""Samples EE memory and hardware registers from a running PCSX2 through PINE (Settings > Advanced > PINE).

  python tools/pine_sample.py <seconds> [interval_ms=5] [slot=28011] > out.txt

Prints one line per sample: elapsed ms, then each watched address as hex. Used to compare what Bully's DMA ring
handler sees in PCSX2 with ps2xRuntime (docs/NOTES.md, "Travamento a ~9 vps").
"""
import socket
import struct
import sys
import time

# Bully (SLUS 212.69), gp = 0x5e77f0: per-frame DMA ring cur/end, busy byte; DMA and GIF/VIF1 status registers.
WATCH = [
    ("cur", 0x005E5920, 4),
    ("end", 0x005E5924, 4),
    ("busy", 0x005E5918, 1),
    ("gifstat", 0x10003020, 4),
    ("gifmode", 0x10003010, 4),
    ("d1chcr", 0x10009000, 4),
    ("d2chcr", 0x1000A000, 4),
    ("vif1stat", 0x10003C00, 4),
]

OP_READ8, OP_READ32 = 0, 2


def request(sock, payload):
    sock.sendall(struct.pack("<I", len(payload) + 4) + payload)
    head = b""
    while len(head) < 4:
        chunk = sock.recv(4 - len(head))
        if not chunk:
            raise ConnectionError("PINE closed")
        head += chunk
    size = struct.unpack("<I", head)[0]
    body = b""
    while len(body) < size - 4:
        chunk = sock.recv(size - 4 - len(body))
        if not chunk:
            raise ConnectionError("PINE closed")
        body += chunk
    if body[0] != 0:
        return None
    return body[1:]


def read(sock, addr, size):
    op = OP_READ8 if size == 1 else OP_READ32
    data = request(sock, struct.pack("<BI", op, addr))
    if data is None:
        return None
    return data[0] if size == 1 else struct.unpack("<I", data[:4])[0]


def main():
    seconds = float(sys.argv[1])
    interval = float(sys.argv[2]) / 1000.0 if len(sys.argv) > 2 else 0.005
    slot = int(sys.argv[3]) if len(sys.argv) > 3 else 28011
    sock = socket.create_connection(("127.0.0.1", slot), timeout=5)
    print("ms " + " ".join(name for name, _, _ in WATCH) + " entry0 entry1", flush=True)
    start = time.time()
    while time.time() - start < seconds:
        values = [read(sock, addr, size) for _, addr, size in WATCH]
        cur = values[0] or 0
        entry = [read(sock, (cur & 0x1FFFFFF) + off, 4) if cur else None for off in (0, 4)]
        fields = [("-" if v is None else f"{v:x}") for v in values + entry]
        print(f"{int((time.time() - start) * 1000)} " + " ".join(fields), flush=True)
        time.sleep(interval)


if __name__ == "__main__":
    main()
