"""Compiles paraLLEl-GS's gs/shaders/sample_circuit.frag (PROMOTED 0/1) with glslangValidator and points
slangmosh.hpp's two sample_circuit shaders at the new SPIR-V (kept in their own arrays; the rest of the bank is
untouched). Needed after applying patches/parallel-gs-quad-scanout.patch: slangmosh.hpp holds precompiled SPIR-V and
the checkout has no shader compiler (its glslang/shaderc submodules are empty).
  python tools/pgs_inject_sample_circuit.py   (GLSLANG / PGS_DIR environment variables override the paths below)"""
import os
import re
import struct
import subprocess
import tempfile

GLSLANG = os.environ.get("GLSLANG", os.path.expandvars(
    r"%LOCALAPPDATA%\Android\Sdk\emulator\lib64\vulkan\glslangValidator.exe"))  # any glslangValidator works
PGS_DIR = os.environ.get("PGS_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools",
                                                 "parallel-gs"))
SH = os.path.join(PGS_DIR, "gs", "shaders")
TMP = tempfile.mkdtemp()

src = open(os.path.join(SH, "sample_circuit.frag"), encoding="utf-8").read()
# slangmosh resolves #include itself; glslang needs the Google extension.
src = src.replace("#version 450", "#version 450\n#extension GL_GOOGLE_include_directive : require", 1)
tmp_src = os.path.join(SH, "_sample_circuit_tmp.frag")
open(tmp_src, "w", encoding="utf-8").write(src)
arrays = []
try:
    for v in (0, 1):
        out = os.path.join(TMP, f"sample_circuit{v}.spv")
        subprocess.check_call([GLSLANG, "-V", "--target-env", "vulkan1.1", f"-DPROMOTED={v}", "-S", "frag", tmp_src,
                               "-o", out], stdout=subprocess.DEVNULL)
        data = open(out, "rb").read()
        words = struct.unpack(f"<{len(data) // 4}I", data)
        arrays.append((len(data), words))
finally:
    os.remove(tmp_src)

hpp_path = os.path.join(SH, "slangmosh.hpp")
h = open(hpp_path, encoding="utf-8", newline="").read()
nl = "\r\n" if "\r\n" in h else "\n"
# drop a previous injection
h = re.sub(r"// sample_circuit rebuilt locally.*?// end sample_circuit" + re.escape(nl) * 1, "", h, flags=re.S)
block = ["// sample_circuit rebuilt locally (glslangValidator) after the 4x scanout change."]
for v, (n, words) in enumerate(arrays):
    block.append(f"static const uint32_t sample_circuit_spirv{v}[] =")
    block.append("{")
    for i in range(0, len(words), 8):
        block.append("\t" + " ".join(f"0x{w:08x}u," for w in words[i:i + 8]))
    block.append("};")
block.append("// end sample_circuit")
anchor = "static const uint32_t spirv_bank[] ="
assert anchor in h
h = h.replace(anchor, nl.join(block) + nl + anchor, 1)
for v, (n, _) in enumerate(arrays):
    h, k = re.subn(r"(this->sample_circuit\[%d\] = device\.request_shader\()[^,]+, \d+," % v,
                   r"\g<1>sample_circuit_spirv%d, %d," % (v, n), h)
    assert k == 1, v
open(hpp_path, "w", encoding="utf-8", newline="").write(h)
print("sample_circuit sizes:", [n for n, _ in arrays])
