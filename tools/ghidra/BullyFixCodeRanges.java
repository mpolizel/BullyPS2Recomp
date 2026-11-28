// Limpa regioes de dados do SLUS_212.69 (Bully USA) que o Ghidra desmontou como codigo.
//
// O segmento PT_LOAD unico (0x00100000-0x005E4800) mistura texto e dados:
//   0x00100000-0x0053E7F8  texto principal do EE                    -> manter
//   0x0053E7F8-0x0056CD00  dados                                     -> limpar
//   0x0056CD00-0x0056E240  codigo de kernel copiado p/ 0x8007xxxx    -> limpar (runtime faz HLE do kernel)
//   0x0056E240-0x005CA700  dados (strings/tabelas)                   -> limpar
//   0x005CA700-0x005D29A8  codigo EE (ctors/handlers por ponteiro)   -> manter
//   0x005D29A8-0x005E4800  dados                                     -> limpar
//
// Remove funcoes com entrada nesses intervalos, corta o intervalo do corpo de funcoes
// que vazaram para dentro deles (ex.: FUN_003efa10 ate 0x005E280C) e apaga as instrucoes.
//@category PS2Recomp.Bully

import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.address.AddressSet;
import ghidra.program.model.address.AddressSetView;
import ghidra.program.model.listing.Function;
import ghidra.program.model.listing.FunctionIterator;
import ghidra.program.model.listing.FunctionManager;

import java.util.ArrayList;
import java.util.List;

public class BullyFixCodeRanges extends GhidraScript {

    private static final long[][] DATA_RANGES = {
        {0x0053E7F8L, 0x005CA700L},
        {0x005D29A8L, 0x005E4800L},
    };

    private Address addr(long offset) {
        return currentProgram.getAddressFactory().getDefaultAddressSpace().getAddress(offset);
    }

    @Override
    public void run() throws Exception {
        AddressSet data = new AddressSet();
        for (long[] r : DATA_RANGES) {
            data.addRange(addr(r[0]), addr(r[1] - 1));
        }

        FunctionManager fm = currentProgram.getFunctionManager();
        List<Function> toRemove = new ArrayList<>();
        int trimmed = 0;

        FunctionIterator it = fm.getFunctions(true);
        while (it.hasNext()) {
            Function f = it.next();
            if (data.contains(f.getEntryPoint())) {
                toRemove.add(f);
                continue;
            }
            AddressSetView body = f.getBody();
            if (body.intersects(data)) {
                AddressSetView newBody = body.subtract(data);
                println(String.format("trim %s @%s: %s -> %s", f.getName(), f.getEntryPoint(),
                    body.getMaxAddress(), newBody.getMaxAddress()));
                f.setBody(newBody);
                trimmed++;
            }
        }

        for (Function f : toRemove) {
            fm.removeFunction(f.getEntryPoint());
        }

        for (long[] r : DATA_RANGES) {
            clearListing(addr(r[0]), addr(r[1] - 1));
        }

        // O ELF tem um unico PT_LOAD RWX, entao o Ghidra marca tudo como executavel. Divide o bloco
        // e marca as regioes de dados como nao executaveis: descreve o binario de verdade e faz o
        // ExportPS2Functions coletar os ponteiros de funcao guardados em dados (vtables, tabelas de
        // callbacks; ex.: o thunk em 0x00100310, so alcancado por ponteiro), que ele so procura em
        // blocos nao executaveis.
        for (long[] r : DATA_RANGES) {
            markNonExecutable(r[0], r[1]);
        }

        println(String.format("BullyFixCodeRanges: removed %d functions, trimmed %d, cleared %d bytes",
            toRemove.size(), trimmed, data.getNumAddresses()));

        // Funcoes falsas removidas acima podiam ter engolido o comeco da ilha de codigo
        // 0x005CA700-0x005D29A8 (ex.: o primeiro ctor em 0x005CA700, chamado por JALR do loop de ctors).
        // Recria funcoes ali a partir de (1) ponteiros no binario que apontam para a ilha e
        // (2) o endereco seguinte a cada "jr ra" + delay slot.
        int created = recreateIslandFunctions(ISLAND_START, ISLAND_END);
        println(String.format("BullyFixCodeRanges: recreated %d functions in island %08X-%08X",
            created, ISLAND_START, ISLAND_END));

        createExtraEntries();
    }

    // Enderecos que precisam ser funcao mas que nenhum codigo do ELF chama (ex.: chamados so
    // pelos overlays OLF) ou funcoes de biblioteca reconhecidas pelo ps2_analyzer.
    // Lista gerada por tools/gen_extra_entries.py em tools/ghidra/bully_extra_entries.txt.
    private void createExtraEntries() throws Exception {
        java.io.File list = new java.io.File(getSourceFile().getParentFile().getAbsolutePath(),
            "bully_extra_entries.txt");
        if (!list.exists()) {
            println("BullyFixCodeRanges: sem " + list + ", pulando entradas extras");
            return;
        }
        FunctionManager fm = currentProgram.getFunctionManager();
        int existing = 0, created = 0, split = 0, failed = 0;
        for (String line : java.nio.file.Files.readAllLines(list.toPath())) {
            line = line.trim();
            if (line.isEmpty() || line.startsWith("#")) {
                continue;
            }
            Address a = addr(Long.decode(line.split("\\s+")[0]));
            if (fm.getFunctionAt(a) != null) {
                existing++;
                continue;
            }
            Function container = fm.getFunctionContaining(a);
            if (getInstructionAt(a) == null) {
                disassemble(a);
            }
            if (container != null) {
                // ponto de entrada no meio do corpo de outra funcao: corta o corpo antigo ali
                AddressSet tail = new AddressSet(a, container.getBody().getMaxAddress());
                container.setBody(container.getBody().subtract(tail));
                split++;
            }
            if (getInstructionAt(a) != null && createFunction(a, null) != null) {
                created++;
            } else {
                failed++;
                println("  falhou: " + a);
            }
        }
        println(String.format("BullyFixCodeRanges: extra entries %d existentes, %d criadas (%d cortando outra funcao), %d falhas",
            existing, created, split, failed));
    }

    private void markNonExecutable(long lo, long hi) throws Exception {
        ghidra.program.model.mem.Memory mem = currentProgram.getMemory();
        ghidra.program.model.mem.MemoryBlock b = mem.getBlock(addr(lo));
        if (b == null) {
            return;
        }
        if (b.getStart().getOffset() < lo) {
            mem.split(b, addr(lo));
            b = mem.getBlock(addr(lo));
        }
        if (b.getEnd().getOffset() >= hi) {
            mem.split(b, addr(hi));
            b = mem.getBlock(addr(lo));
        }
        b.setExecute(false);
        println(String.format("BullyFixCodeRanges: bloco %s %08X-%08X nao executavel",
            b.getName(), b.getStart().getOffset(), b.getEnd().getOffset()));
    }

    private static final long ISLAND_START = 0x005CA700L;
    private static final long ISLAND_END = 0x005D29A8L;
    private static final int JR_RA = 0x03E00008;

    private int recreateIslandFunctions(long start, long end) throws Exception {
        java.util.TreeSet<Long> targets = new java.util.TreeSet<>();
        targets.add(start);

        // (1) ponteiros de 32 bits em qualquer bloco inicializado
        for (ghidra.program.model.mem.MemoryBlock block : currentProgram.getMemory().getBlocks()) {
            if (!block.isInitialized() || block.isOverlay()
                    || block.getStart().getAddressSpace() != addr(0).getAddressSpace()) {
                continue;
            }
            long bStart = block.getStart().getOffset();
            long bEnd = block.getEnd().getOffset();
            try {
                for (long a = (bStart + 3) & ~3L; a + 4 <= bEnd + 1; a += 4) {
                    long v = getInt(addr(a)) & 0xFFFFFFFFL;
                    if (v >= start && v < end && (v & 3) == 0) {
                        targets.add(v);
                    }
                }
            } catch (ghidra.program.model.mem.MemoryAccessException e) {
                println("skip block " + block.getName() + ": " + e.getMessage());
            }
        }

        // (2) inicio apos "jr ra" + delay slot, pulando padding de zeros
        for (long a = start; a + 8 < end; a += 4) {
            if (getInt(addr(a)) == JR_RA) {
                long next = a + 8;
                while (next < end && getInt(addr(next)) == 0) {
                    next += 4;
                }
                if (next < end) {
                    targets.add(next);
                }
            }
        }

        FunctionManager fm = currentProgram.getFunctionManager();
        int created = 0;
        for (long t : targets) {
            Address a = addr(t);
            if (fm.getFunctionContaining(a) != null) {
                continue;
            }
            if (getInstructionAt(a) == null) {
                disassemble(a);
            }
            if (getInstructionAt(a) != null && createFunction(a, null) != null) {
                created++;
            }
        }
        return created;
    }
}
