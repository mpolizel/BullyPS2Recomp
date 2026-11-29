// Prints Ghidra's decompiled C of the functions containing the given addresses (diagnostics).
// Headless: -process SLUS_212.69 -noanalysis -readOnly -postScript DecompileAt.java <out.txt> <addr> [addr...]
//@category PS2
import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileResults;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.Function;

import java.io.PrintWriter;

public class DecompileAt extends GhidraScript {
    @Override
    protected void run() throws Exception {
        String[] args = getScriptArgs();
        DecompInterface decomp = new DecompInterface();
        decomp.openProgram(currentProgram);
        try (PrintWriter out = new PrintWriter(args[0])) {
            for (int i = 1; i < args.length; i++) {
                if (args[i].startsWith("ref:")) {
                    // ref:<addr> lists every instruction that references a data address
                    Address d = toAddr(Long.decode(args[i].substring(4)));
                    out.println("// ===== references to " + d);
                    for (ghidra.program.model.symbol.Reference ref : getReferencesTo(d)) {
                        Function fn = getFunctionContaining(ref.getFromAddress());
                        out.println("//   " + ref.getReferenceType() + " at " + ref.getFromAddress() + (fn != null ? " in " + fn.getName() : ""));
                    }
                    continue;
                }
                Address a = toAddr(Long.decode(args[i]));
                Function f = getFunctionContaining(a);
                if (f == null) {
                    out.println("// " + args[i] + ": no function");
                    continue;
                }
                DecompileResults r = decomp.decompileFunction(f, 120, monitor);
                out.println("// ===== " + args[i] + " in " + f.getName() + " @ " + f.getEntryPoint());
                for (ghidra.program.model.symbol.Reference ref : getReferencesTo(f.getEntryPoint())) {
                    Function caller = getFunctionContaining(ref.getFromAddress());
                    out.println("// called from " + ref.getFromAddress() + (caller != null ? " in " + caller.getName() : ""));
                }
                out.println(r.decompileCompleted() ? r.getDecompiledFunction().getC() : "// failed: " + r.getErrorMessage());
            }
        }
    }
}
