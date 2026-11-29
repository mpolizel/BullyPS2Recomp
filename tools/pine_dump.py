"""Dumps an EE memory range from PCSX2 (PINE) when a condition holds, twice, for state comparison.

  python tools/pine_dump.py <out_prefix> <start> <len> [--when addr=value,...] [--gap 1.0] [--slot 28011]

Waits until every addr in --when reads the given 32-bit value, then writes <out_prefix>_a.bin and,
--gap seconds later, <out_prefix>_b.bin (raw little-endian words). See tools/state_diff.py.
"""
import argparse
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pine_peek import Pine  # noqa: E402


def dump(p, start, length):
    return b"".join(struct.pack("<I", p.read32(start + i)) for i in range(0, length, 4))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("start")
    ap.add_argument("length")
    ap.add_argument("--when", default="")
    ap.add_argument("--gap", type=float, default=1.0)
    ap.add_argument("--slot", type=int, default=28011)
    ap.add_argument("--timeout", type=float, default=900)
    a = ap.parse_args()
    start, length = int(a.start, 16), int(a.length, 16)
    conds = [(int(k, 16), int(v, 16)) for k, v in (c.split("=") for c in a.when.split(",") if c)]
    p = Pine(a.slot)
    t0 = time.time()
    while conds and not all(p.read32(k) == v for k, v in conds):
        if time.time() - t0 > a.timeout:
            raise SystemExit("condition never met")
        time.sleep(0.05)
    print(f"condition met after {time.time() - t0:.1f}s", flush=True)
    open(a.out + "_a.bin", "wb").write(dump(p, start, length))
    time.sleep(a.gap)
    open(a.out + "_b.bin", "wb").write(dump(p, start, length))
    print("dumped", flush=True)


if __name__ == "__main__":
    main()
