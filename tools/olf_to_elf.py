"""Converte overlays OLF do Bully (formato Metrowerks "MWo3") em ELFs MIPS minimos.

  python tools/olf_to_elf.py <pasta_OLF> <pasta_saida> [SLUS_212.69]

Header OLF (0x40 bytes, little endian):
  +0x00 "MWo3"   +0x04 id   +0x08 endereco de carga (0x756880)
  +0x0C tamanho do text   +0x10 tamanho do data   +0x14 tamanho do bss
  +0x18/+0x1C faixa da tabela de ctors   +0x20 nome
Depois vem text+data cru, carregado no endereco fixo, sem relocacoes.

O ELF gerado tem .text (AX), .data (WA), .bss e uma .symtab com funcoes-semente para o
Ghidra: inicio do text, inicio apos cada "jr ra"+delay slot, ponteiros dos ctors e
ponteiros dentro do data que apontam para o text. Tambem grava <nome>.json com o header
e a assinatura usada pelo runtime para saber qual overlay esta residente.
"""
import json
import os
import struct
import sys

JR_RA = 0x03E00008
HEADER = 0x40


def parse_olf(d):
    if d[:4] != b"MWo3":
        raise ValueError("nao e um OLF MWo3")
    ovl_id, base, tsz, dsz, bsz, c0, c1 = struct.unpack_from("<7I", d, 4)
    name = d[0x20:0x40].split(b"\0")[0].decode("ascii")
    # O jogo carrega o ARQUIVO INTEIRO (header incluido) no endereco de carga: o text do
    # header comeca em base+0x40. (Conferido pelos alvos de JAL internos: 964/1649 caem em
    # prologos "addiu sp,sp,-N" com base+0x40, contra 101/1642 com base.) Por isso o
    # segmento de codigo do ELF e header+text, a partir de `base`.
    text = d[0:0x40 + tsz]
    data = d[0x40 + tsz:0x40 + tsz + dsz]
    return dict(id=ovl_id, base=base, text_size=0x40 + tsz, data_size=dsz, bss_size=bsz,
                ctors=[c0, c1], name=name), text, data


def seeds(h, text, data, main_targets=()):
    base, tsz = h["base"], h["text_size"]
    words = struct.unpack_from(f"<{tsz // 4}I", text)
    first = next((i for i in range(HEADER // 4, len(words)) if words[i] != 0), HEADER // 4)
    out = {base + first * 4}
    for i, w in enumerate(words):
        if w == JR_RA:
            j = i + 2
            while j < len(words) and words[j] == 0:
                j += 1
            if j < len(words):
                out.add(base + j * 4)
        # prologo "addiu sp,sp,-N" logo apos padding zero (cobre funcoes depois de tail calls "j")
        if (w >> 16) == 0x27BD and (w & 0x8000) and i > HEADER // 4 and words[i - 1] == 0:
            out.add(base + i * 4)
    # ponteiros (ctors e tabelas no data) que caem no text
    for off in range(0, len(data) - 3, 4):
        v = struct.unpack_from("<I", data, off)[0]
        if base <= v < base + tsz and v % 4 == 0:
            out.add(v)
    # ctors: a tabela (header +0x18/+0x1C) aponta para funcoes que o Metrowerks poe no DATA
    # (11 dos 17 overlays; CLMR travava o carregamento chamando 0x75EC80 nao recompilado)
    c0, c1 = h["ctors"]
    for a in range(c0, c1, 4):
        off = a - base - tsz
        if 0 <= off <= len(data) - 4:
            v = struct.unpack_from("<I", data, off)[0]
            if base <= v < base + tsz + len(data) and v % 4 == 0:
                out.add(v)
    # alvos de JAL do ELF principal que caem neste overlay e parecem inicio de funcao
    for t in main_targets:
        if base + HEADER <= t < base + tsz:
            i = (t - base) // 4
            w, prev = words[i], words[i - 1]
            if w != 0 and (((w >> 16) == 0x27BD and (w & 0x8000)) or prev == 0
                           or words[i - 2] == JR_RA or (words[i - 2] >> 26) == 2):
                out.add(t)
    return sorted(out)


def main_elf_jal_targets(path):
    """Alvos de JAL no ELF principal (texto 0x100000-0x53E7F8) acima do fim do ELF."""
    if not path:
        return set()
    d = open(path, "rb").read()
    phoff = struct.unpack_from("<I", d, 28)[0]
    _, off, va, _, fsz = struct.unpack_from("<5I", d, phoff)
    out = set()
    for a in range(0x100000, 0x53E7F8, 4):
        w = struct.unpack_from("<I", d, off + a - va)[0]
        if w >> 26 == 3:
            t = (w & 0x3FFFFFF) << 2
            if t >= 0x756880:
                out.add(t)
    return out


def build_elf(h, text, data, seed_addrs):
    base, tsz, dsz, bsz = h["base"], h["text_size"], h["data_size"], h["bss_size"]
    shstr = b"\0.text\0.data\0.bss\0.symtab\0.strtab\0.shstrtab\0"
    def sh_name(n):
        return shstr.index(n.encode() + b"\0")

    strtab = b"\0"
    syms = [b"\0" * 16]
    for a in seed_addrs:
        nm = f"ovl_{a:08x}".encode()
        idx = len(strtab)
        strtab += nm + b"\0"
        # st_name, st_value, st_size, st_info(GLOBAL FUNC), st_other, st_shndx(.text=1, .data=2)
        syms.append(struct.pack("<IIIBBH", idx, a, 0, (1 << 4) | 2, 0, 1 if a < base + tsz else 2))
    symtab = b"".join(syms)

    ehsize, phsize, shsize = 52, 32, 40
    phoff = ehsize
    text_off = 0x1000
    data_off = text_off + tsz
    sym_off = (data_off + dsz + 3) & ~3
    str_off = sym_off + len(symtab)
    shstr_off = str_off + len(strtab)
    shoff = (shstr_off + len(shstr) + 3) & ~3

    ph = [
        struct.pack("<8I", 1, text_off, base, base, tsz, tsz, 5, 0x10),           # R X
        # R W X: os ctors ficam no data (ver seeds)
        struct.pack("<8I", 1, data_off, base + tsz, base + tsz, dsz, dsz + bsz, 7, 0x10),
    ]
    sh = [
        b"\0" * shsize,
        struct.pack("<10I", sh_name(".text"), 1, 6, base, text_off, tsz, 0, 0, 16, 0),
        struct.pack("<10I", sh_name(".data"), 1, 7, base + tsz, data_off, dsz, 0, 0, 16, 0),
        struct.pack("<10I", sh_name(".bss"), 8, 3, base + tsz + dsz, data_off + dsz, bsz, 0, 0, 16, 0),
        struct.pack("<10I", sh_name(".symtab"), 2, 0, 0, sym_off, len(symtab), 5, 1, 4, 16),
        struct.pack("<10I", sh_name(".strtab"), 3, 0, 0, str_off, len(strtab), 0, 0, 1, 0),
        struct.pack("<10I", sh_name(".shstrtab"), 3, 0, 0, shstr_off, len(shstr), 0, 0, 1, 0),
    ]
    ident = b"\x7fELF" + bytes([1, 1, 1, 0]) + b"\0" * 8
    # e_type EXEC, e_machine MIPS(8), e_flags: mips3 + noreorder like retail EE binaries
    ehdr = ident + struct.pack("<HHIIIIIHHHHHH", 2, 8, 1, base, phoff, shoff, 0x20924001,
                               ehsize, phsize, len(ph), shsize, len(sh), len(sh) - 1)
    out = bytearray(shoff + shsize * len(sh))
    out[0:ehsize] = ehdr
    out[phoff:phoff + phsize * len(ph)] = b"".join(ph)
    out[text_off:text_off + tsz] = text
    out[data_off:data_off + dsz] = data
    out[sym_off:sym_off + len(symtab)] = symtab
    out[str_off:str_off + len(strtab)] = strtab
    out[shstr_off:shstr_off + len(shstr)] = shstr
    out[shoff:] = b"".join(sh)
    return bytes(out)


SIG_LEN = 32


def pick_signature(name, texts):
    """Janela de SIG_LEN bytes do codigo de `name` que nenhum outro overlay tem no mesmo offset.
    Pula o header (0x40) e os zeros de padding do comeco do text."""
    # O jogo reaproveita o header e o comeco do overlay como variaveis (visto na RAM em runtime:
    # 0x756880 sobrescrito). A janela tem que estar em CODIGO, que nunca e escrito: comeca no
    # primeiro prologo "addiu sp,sp,-N" a partir de +0x100 e exige quase nenhum word zero.
    text = texts[name]
    def is_prologue(o):
        w = struct.unpack_from("<I", text, o)[0]
        return (w >> 16) == 0x27BD and (w & 0x8000)
    first = next((o for o in range(0x100, len(text) - 4, 4) if is_prologue(o)), HEADER)
    for off in range(first, len(text) - SIG_LEN + 1, 4):
        win = text[off:off + SIG_LEN]
        if sum(1 for k in range(0, SIG_LEN, 4) if win[k:k + 4] == b"\0\0\0\0") > 1:
            continue
        if all(t[off:off + SIG_LEN] != win for n, t in texts.items() if n != name):
            return off, win
    raise ValueError(f"{name}: nenhuma janela unica de {SIG_LEN} bytes")


def main():
    src, dst = sys.argv[1], sys.argv[2]
    main_targets = main_elf_jal_targets(sys.argv[3] if len(sys.argv) > 3 else None)
    os.makedirs(dst, exist_ok=True)
    parsed = {}
    for f in sorted(os.listdir(src)):
        if f.upper().endswith(".OLF"):
            parsed[os.path.splitext(f)[0].upper()] = parse_olf(open(os.path.join(src, f), "rb").read())
    texts = {n: p[1] for n, p in parsed.items()}

    for stem, (h, text, data) in parsed.items():
        s = seeds(h, text, data, main_targets)
        open(os.path.join(dst, stem + ".elf"), "wb").write(build_elf(h, text, data, s))
        # assinatura: o runtime compara estes bytes com a RAM para saber qual overlay esta residente
        off, win = pick_signature(stem, texts)
        h["signature_offset"] = off
        h["signature"] = win.hex()
        h["seed_count"] = len(s)
        json.dump(h, open(os.path.join(dst, stem + ".json"), "w"), indent=2)
        print(f"{stem}: id={h['id']} text={h['text_size']:#x} data={h['data_size']:#x} "
              f"bss={h['bss_size']:#x} seeds={len(s)} sig@{off:#x}")


if __name__ == "__main__":
    main()
