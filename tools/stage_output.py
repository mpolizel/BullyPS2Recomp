"""Move o C++ gerado pelo ps2_recomp para onde o ps2xRuntime o compila.

  recomp/output/*.cpp -> PS2Recomp/ps2xRuntime/src/runner/
  recomp/output/*.h   -> substituidos por versoes FIXAS em PS2Recomp/ps2xRuntime/include/

Por que headers fixos: o ps2_recomp gera ps2_recompiled_functions.h (8 MB, ~94 mil
declaracoes) e ps2_recompiled_stubs.h, e o ps2xRuntime os coloca no header pre-compilado.
Qualquer funcao nova ou removida mudava o PCH e recompilava as ~3 mil unidades (~40 min).
Aqui os dois headers viram versoes minimas e estaveis, e cada .cpp recebe, logo apos os
includes, so as declaracoes das funcoes que ele referencia (todas tem a mesma assinatura).
Assim uma mudanca no mapa de funcoes so recompila os arquivos afetados.

Incremental: so reescreve arquivos cujo conteudo final mudou; apaga .cpp que sumiram
(menos os ovl_*, que sao dos overlays, ver tools/stage_overlays.py).

  python tools/stage_output.py [pasta_de_saida]
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME = os.path.join(ROOT, "PS2Recomp", "ps2xRuntime")
RUNNER = os.path.join(RUNTIME, "src", "runner")
INCLUDE = os.path.join(RUNTIME, "include")

SIG = "(uint8_t* rdram, R5900Context* ctx, PS2Runtime *runtime);"
DECL_RE = re.compile(r"^void ([A-Za-z_][A-Za-z0-9_]*)\(uint8_t\* rdram, R5900Context\* ctx, PS2Runtime ?\* ?runtime\);",
                     re.M)
NAME_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*_0x[0-9a-f]+)\b")
STUBS_INCLUDE = "#include <ps2_recompiled_stubs.h>\n"

STABLE_FUNCTIONS_H = """#ifndef PS2_RECOMPILED_FUNCTIONS_H
#define PS2_RECOMPILED_FUNCTIONS_H
// Versao fixa gerada por tools/stage_output.py: cada .cpp gerado declara o que usa.
#include <cstdint>
struct R5900Context;
class PS2Runtime;
#endif // PS2_RECOMPILED_FUNCTIONS_H
"""
STABLE_STUBS_H = """#pragma once
// Versao fixa gerada por tools/stage_output.py: cada .cpp gerado declara o que usa.
#include <cstdint>
#include "ps2_runtime.h"
#include "ps2_syscalls.h"
"""


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def write_if_changed(path, text):
    if os.path.exists(path) and read(path) == text:
        return False
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return True


def localize(text, declared):
    """Insere as declaracoes das funcoes referenciadas logo apos o include de stubs."""
    names = sorted(set(NAME_RE.findall(text)) & declared)
    if not names:
        return text
    block = "".join(f"void {n}{SIG}\n" for n in names)
    if STUBS_INCLUDE in text:
        return text.replace(STUBS_INCLUDE, STUBS_INCLUDE + block, 1)
    # sem include de stubs: antes da primeira linha que nao e preprocessador/vazia
    lines = text.split("\n")
    i = 0
    while i < len(lines) and (not lines[i].strip() or lines[i].lstrip().startswith("#")):
        i += 1
    return "\n".join(lines[:i]) + "\n" + block + "\n".join(lines[i:])


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "recomp", "output")
    if not os.path.isfile(os.path.join(src, "register_functions.cpp")):
        sys.exit(f"{src} nao parece saida do ps2_recomp (falta register_functions.cpp)")
    os.makedirs(RUNNER, exist_ok=True)

    declared = set()
    for h in ("ps2_recompiled_functions.h", "ps2_recompiled_stubs.h"):
        p = os.path.join(src, h)
        if os.path.exists(p):
            declared |= set(DECL_RE.findall(read(p)))
    write_if_changed(os.path.join(INCLUDE, "ps2_recompiled_functions.h"), STABLE_FUNCTIONS_H)
    write_if_changed(os.path.join(INCLUDE, "ps2_recompiled_stubs.h"), STABLE_STUBS_H)

    wanted = set()
    changed = unchanged = 0
    for name in os.listdir(src):
        if not name.endswith(".cpp"):
            continue
        wanted.add(name)
        if write_if_changed(os.path.join(RUNNER, name), localize(read(os.path.join(src, name)), declared)):
            changed += 1
        else:
            unchanged += 1

    removed = 0
    for name in os.listdir(RUNNER):
        # ovl_* (overlays) e bully_* (codigo proprio) vem de tools/stage_overlays.py; vu1img_* de tools/vu1_recomp.py
        if name.endswith(".cpp") and name not in wanted and not name.startswith(("ovl_", "bully_", "vu1img_")):
            os.remove(os.path.join(RUNNER, name))
            removed += 1
    print(f"staged: {changed} alterados, {unchanged} iguais, {removed} removidos; "
          f"{len(declared)} declaracoes distribuidas")


if __name__ == "__main__":
    main()
