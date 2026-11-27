"""Recompila os overlays OLF e os coloca no ps2xRuntime isolados por namespace.

  python tools/stage_overlays.py [--recomp PS2Recomp/out/build/ps2xRecomp/ps2_recomp.exe]

Para cada recomp/overlays/<NOME>/config.toml (exportado pelo Ghidra a partir de
recomp/overlays/elf/<NOME>.elf, ver tools/olf_to_elf.py e tools/ghidra_overlays.bat):

1. roda o ps2_recomp (saida em recomp/overlays/<NOME>/output);
2. envolve cada .cpp gerado em `namespace ovl_<NOME> { ... }`, troca o include do header de
   funcoes por include/ovl_<NOME>_functions.h (com include guard proprio) e grava em
   src/runner/ovl_<NOME>__<arquivo>.cpp. Assim os 17 overlays, que usam os mesmos enderecos,
   nao colidem entre si nem com o ELF principal (nem dentro de um mesmo lote do unity build);
3. gera src/runner/ovl__registry.cpp, que liga g_ps2OverlayLookup: quando o jogo chama um
   endereco da faixa de overlay, compara a assinatura de cada overlay com a RAM do guest e
   usa a tabela de funcoes do overlay residente.

So reescreve arquivos cujo conteudo mudou (build incremental).
"""
import argparse
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVL = os.path.join(ROOT, "recomp", "overlays")
RUNTIME = os.path.join(ROOT, "PS2Recomp", "ps2xRuntime")
RUNNER = os.path.join(RUNTIME, "src", "runner")
INCLUDE = os.path.join(RUNTIME, "include")
DEFAULT_RECOMP = os.path.join(ROOT, "PS2Recomp", "out", "build", "ps2xRecomp", "ps2_recomp.exe")
OVERLAY_START, OVERLAY_END = 0x756880, 0x769400

stats = {"changed": 0, "same": 0}


def write_if_changed(path, text):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            if f.read() == text:
                stats["same"] += 1
                return
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    stats["changed"] += 1


def wrap_cpp(text, ns):
    text = text.replace("#include <ps2_recompiled_functions.h>", f'#include "{ns}_functions.h"')
    text = text.replace("#include <ps2_recompiled_stubs.h>\n", "")
    lines = text.split("\n")
    # primeira linha de codigo: nao vazia e fora do bloco de preprocessador do topo
    i = 0
    while i < len(lines) and (not lines[i].strip() or lines[i].lstrip().startswith("#")):
        i += 1
    return "\n".join(lines[:i] + [f"namespace {ns} {{"] + lines[i:] + [f"}} // namespace {ns}", ""])


def wrap_header(text, ns):
    guard = f"{ns.upper()}_FUNCTIONS_H"
    text = text.replace("PS2_RECOMPILED_FUNCTIONS_H", guard)
    text = text.replace("class PS2Runtime;\n", f"class PS2Runtime;\n\nnamespace {ns} {{\n", 1)
    idx = text.rfind("#endif")
    return text[:idx] + f"}} // namespace {ns}\n\n" + text[idx:]


def stage_overlay(name, recomp_exe, run_recomp):
    d = os.path.join(OVL, name)
    out = os.path.join(d, "output")
    if run_recomp:
        if os.path.isdir(out):
            for f in os.listdir(out):
                os.remove(os.path.join(out, f))
        r = subprocess.run([recomp_exe, os.path.join(d, "config.toml")],
                           capture_output=True, text=True)
        open(os.path.join(d, "recomp.log"), "w").write(r.stdout + r.stderr)
        if r.returncode != 0:
            sys.exit(f"{name}: ps2_recomp falhou (ver {d}/recomp.log)")
    ns = f"ovl_{name}"
    wanted = set()
    for f in os.listdir(out):
        src = open(os.path.join(out, f), encoding="utf-8").read()  # normaliza CRLF -> 

        if f == "ps2_recompiled_functions.h":
            write_if_changed(os.path.join(INCLUDE, f"{ns}_functions.h"), wrap_header(src, ns))
        elif f.endswith(".cpp"):
            dst = f"{ns}__{f}"
            wanted.add(dst)
            write_if_changed(os.path.join(RUNNER, dst), wrap_cpp(src, ns))
    return wanted


def registry(overlays):
    decl, entries = [], []
    for name, meta in overlays:
        ns = f"ovl_{name}"
        decl.append(f"namespace {ns} {{\n"
                    f"extern const uint32_t g_ps2RecompiledFunctionTableBase;\n"
                    f"extern const uint32_t g_ps2RecompiledFunctionTableSlotCount;\n"
                    f"extern PS2Runtime::RecompiledFunction g_ps2RecompiledFunctionTable[];\n}}")
        sig = bytes.fromhex(meta["signature"])
        sig_addr = meta["base"] + meta["signature_offset"]
        sig_c = ", ".join(f"0x{b:02x}" for b in sig)
        entries.append(f'    {{"{name}", 0x{sig_addr:x}u, {{{sig_c}}},\n'
                       f"     &{ns}::g_ps2RecompiledFunctionTableBase, "
                       f"&{ns}::g_ps2RecompiledFunctionTableSlotCount, {ns}::g_ps2RecompiledFunctionTable}},")
    return f"""// Gerado por tools/stage_overlays.py. Despacho dos overlays OLF do Bully.
#include "ps2_runtime.h"
#include <atomic>
#include <cstdint>
#include <cstdlib>
#include <mutex>
#include <unordered_set>
#include <cstring>
#include <iomanip>
#include <iostream>

{chr(10).join(decl)}

namespace {{
constexpr uint32_t kOverlayStart = 0x{OVERLAY_START:x}u;
constexpr uint32_t kOverlayEnd = 0x{OVERLAY_END:x}u;
constexpr size_t kSigLen = 32;

struct OverlayEntry {{
    const char *name;
    uint32_t sigAddr;
    uint8_t sig[kSigLen];
    const uint32_t *tableBase;
    const uint32_t *slotCount;
    PS2Runtime::RecompiledFunction *table;
}};

const OverlayEntry kOverlays[] = {{
{chr(10).join(entries)}
}};
constexpr int kOverlayCount = int(sizeof(kOverlays) / sizeof(kOverlays[0]));

// Overlay ativo: estado GLOBAL (o runtime roda cada thread do guest numa thread do host;
// thread_local fazia uma thread nova "esquecer" o overlay). Quando nenhuma assinatura bate
// (o jogo reaproveita areas do overlay / buffers sobrescrevem a RAM), continua valendo o ultimo
// overlay reconhecido: o codigo recompilado nao depende dos bytes do guest. Um overlay novo
// carregado inteiro bate a propria assinatura, entao a troca continua sendo detectada.
std::atomic<int> g_activeOverlay{{-1}};

bool isResident(const uint8_t *rdram, int i)
{{
    return std::memcmp(rdram + kOverlays[i].sigAddr, kOverlays[i].sig, kSigLen) == 0;
}}

void logSigMismatch(const uint8_t *rdram, int i, uint32_t address)
{{
    static std::atomic<int> logged{{0}};  // so as primeiras: o jogo reescreve a area e isso repete muito
    if (logged.fetch_add(1) >= 3)
        return;
    const OverlayEntry &e = kOverlays[i];
    std::cerr << "[overlay] signature of " << e.name << " no longer matches at 0x" << std::hex << e.sigAddr
              << " (call to 0x" << address << "); ram:";
    for (size_t k = 0; k < 16; ++k)
        std::cerr << ' ' << std::setw(2) << std::setfill('0') << (int)rdram[e.sigAddr + k];
    std::cerr << " expected:";
    for (size_t k = 0; k < 16; ++k)
        std::cerr << ' ' << std::setw(2) << std::setfill('0') << (int)e.sig[k];
    std::cerr << std::dec << std::setfill(' ') << " -> keeping " << e.name << std::endl;
}}

PS2Runtime::RecompiledFunction lookupOverlay(const uint8_t *rdram, uint32_t address)
{{
    if (address < kOverlayStart || address >= kOverlayEnd || (address & 3u) != 0u || rdram == nullptr)
    {{
        return nullptr;
    }}
    int active = g_activeOverlay.load(std::memory_order_relaxed);
    int found = -1;
    if (active >= 0 && isResident(rdram, active))
    {{
        found = active;
    }}
    else
    {{
        for (int i = 0; i < kOverlayCount; ++i)
        {{
            if (isResident(rdram, i))
            {{
                found = i;
                break;
            }}
        }}
        if (found >= 0)
        {{
            if (found != active)
            {{
                std::cout << "[overlay] resident: " << kOverlays[found].name << std::endl;
                g_activeOverlay.store(found, std::memory_order_relaxed);
            }}
        }}
        else if (active >= 0)
        {{
            logSigMismatch(rdram, active, address);
            found = active;
        }}
        else
        {{
            std::cerr << "[overlay] no known overlay resident for call to 0x" << std::hex << address
                      << std::dec << std::endl;
            return nullptr;
        }}
    }}
    const OverlayEntry &e = kOverlays[found];
    static const bool s_trace = std::getenv("PS2X_OVERLAY_TRACE") != nullptr;
    if (s_trace)
    {{
        static std::mutex s_traceMutex;
        static std::unordered_set<uint32_t> s_seen;
        std::lock_guard<std::mutex> lock(s_traceMutex);
        if (s_seen.insert(address).second)
            std::cerr << "[overlay:trace] " << e.name << " 0x" << std::hex << address << std::dec << std::endl;
    }}
    if (address < *e.tableBase)
    {{
        return nullptr;
    }}
    const uint32_t slot = (address - *e.tableBase) >> 2;
    return slot < *e.slotCount ? e.table[slot] : nullptr;
}}

struct OverlayHookInstaller {{
    OverlayHookInstaller() {{ g_ps2OverlayLookup = &lookupOverlay; }}
}};
const OverlayHookInstaller g_overlayHookInstaller;
}} // namespace
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--recomp", default=DEFAULT_RECOMP)
    ap.add_argument("--no-recomp", action="store_true", help="usa a saida ja gerada")
    a = ap.parse_args()

    names = sorted(n for n in os.listdir(OVL)
                   if os.path.isfile(os.path.join(OVL, n, "config.toml")))
    wanted, metas = {"ovl__registry.cpp"}, []
    for n in names:
        wanted |= stage_overlay(n, a.recomp, not a.no_recomp)
        metas.append((n, json.load(open(os.path.join(OVL, "elf", n + ".json")))))
        print(f"{n}: ok", flush=True)
    write_if_changed(os.path.join(RUNNER, "ovl__registry.cpp"), registry(metas))

    # Codigo proprio do Bully (ajustes de runtime etc.): src/bully/*.cpp -> runner/bully_*.cpp
    own = os.path.join(ROOT, "src", "bully")
    for f in sorted(os.listdir(own)) if os.path.isdir(own) else []:
        if f.endswith(".cpp"):
            dst = f if f.startswith("bully_") else f"bully_{f}"
            write_if_changed(os.path.join(RUNNER, dst), open(os.path.join(own, f), encoding="utf-8").read())

    removed = 0
    for f in os.listdir(RUNNER):
        if f.startswith("ovl_") and f not in wanted:
            os.remove(os.path.join(RUNNER, f))
            removed += 1
    print(f"overlays: {len(names)}; arquivos {stats['changed']} alterados, "
          f"{stats['same']} iguais, {removed} removidos")


if __name__ == "__main__":
    main()
