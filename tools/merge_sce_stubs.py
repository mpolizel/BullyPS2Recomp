"""Junta ao config.toml do Ghidra os stubs de biblioteca SCE que o ps2_analyzer reconhece.

O ELF do Bully e stripped. O ExportPS2Functions.java so liga ao runtime as funcoes cujo
nome o Ghidra conhece (syscalls). O ps2_analyzer traz um banco de assinaturas da SDK
(sce-symbol-scanner) e reconhece ~860 funcoes de biblioteca, por exemplo
sceSifInitRpc@0x00117B28, que sem o stub fica em loop esperando o IOP.

  ps2_analyzer game/SLUS_212.69 recomp/analyzer/analyzer.toml
  python tools/merge_sce_stubs.py recomp/config.toml recomp/analyzer/analyzer.toml       [recomp/bully_manual_stubs.txt] [recomp/bully_no_stubs.txt]

So a lista `stubs` e juntada (por endereco; o nome do analyzer vence). Os [patches] do
analyzer (nop em "possivel codigo automodificavel") NAO sao copiados.
"""
import re
import sys

ARRAY_RE = re.compile(r"^stubs = \[\n(.*?)^\]\n", re.S | re.M)
ITEM_RE = re.compile(r'"([^"]+)"')


def read_stubs(text):
    m = ARRAY_RE.search(text)
    if not m:
        raise SystemExit("lista `stubs = [` nao encontrada")
    return m, ITEM_RE.findall(m.group(1))


def key(selector):
    return selector.split("@", 1)[1].upper() if "@" in selector else selector


def main():
    cfg_path, analyzer_path = sys.argv[1], sys.argv[2]
    cfg = open(cfg_path, encoding="utf-8").read()
    m, ghidra = read_stubs(cfg)
    _, analyzer = read_stubs(open(analyzer_path, encoding="utf-8").read())
    if len(sys.argv) > 3:  # stubs manuais (funcoes que o analyzer nao reconhece)
        for line in open(sys.argv[3], encoding="utf-8"):
            line = line.split("#", 1)[0].strip()
            if line:
                analyzer.append(line)

    merged = {key(s): s for s in ghidra}
    added = sum(1 for s in analyzer if key(s) not in merged)
    for s in analyzer:
        merged[key(s)] = s

    if len(sys.argv) > 4:  # nomes que devem rodar o codigo original (sem stub)
        drop = {l.split("#", 1)[0].strip().split("@")[0] for l in open(sys.argv[4], encoding="utf-8")}
        drop.discard("")
        for k in [k for k, v in merged.items() if v.split("@")[0] in drop]:
            del merged[k]

    def sort_key(s):
        k = key(s)
        return (0, int(k, 16)) if k.startswith("0X") else (1, k)

    body = "".join(f'  "{s}",\n' for s in sorted(merged.values(), key=sort_key))
    cfg = cfg[:m.start()] + "stubs = [\n" + body + "]\n" + cfg[m.end():]
    open(cfg_path, "w", encoding="utf-8").write(cfg)
    print(f"stubs: {len(ghidra)} do Ghidra + {added} novos do analyzer = {len(merged)}")


if __name__ == "__main__":
    main()
