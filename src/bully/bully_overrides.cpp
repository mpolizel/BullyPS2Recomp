// Ajustes de runtime especificos do Bully (USA, SLUS_212.69).
// Copiado para PS2Recomp/ps2xRuntime/src/runner/ por tools/stage_overlays.py.

#include "game_overrides.h"
#include "ps2_runtime.h"

#include <iostream>

// Definida em ps2xRuntime/src/lib/Kernel/EeScheduler.cpp (patch local).
void ps2xSetMainThreadPriority(int priority);

namespace
{
    void applyBullyOverrides(PS2Runtime &runtime)
    {
        (void)runtime;
        // O loop do video de abertura (MPEG.OLF, 0x757F90) cede a vez com
        // RotateThreadReadyQueue(1) e espera que as threads de prioridade 1 (decodificacao do
        // video em 0x759DC0 e 0x757B30) rodem. Com a thread principal na prioridade 0 elas nunca
        // recebiam CPU e a tela ficava preta. O jogo so muda a propria prioridade (para 10) depois.
        ps2xSetMainThreadPriority(1);
        std::cout << "[bully] main thread priority = 1" << std::endl;
    }
}

PS2_REGISTER_GAME_OVERRIDE("Bully (USA)", "SLUS_212.69", 0x00100008u, 0u, &applyBullyOverrides);
