"""Compares two snapshots pairs of EE memory (reference emulator vs recompiled runtime).

  python tools/state_diff.py <base_hex> <ref_a.bin> <ref_b.bin> <ours_a.bin> <ours_b.bin> [--all]

Lists words that are stable inside each run (a == b) but differ between the runs. By default it hides
pairs where both values look like heap/stack pointers (0x00100000-0x02000000), which differ naturally.
"""
import struct
import sys


def words(path):
    d = open(path, "rb").read()
    return struct.unpack("<%dI" % (len(d) // 4), d)


def is_ptr(v):
    return 0x00100000 <= v < 0x02000000


def main():
    base = int(sys.argv[1], 16)
    ra, rb, oa, ob = (words(p) for p in sys.argv[2:6])
    show_all = "--all" in sys.argv
    n = 0
    for i in range(min(len(ra), len(oa))):
        if ra[i] != rb[i] or oa[i] != ob[i] or ra[i] == oa[i]:
            continue
        if not show_all and is_ptr(ra[i]) and is_ptr(oa[i]):
            continue
        print(f"{base + i * 4:#010x}  ref={ra[i]:08x}  ours={oa[i]:08x}")
        n += 1
    print(f"{n} differing stable words")


if __name__ == "__main__":
    main()
