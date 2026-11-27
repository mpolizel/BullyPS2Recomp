"""Extrai uma ISO de PS2 (ISO9660) para uma pasta, sem montar e sem dependencias.

  python tools/extract_iso.py <jogo.iso> <pasta_destino> [--only SLUS_212.69,OLF]

Le o Primary Volume Descriptor (setor 16), percorre os directory records e copia
cada arquivo em blocos. Nomes perdem o sufixo ";1". Imprime "@progress <bytes> <total>"
para o launcher acompanhar.
"""
import argparse
import os
import struct
import sys

SECTOR = 2048
CHUNK = 8 * 1024 * 1024


def read_sector(f, lba, count=1):
    f.seek(lba * SECTOR)
    return f.read(count * SECTOR)


def parse_dir_records(data):
    """Gera (nome, lba, tamanho, is_dir) para os records de um extent de diretorio."""
    pos = 0
    while pos < len(data):
        rec_len = data[pos]
        if rec_len == 0:
            # records nao cruzam setor: pula para o proximo
            pos = (pos // SECTOR + 1) * SECTOR
            continue
        lba = struct.unpack_from("<I", data, pos + 2)[0]
        size = struct.unpack_from("<I", data, pos + 10)[0]
        flags = data[pos + 25]
        name_len = data[pos + 32]
        raw = data[pos + 33:pos + 33 + name_len]
        pos += rec_len
        if raw in (b"\x00", b"\x01"):
            continue  # "." e ".."
        name = raw.decode("ascii", "replace").split(";")[0].rstrip(".")
        yield name, lba, size, bool(flags & 0x02)


def walk(f, lba, size, prefix=""):
    data = read_sector(f, lba, (size + SECTOR - 1) // SECTOR)[:size]
    for name, c_lba, c_size, is_dir in parse_dir_records(data):
        path = prefix + name
        if is_dir:
            yield path, None, None, True
            yield from walk(f, c_lba, c_size, path + "/")
        else:
            yield path, c_lba, c_size, False


def open_root(f):
    pvd = read_sector(f, 16)
    if pvd[0] != 1 or pvd[1:6] != b"CD001":
        raise ValueError("nao e uma ISO9660 (PVD ausente no setor 16)")
    root = pvd[156:156 + 34]
    lba = struct.unpack_from("<I", root, 2)[0]
    size = struct.unpack_from("<I", root, 10)[0]
    volume_id = pvd[40:72].decode("ascii", "replace").strip()
    return lba, size, volume_id


def extract(iso, dest, only=None):
    with open(iso, "rb") as f:
        lba, size, volume_id = open_root(f)
        entries = list(walk(f, lba, size))
        if only:
            keep = tuple(o.upper() for o in only)
            entries = [e for e in entries
                       if e[0].upper() in keep or e[0].upper().split("/")[0] in keep]
        total = sum(e[2] for e in entries if not e[3])
        done = 0
        for path, f_lba, f_size, is_dir in entries:
            out = os.path.join(dest, *path.split("/"))
            if is_dir:
                os.makedirs(out, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(out), exist_ok=True)
            if os.path.exists(out):
                os.chmod(out, 0o666)  # copia anterior pode ter vindo read-only do disco
            f.seek(f_lba * SECTOR)
            left = f_size
            with open(out, "wb") as o:
                while left:
                    buf = f.read(min(CHUNK, left))
                    if not buf:
                        raise IOError(f"ISO truncada em {path}")
                    o.write(buf)
                    left -= len(buf)
                    done += len(buf)
                    print(f"@progress {done} {total}", flush=True)
        n = sum(1 for e in entries if not e[3])
        print(f"extraidos {n} arquivos ({total / 2**20:.0f} MB) do volume '{volume_id}' em {dest}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("iso")
    ap.add_argument("dest")
    ap.add_argument("--only", help="lista separada por virgula de arquivos/pastas da raiz")
    a = ap.parse_args()
    extract(a.iso, a.dest, a.only.split(",") if a.only else None)


if __name__ == "__main__":
    sys.exit(main())
