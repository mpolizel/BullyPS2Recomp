# Notas do projeto BullyPS2Recomp

## Jogo
- Bully (USA), SLUS_212.69, VER 1.02, NTSC. Entry 0x00100008.
- ELF stripped (sem simbolos) -> usar Ghidra + ExportPS2Functions.java.
- 17 overlays de codigo em `OLF\*.OLF`, todos carregados em 0x00756880
  (CLMR, DBLL, JPEG, MPEG, TRAC e minigames MG*). Precisam ser recompilados a parte.
- IRX carregados: CDSTREAM, LIBSD, SDRDRV, MCMAN, MCSERV, SIO2MAN, PADMAN, SCREAM, AUDVAG.
- Arquivos do jogo ficam em `game/` (ignorado pelo git). Nunca versionar.

## Toolchain
- PS2Recomp como submodulo (`PS2Recomp/`), build: `tools\build_ps2recomp.bat`
  (MSVC x64 + Ninja do Visual Studio 18 Insiders, Release).
- Upstream ccc1655 nao compila em cl.exe: usa `__attribute__((flatten/always_inline))`
  em ps2xRuntime/src/lib/gs. Aplicar `patches/ps2recomp-local.patch`:
  `git -C PS2Recomp apply ..\patches\ps2recomp-local.patch`
- clang-cl NAO e alternativa: falha em /Qspectre-, /GL e no SDL2/imgui do ps2xStudio.
- ps2x_tests: 6 falhas, todas em testes de rasterizacao paralela / alpha-test do GS.
- Ghidra 12.1.2 + extensao ghidra-emotionengine-reloaded v2.1.39 (linguagem r5900:LE:32:default).
  Export headless: `tools\ghidra_export.bat` -> `recomp\config.toml` + `recomp\functions.csv`.

## Primeira recompilacao (2026-11-27)
- `ps2_recomp recomp/config.toml`: sucesso em ~3 min, 94.977 funcoes/labels -> 94.980 arquivos, 952 MB em recomp/output.
- 33.495 instrucoes nao decodificadas, concentradas em 8 funcoes: FUN_003efa10 (19.492),
  entry_0056e184 (12.472), entry_005bd604, entry_005c4450, entry_0056cfe0, entry_005bd500, caseD_20, caseD_30.
  Os bytes "crus" sao ASCII (ex.: 0x41455241 = "AREA") -> dados tratados como codigo.
  FUN_003efa10 vaza ate 0x5e27xx (os mesmos enderecos dos erros de Pcode do Ghidra).
  -> CORRIGIDO, ver abaixo.

## Mapa de memoria do segmento unico (0x00100000-0x005E4800)
| Intervalo | Conteudo | Tratamento |
|---|---|---|
| 0x00100000-0x0053E7F8 | texto principal EE | recompilar |
| 0x0053E7F8-0x0056CD00 | dados | limpar |
| 0x0056CD00-0x0056E240 | codigo de kernel (j p/ 0x0007xxxx -> roda em 0x8007xxxx) | limpar (HLE do runtime) |
| 0x0056E240-0x005CA700 | dados (strings/tabelas) | limpar |
| 0x005CA700-0x005D29A8 | codigo EE (364 ponteiros p/ ca; ctors/handlers) | recompilar |
| 0x005D29A8-0x005E4800 | dados | limpar |
| 0x00756880+ | overlays OLF (~130 jal do texto principal) | recompilar a parte |

`tools/ghidra/BullyFixCodeRanges.java` limpa esses intervalos antes do export
(roda automaticamente em `ghidra_export.bat` e `ghidra_rerun_export.bat`).

## Segunda recompilacao (com BullyFixCodeRanges)
- 17.327 funcoes + 76.507 labels -> 93.837 arquivos. 0 instrucoes nao tratadas, 0 "Unknown MMI".
- Restam so avisos de JR/JALR nao resolvidos (tabelas de salto / ponteiros), tratados com fallback.

## Requisitos do produto (mesmo modelo do CastlevaniaHoDPS3Recomp)
- Usuario final baixa so o nosso release e fornece a ISO do Bully (USA). Nada mais para instalar a mao.
- O instalador faz tudo: valida a ISO (hash), extrai (tools/extract_iso.py), baixa toolchain portatil
  (com checksum, em cache/), traduz (ps2_recomp + mapa de funcoes versionado no repo) e compila.
- Python embutido no release; launcher ja compilado (nao contem codigo do jogo).
- Barra de progresso em todas as etapas: cada etapa imprime `@progress <feito> <total>`;
  compilacao usa o `[N/M]` do Ninja (como ninja_progress do Castlevania).
- Build do usuario sem LTO: o link com /GL+/LTCG levou 30+ min e 11+ GB de RAM aqui.
- Depois: interface de usuario (launcher) e upscaling (resolucao interna maior / DLSS ou similar).
- patches/ps2recomp-local.patch tambem faz PS2X_ENABLE_LTO=OFF desligar /GL e /LTCG no MSVC
  (upstream so desligava o IPO do CMake; no MSVC o /GL ficava sempre ligado).
- Requisito de CPU: o Release usa /arch:AVX2 -> o usuario final precisa de CPU com AVX2.

## Execucoes (2026-11-27)
- run1: travou em 0x5CA700 (ctor da ilha 2 sem funcao) -> BullyFixCodeRanges recria funcoes da ilha.
- run2: travou em sceSifInitRpc (FUN_00117b28) rodando o codigo original da lib -> faltavam stubs SCE.
  tools/merge_sce_stubs.py junta os stubs do ps2_analyzer (banco sce-symbol-scanner embutido): 52 -> 274.
- run3: SIF RPC ok, IOP carregou os 7 IRX (SIO2MAN, PADMAN, LIBSD, SDRDRV, MCMAN, MCSERV, CDSTREAM),
  memory card consultado. Para em JAL 0x1f590c (FUN_001f58a0) -> 0x7583D0 = regiao de overlay.
  Aviso do IOP: "unhandled import cdvdman:14" no CDSTREAM.

## Overlays OLF (formato Metrowerks "MWo3")
Header 0x40 bytes: +0 magic "MWo3", +4 id (1..0x11), +8 load addr (0x756880), +0xC text size,
+0x10 data size, +0x14 bss size, +0x18/+0x1C faixa de ctors, +0x20 nome. Depois text+data crus,
carregados em endereco fixo, SEM relocacoes. Todos os 17 compartilham 0x756880.
O PS2Recomp NAO suporta overlays: precisa de recompilacao por overlay (prefixo de nome) e
despacho no runtime conforme o overlay residente.

## Tempo de build (MSVC, sem LTO, 16 jobs, 20 threads)
- Build completo ~38 min; 453 min de CPU somados. Mediana 3.2 s por unity, cauda ate 9 min.
- Isolar arquivos >256 KB com /O1 nao mudou o total (38.5 min). O custo e o volume.
- Qualquer mudanca no conjunto de funcoes muda ps2_recompiled_functions.h (8 MB, no PCH)
  -> rebuild completo.

## Suporte a overlays (implementado)
- O jogo carrega o ARQUIVO OLF INTEIRO (header incluido) em 0x756880; o codigo comeca em 0x7568C0.
  (Conferido: 964/1649 alvos de JAL internos caem em prologos com essa base, 101/1642 sem.)
- tools/olf_to_elf.py: OLF -> mini-ELF (header+text RX, data RW, bss) + .symtab com sementes
  (apos jr ra, prologos apos padding, ponteiros do data, alvos de JAL do ELF principal) +
  <NOME>.json com assinatura unica de 32 bytes por overlay.
- tools/ghidra_overlays.bat: Ghidra em cada mini-ELF -> recomp/overlays/<NOME>/{config.toml,functions.csv}.
- tools/stage_overlays.py: ps2_recomp por overlay, envolve em `namespace ovl_<NOME>`, headers
  proprios (include/ovl_<NOME>_functions.h), gera src/runner/ovl__registry.cpp.
- Runtime (patch): gancho `g_ps2OverlayLookup` em hasFunction/lookupFunction. O registry compara
  as assinaturas com a RAM e usa a tabela do overlay residente.
- run4: "[overlay] resident: MPEG", GsSetCrt NTSC entrelacado 640x448, frames enviados.
  Parou em setlocale@0x107DB8 (so chamado pelos overlays, o Ghidra nao criou funcao).
- tools/gen_extra_entries.py -> tools/ghidra/bully_extra_entries.txt (alvos overlay->ELF e
  enderecos do ps2_analyzer); BullyFixCodeRanges cria essas funcoes (107 novas).

## Build incremental de verdade
- tools/stage_output.py troca ps2_recompiled_functions.h/ps2_recompiled_stubs.h (que entram no PCH)
  por versoes fixas e poe em cada .cpp so as declaracoes que ele usa. Mudar o mapa de funcoes nao
  muda mais o PCH -> recompila so os arquivos afetados.
- Editar ps2_runtime.h (ou outro header do PCH) continua recompilando tudo.

## Ordem do pipeline (dev)
1. tools/ghidra_export.bat (ou ghidra_rerun_export.bat) -> recomp/config.toml + functions.csv
2. ps2_analyzer game/SLUS_212.69 recomp/analyzer/analyzer.toml; tools/merge_sce_stubs.py
3. ps2_recomp recomp/config.toml; tools/stage_output.py
4. tools/olf_to_elf.py game/OLF recomp/overlays/elf game/SLUS_212.69; tools/ghidra_overlays.bat;
   tools/stage_overlays.py
5. tools/build_game_nolto.bat; ps2EntryRunner.exe game/SLUS_212.69

## Travamento do Windows durante o build (2026-11-27 ~14:40)
- 16 cl.exe em prioridade normal + picos de ~1.3 GB por unidade pesada + WSL/Fusion abertos:
  pagefile chegou a pico de 6 GB e o Windows travou (sem reboot; build continuou).
- Defender (MsMpEng) escaneia os ~100 mil .cpp gerados e os .obj -> muito I/O.
- Correcao: build em prioridade BelowNormal e jobs = threads - 4 (tools/build_game_nolto.bat).
- Para o instalador: mesma politica, jobs limitados tambem por RAM (~1.5 GB por job) e sugerir
  exclusao do Defender para a pasta de build (o usuario decide; nao fazer sem pedir).

## Video de abertura (2026-11-27 tarde)
- Assinatura dos overlays precisa estar em CODIGO (o jogo reaproveita header/inicio como variaveis)
  e o overlay ativo e estado GLOBAL (cada thread do guest roda numa thread do host).
- IOP: implementado cdvdman #14 sceCdTrayReq (CDSTREAM checa a bandeja).
- LSN: o EE dava LSNs ficticios (0x100000+) e o IOP montava ISO virtual com outra numeracao ->
  CDSTREAM lia outro arquivo (dados nao-MPEG). Correcao: usar a ISO REAL nos dois lados
  (ps2xIOP/include/ps2x/iop/iso9660_image.h; EE registerCdFile e IOP searchFile usam LSN real).
  ps2EntryRunner.exe <elf> <iso> (ou PS2X_CD_IMAGE). Bonus: o usuario nao precisa extrair a ISO toda.
- run9: BULN.PSS em lsn=0xec27, feedES comeca com 000001b3, 10 quadros decodificados.
  Depois a thread principal fica em loop (0x758184: yield via RotateThreadReadyQueue) e o demux para
  apos 3 blocos de 64 KB: o ring nao e mais reabastecido. Leitura de stream: MPEG func_758980 ->
  func_154C70(4, ...) (cliente de stream do jogo, RPC para o CDSTREAM.IRX), com retry + delay.
  Proximo: descobrir por que o CDSTREAM para de entregar setores.
- Captura de tela: tools/capture_window.ps1 usa PrintWindow (copiar a tela pegou outra janela).
- Build incremental real: ~15-20 s quando so muda codigo de overlay/runtime fora do PCH.

## Primeira imagem: video de abertura (2026-11-27)
- O streaming do disco funcionava (PS2X_RPC_LOG: CDSTREAM sid 0x65686577, fn1 = ler 64 KB, fn3 = status).
  O jogo parava de ler porque o ring de 5x64 KB enchia: o demux nao consumia.
- sceMpegIsEnd@0x1653A8 (3 instrucoes) nao era reconhecido pelo analyzer -> codigo original da libmpeg
  lia campo nao preenchido pelo MPEG emulado. Agora em recomp/bully_manual_stubs.txt
  (merge_sce_stubs.py aceita o arquivo como 3o argumento).
- Causa principal: thread principal na prioridade 0 (padrao do runtime) cedendo com
  RotateThreadReadyQueue(1); as threads do video (0x757B30, 0x759DC0, prioridade 1) nunca rodavam.
  src/bully/bully_overrides.cpp (PS2_REGISTER_GAME_OVERRIDE) chama ps2xSetMainThreadPriority(1)
  (patch no EeScheduler.cpp, sem header para nao mexer no PCH).
- run15: logo da Rockstar e intro aparecem (capturas locais em runs/shots/run15_*.png, fora do git). Defeito: video em faixa achatada no alto
  e duplicado (provavel campo/entrelacado: GsSetCrt interlaced=1 frameMode=1).
- Diagnostico opcional por env: PS2X_RPC_LOG, PS2X_OVERLAY_TRACE, PS2X_WATCH="[*]addr[+off][/len];...",
  PS2X_THREADS.
- Unity build: adicionar arquivo em src/runner desloca os lotes seguintes (2598 unidades recompiladas).
  Pendente: lotes estaveis (UNITY_BUILD_MODE GROUP por hash do nome).
- Imagem duplicada CORRIGIDA: o jogo usa 2 buffers 640x224 (FBP 0 e 70) com GsSetCrt interlaced, FFMD=1.
  Com INT=1 e FFMD=1 o GS le so DH/2 linhas (como o PCSX2): gs_cpu_backend.cpp PresentFromLocalMemory
  divide a altura; ps2_runtime.cpp desenha campo de meia altura com altura dobrada (4:3). run16 ok.
- LENTIDAO (pendente): vsync em tempo real (~60/s), mas o video serve ~9 quadros/s (contador em
  mpeg+8 via PS2X_WATCH="0x7b26c0/12": +89 a cada 10 s). Proximo: perfilar decode/escalonador.

## Velocidade do video (2026-11-27 noite)
- PS2X_PERF_LOG mostrou guest_vps ~17 (jogo a ~28% da velocidade). tools/sample_profile.py
  (amostragem do RIP da thread do jogo + DbgHelp; PDB via tools/build_game_profile.bat, link /DEBUG)
  mostrou ~35% em unwinding de excecao (o runtime troca de thread do guest lancando
  EeDispatcherTransfer) e ~15% em EeScheduler::publishSnapshot (vetores/sort/mapas a cada operacao).
- Causa: o player de video tem 2 threads em loop de RotateThreadReadyQueue cedendo uma para a outra
  enquanto a terceira espera vblank; o yield nao contava ciclos, entao eram dezenas de milhares de
  trocas (excecoes) por vblank.
- Correcao (EeScheduler.cpp): RotateThreadReadyQueue conta 1000 ciclos de EE; publishSnapshot no
  maximo a cada 2 ms. Resultado: guest_vps 56-58, video ~28-29 qps (de 30), audio ~45k amostras/s.
- Pendente: o mecanismo de troca por excecao continua caro (~30% do perfil). Trocar por fibra/
  corrotina tiraria o resto; mudanca grande no runtime.

## Saida do video e tela de carregamento (2026-11-28)
- sceMpegIsEnd: tambem encerra por sequence_end + fila vazia + apresentacao concluida por 0,5 s
  (o Bully le o PSS pelo CDSTREAM e nunca dispara o EOF do stream de CD do runtime).
- SetupThread(stack=-1): a exclusao da area de pilhas de callback cobria [RAM-size, RAM), mas a pilha
  real fica em [sp-size, sp) -> callbacks nasciam em cima da pilha principal (ra do player sobrescrito).
- BullyFixCodeRanges: regioes de dados viram blocos nao executaveis; gen_extra_entries.py inclui
  ponteiros de dados para codigo fora de funcoes (868 funcoes novas, ex. thunk 0x100310).
- Unity build estavel: UNITY_BUILD_MODE GROUP por endereco (blocos de 2 KB, por overlay).
- CAUSA RAIZ da corrupcao (prefixo de caminho 0x730050, TRAC.OLF com lixo, memset de 32 MB):
  o heap do runtime (onde caem os malloc da newlib, que sao stubs) era limitado a 0x1F00000 para
  reservar 1 MB as pilhas de callback. O Bully faz malloc(13,5 MB) + malloc(11,6 MB) contando com
  memoria ate 0x1FF8000 (valor fixo no codigo): o 2o malloc voltava NULL, o heap 2 ficava com base 0
  e a arena de 6,7 MB do video caia sobre codigo/dados (0x13F740).
  Correcao: limite do heap 0x1FF8000 (kGuestHeapHardLimit, SetupHeap/EndOfHeap) e a area propria do
  runtime (pilhas e dados de callback) em 0x80000-0xF0000 (area do kernel do EE, emulado no host).
- Ferramentas: tools/watch_write.py (watchpoint de hardware com pilha do host; arma na criacao de
  thread), PS2X_FIO_LOG, PS2X_WATCH_MEMCPY, log hex do caminho no sceCdSearchFile.
- run45: tela de carregamento do Bully (Jimmy) com indicador animado; carrega SCRIPTS.IMG, IDE.IMG,
  TXDs, playlists de audio. Audio: captura (PS2X_AUDIO_CAPTURE) totalmente muda -> investigar.

## Audio (2026-11-28) - em andamento, NAO resolvido
- Stubs sceSdRemote/sceSdRemoteInit/sceSdTransToIOP so anotavam estado (silencio). Agora rodam o codigo
  original (recomp/bully_no_stubs.txt, merge_sce_stubs.py 4o argumento) -> RPC ao SDRDRV.IRX no IOP
  emulado -> SPU2 emulado. Audio do video: PCM 48 kHz estereo, interleave 512 (SShd tipo 1), ADMA core0,
  buffer IOP 0x95D80-0x9BD80 (2 metades de 0x3000).
- Causas de ruido achadas: (1) callbacks de stream assincronos ignoravam o retorno 0 (buffer cheio) e
  pacotes de tamanho impar eram perdidos -> desalinhamento L/R; fila ordenada com retentativa e staging.
  (2) sub-cabecalho de 4 bytes (FF A0 00 00) do private stream 1 era entregue. (3) cada pacote ia como
  PCM e ADPCM (callback do jogo registrado para os dois tipos -> copia dupla).
- Tempo: SPU2 segue o tempo do EE (eeTimeCycles no iop_emulator); cada sceSifCallRpc cobra 10000 ciclos
  de EE; o laco ocioso do IOP nao acorda mais num bloco do SPU2 no passado (dava 1 ciclo por iteracao).
  Com isso: 60 vblanks/s e audio limpo nos primeiros ~33 s.
- PROBLEMA ATUAL: com a contrapressao do demux pela fila de audio, o video trava (~40 s / 156 quadros);
  sem ela a fila cresce e descarta. Ritmo entre o demux HLE do runtime e o consumo de audio do jogo
  ainda nao bate.
- Experimento descartado: tirar stubs sceMpeg*/sceIpu* e rodar a libmpeg original sobre o IPU emulado
  (modelo PCSX2) -> video trava e repete o inicio com imagem/som corrompidos; IPU do runtime imaturo.
- Ferramentas: PS2X_SPU2_LOG (key-on, DMA, resumo por segundo com amostras do ADMA e volumes),
  PS2X_SPU2_DUMP=<addr IOP>, runs/audio_referencia_pss.wav (audio do PSS remontado offline = referencia).
- ATUALIZACAO: callbacks de stream de audio agora SINCRONOS (EeScheduler::invokeCurrent na thread que
  chamou o demux, encadeados pelo onComplete; recusa = tenta de novo no proximo demux), pacotes
  consecutivos juntados (ate 12 KB), um so tipo por pacote (PCM, nao PCM+ADPCM), sem contrapressao
  pela fila (o jogo so drena audio depois que o video comeca). Tempo IOP: trabalho de RPC e
  "pre-pago" (descontado do proximo runEeCycles) e o SPU2 segue o relogio do IOP (prender ao tempo
  do EE travava esperas ativas do IOP: 2 vblanks/s). run68: video inteiro a 60 vblanks/s, audio limpo.
  Pendente: queda de velocidade depois do video (ate ~4 vblanks/s) e a fila de audio cresce (~26 aceitos/s).

## Movie audio: in order (run71)

- Diagnosis (`PS2X_SPU2_ADMA_TRACE=1`): the game writes each 1 KB block of the IOP ring (0x95D80, 24 blocks) right
  after the SPU2 plays it, correct. But its EE ring (48 KB) emptied for 0.3-0.4 s at a time: only ~40% of the ring
  cycles got new data and the SPU2 replayed stale blocks (stutter, "echo", audio stuck across scene changes).
- Cause: a refused audio packet (game buffer full) was only retried on the next demux call; the demux was also not
  bounded by audio, so the queue grew past 4096 packets and dropped the oldest (skips).
- Fix (MPEG.cpp / SIF.cpp): `mpegAudioKick` after every `sceSifSetDma` retries the queue as an async invocation;
  backpressure demux at > 256 pending audio packets; backpressured demux calls still pump the queue.
- Check: `tools/pss_audio_ref.py` (PSS -> reference WAV) and `tools/audio_xcorr.py` (envelope cross-correlation):
  before, 3/13 windows matched with offsets jumping +-100 s; after, 46/48 1-s windows matched at a constant +0.06-0.10 s.
- Diagnostics: `PS2X_AUDIOCB_TRACE=1` logs each audio callback (len, merged packets, result).
- Retries are many (~9k refused/s while the ring is full); not a speed problem in run71, but a candidate to trim.

## Movie audio: harsh / "blown-out" highs (run73)

- Levels matched the original (same peaks and RMS, no clipping); the capture had a jump every 256 samples
  (8.5x the average step) = a click at 187 Hz.
- `PS2X_SPU2_ADMA_DUMP=<file>` (raw core 0 AutoDMA blocks) vs the PSS audio stream: blocks drifted 4 bytes per
  callback against the 1 KB L/R interleave, so each block mixed the end of one channel with the other.
- Cause: the game's PCM callback skips the 4-byte private-stream sub-header (FF A0 00 00) itself; we had already
  stripped it, so every call lost 4 bytes of PCM. Fix: each merged callback gets one sub-header followed by the
  packets' data (`subHeaderBytes` in the event; pumpAudioQueue).
- After: 3191/3194 sampled blocks identical to the PSS byte for byte (the 3 others are after the movie end);
  click ratio 1.06 (reference 1.06).
- Note: `runs/audio_referencia_pss.wav` / older reference WAVs were not trustworthy; `tools/pss_audio_ref.py` output is.

## Depois do video: 2 fps no carregamento (run75-81)

- Causa: AUDVAG.IRX (streamer de audio, carregado apos o video) faz `while (sceSifBindRpc(&cd, 0xADDA) ... cd.server == 0)`
  sem esperar; o sifcmd 15/16 do IOP era stub (nunca preenchia `server`) -> IOP girando e o EE a 2 vblanks/s.
  `PS2X_IOP_IMPORT_STATS=1` mostra os imports do IOP mais chamados (library:ordinal@ra).
- Correcao: RPC IOP -> EE. IopHost::eeRpcServer/callEeRpc; BindRpc preenche client+0x24 quando o EE registrou o sid;
  CallRpc copia o envio para o buffer do servidor EE, roda a funcao do servidor como invocacao do EE, copia a resposta
  para o IOP e acorda a thread (IopKernel::wakeSleeping, fila de conclusoes drenada em runCycles). O sceSifRpcLoop do
  EE e stub (a thread do servidor sai), por isso o servidor roda direto.
- Funcoes que so existem por ponteiro e o Ghidra nao achou: 0x14ECE0 (`jr ra; move v0,a0`, endereco montado no delay
  slot de um j), 0x477AB0, 0x100220, 0x11E3C0, 0x11E5FC -> recomp/functions.csv + tools/ghidra/bully_extra_entries.txt.
- Overlays: o Metrowerks poe os CONSTRUTORES no segmento de DATA (tabela em header+0x18/0x1C). 11 dos 17 overlays.
  CLMR (roupas) chamava 0x75EC80 nao recompilado. tools/olf_to_elf.py agora semeia os ctors e marca o data como RWX.
- Estado (run81): carrega TRAC/CLMR, LOADSC*.TXD, *.DAT, WORLD.IMG/DIR; ultimo print do jogo
  "ClothingManagerImpl::BuildPlayer started". Depois: tela preta so com a letra do BULLY, nenhuma leitura de disco,
  so a thread principal viva rodando IA de pedestres (FUN_004d00a0/4cfd00/485340), ~25 vblanks/s (perfil: troca de
  thread por excecao + IOP). Falta descobrir o que o estado de carregamento espera.
- Ferramentas: tools/ghidra/DecompileAt.java (decompila funcoes no projeto Ghidra), tools/mips_dis.py.

## Tela preta depois do BuildPlayer: VRNEXT (run82-83)
- `sample_profile.py --stacks` (StackWalk64 nas funcoes recompiladas) mostrou FUN_004d00a0 (IA de pedestres) sem
  nunca retornar: o 2o laco comeca num indice aleatorio do VU0 (vrnext -> vsub.w vf0 -> vmul -> vadd -> vftoi0).
- Bug do recompilador: VRNEXT so avancava o gerador e nao escrevia ft; VRGET/VRINIT/VRXOR/CTC2 R tambem fora do
  hardware. Agora (vu_translation_helpers.cpp): R = LFSR de 23 bits (taps 4 e 22) guardado como 0x3F800000|bits,
  VRNEXT/VRGET escrevem em ft com a mascara de destino, VRINIT/VRXOR/CTC2 mantem o expoente 0x3F8.
- run83: passa para "AddPedActionNode Act/Conv/1_0x.act" e mostra "Welcome to Bullworth" (titulo da 1a missao) em
  fundo preto por minutos, ~38 vblanks/s. So 8 transferencias VIF no run inteiro: o 3D (RenderWare: VIF1 -> VU1)
  nao chega ao GS ou a cutscene nao comeca. Proximo passo.
- tools/build_ps2recomp.bat aceita um alvo (`ps2_recomp`): o ps2xStudio nao compila com o ImGuiFileDialog atual.

## "Welcome to Bullworth" parado (run84-92) - em investigacao
- PS2X_DMA_STATS=1: por frame ~1 VIF1 (so DIRECT = 2D/path2) + 1 GIF; [vu1] starts=0 xgkicks=0 -> nenhum 3D.
- O "BULLY" letra a letra = indicador de carregamento. Por frame o EE so consulta CDSTREAM fn4 (posicao) e o AUDVAG
  (0xBCFF: 0x200C = volume do stream 1, mais status). Nenhuma leitura nova de disco; CUTS.IMG e SCRIPTS.IMG nunca
  sao abertos (sceCdSearchFile).
- AUDVAG (lido com tools/mips_dis.py): servidor 0xBCFF em +0x9AB0, tipo 3 -> tabela de comandos em +0xA590
  (0x2000..0x201A); global +0xBE44 = buffer alocado por 0x2012 (ok, 0x161180). Threads IDLE (busy loop), DMA,
  FILE, TIMER; timers do IOP funcionam (PS2X_IOP_TIMER_LOG), DMA do core 1 para a SPU2 continua (522 x 2 KB).
- FUN_00147a30/00147e40 = streaming (estilo CStreaming): usa CDSTREAM fn4/1/3; sem pedidos pendentes.
- Diagnosticos novos: PS2X_DMA_STATS, PS2X_IOP_PEEK=addr,..., PS2X_IOP_THREADS, PS2X_IOP_TIMER_LOG,
  tools/sample_profile.py --stacks, DecompileAt.java lista chamadores.
- Proximo: descobrir o que o estado da 1a missao espera antes de abrir SCRIPTS.IMG/CUTS.IMG (decompilar o
  laco principal/estado do jogo a partir do que desenha "Welcome to Bullworth").
- Causa do "Welcome to Bullworth" (run94-99): o jogo para de desenhar o mundo enquanto 0x5E4FB8 (objeto da tela de
  carregamento) != 0 (FUN_001f5320). Tela aberta por FUN_001f6d80 (contador 0x5E4FA4), fechada por FUN_001f6c90.
  A que fica aberta vem do sistema de fade (objeto 0x686D30, FUN_001d4a70): fade para preto completo -> FUN_001d6380
  -> abre a tela; so fecha no fade-in, que ninguem pede (estado +0xA4 == +0xA8 == 1). SCRIPTS.IMG/CUTS.DIR SAO abertos.
- Web: PCSX2 roda Bully quase sem problemas e sem gamefix especifico (wiki.pcsx2.net/Bully) -> bug nosso.
- Proximo: descobrir quem deveria pedir o fade-in (script da missao 1 / cutscene FUN_0015cef0) e o que ele espera;
  ideal comparar com o PCSX2 (precisa da BIOS do usuario) no mesmo ponto.
- ATENCAO: prints temporarios [lscreen] em src/runner/FUN_001f6d80*.cpp e FUN_001f6c90*.cpp (somem no proximo stage).

## Passou do "Welcome to Bullworth" -> cutscene 3D (run100-114, comparando com PCSX2)
- PCSX2 v2.8.2 portatil em projetos/tools/pcsx2 (fora do repo), BIOS SCPH-39001 do usuario, PINE ligado (porta 28011).
  tools/pine_peek.py (le memoria do EE ao vivo), tools/pine_dump.py + tools/state_diff.py (compara estado),
  log do console do EE no PCSX2 (logs/emulog.txt) para comparar a sequencia de prints do jogo.
- 1) Relogio do jogo parado: CTimer (FUN_00210300) mede o frame com COP0 Count (FUN_002101e0); o runtime nunca
  avancava ctx->cop0_count -> Wait() dos scripts Lua nunca acordava. Agora MFC0/MTC0 Count chamam
  ps2xCop0Count/ps2xSetCop0Count (EeScheduler.cpp, contador de ciclos do EE) via extern local no codigo gerado.
- 2) Pool de objetos (CPool 220 x 0x2A0) estourava logo apos "CCutsceneMgr used": FUN_0038c9d0 instancia objetos de
  area cujo estado (+0x3D) != 5; no nosso o estado era 6 (1->2, 5->6). Causa: arredondamento. EE FPU arredonda para
  zero e CVT.W.S trunca; o runtime usava round-to-nearest (FPU_CVT_W_S = nearbyintf). Correcao: fesetround(FE_TOWARDZERO)
  na GameThread (como o "Chop/Zero" do PCSX2). Sem isso: 316 objetos a mais, pool cheio, new() NULL e jalr para 0.
- PS2X_TRACE_LOOKUP_FILE=runs/lua_bindings.txt (tabela {nome, funcao} dos bindings Lua, 1478) mostra a sequencia de
  chamadas dos scripts; PS2X_WATCH agora aceita ate 64 KB por item.
- run114: cutscene de abertura em 3D (barras de cinema, ceu), geometria quebrada (triangulos enormes) e ~15 vblanks/s.

## Geometria 3D quebrada na cutscene (run115-124)
- PS2X_XGKICK_DUMP=<arq>[,skip] grava os pacotes PATH1 (VU1 -> GS); tools/gif_dump.py resume (tags, vertices,
  ADC). No inicio 98% dos vertices saiam com ADC (nao desenha) e colapsados no centro -> erro antes do GS.
- PS2X_VU1_SNAP=<prefixo>,<skip>,<n> (+ PS2X_VU1_SNAP_RAM=1 grava a RAM do EE junto) e PS2X_VU1_TRACE=<arq>,<skip>,<n>
  (valores escritos por instrucao); tools/vu_dis.py desmonta o microcodigo/registradores/memoria do snapshot.
  O Bully usa MSCNT (continua em 0x1310: jr vi15), quase nunca MSCAL.
- O programa e de skinning: as matrizes dos ossos (memoria do VU1 ~0x2d5+) vinham com +-FLT_MAX/NaN. Na RAM:
  RpHAnimHierarchy -> RtAnimInterpolator (callbacks 0x2e6df0 etc., quadros-chave comprimidos int16).
- Bugs do recompilador corrigidos:
  1) MMI de permutacao errados: PEXEW (usado para montar o z do quaternion), PEXCW, PROT3W, PEXEH, PEXCH, PREVH,
     PINTH, PINTEH (mmi_translation_helpers.cpp, expressoes inline - o header do PCH nao muda).
  2) VU0 macro: escrita em vf0 era real (o jogo faz vsub.xyz vf0,... so pelas flags) -> vf0 virava lixo e todo
     vadd ..., vf0 (traducao da animacao) dava FLT_MAX. Agora descartada.
  3) VU0 macro nao atualizava MAC/STATUS: ops FMAC agora gravam MAC (Z/S) e STATUS Z/S + sticky (teste de caixa
     FUN_001313d0 le o SS). VCLIP com bits +/- trocados; VDIV por zero da +-FLT_MAX.
- run124: cutscene com carro, Jimmy e a mae, portao da escola e "Welcome to Bullworth". Falta: chao/predios (o
  mundo), texturas desbotadas, velocidade.

## Texturas de lixo na cutscene (run125-129) - em investigacao
- A cutscene de verdade (Jimmy sozinho no portao, como no PCSX2 aos ~160 s) so chega aos ~600 s no nosso (mais lento).
  Antes disso o nosso mostra o mundo visto de cima durante o "Welcome to Bullworth", onde o PCSX2 mostra tela preta
  (fade/tela de carregamento nao cobre a cena) - problema separado, anotado.
- Predios SAO desenhados, com textura errada (manchas rosa/ciano), personagens com textura ruidosa.
- PS2X_GIF_DUMP=<arq>,<skip> grava todos os pacotes GIF que chegam ao GS (+ <arq>.vram ao fechar, com PS2X_GS_ASYNC=0,
  e um autoteste [texread-selftest]). tools/gs_draws.py lista draws/uploads; tools/gs_vram_model.py replica os
  uploads e decodifica uma textura (T8/T4 + CLUT) em PNG; tools/gs_vram_check.py compara a VRAM do runtime com o modelo.
- Descartado: dados das texturas no EE (162/174 uploads identicos byte a byte a RAM do PCSX2 no mesmo ponto),
  upload/swizzle (VRAM do runtime == modelo em 585 mil bytes), leitura de texel T8/T4 (autoteste 0 erros em 3,9 mi),
  cache de pagina/threads do GS (PS2X_GS_ASYNC=0 PS2X_GS_THREADS=1 igual), CLD/CSM1, mipmap (MXL=0).
- Pistas abertas: cor de vertice muito baixa (ex. RGBA 10,10,8 -> textura quase preta em modulate) = iluminacao no
  VU1/EE; UVs com vertices (0,0) no meio de strips; comparar com um GS dump do PCSX2 da mesma cena.
- Corrigidos de passagem (nao usados pelo Bully): PSLLVW/PSRLVW/PSRAVW (operandos e lanes), PADDUH/PSUBUH (saturacao),
  PMFHI/PMFLO/PMTHI/PMTLO (128 bits).
- RESOLVIDO (run130-134):
  1) Cores de vertice ~8x escuras: VIF UNPACK V4-5 (RGBA 5:5:5:1) nao expandia (<<3 por componente, alfa <<7).
     ps2_vif1_interpreter.cpp. Cores pre-iluminadas dos predios vinham 28 em vez de 224, alfa 1 em vez de 0x80.
  2) Texturas trocadas: o jogo manda ~190 uploads de textura por frame numa unica DMA do GIF (PATH3) e alterna
     MSKPATH3 uma vez por upload no stream do VIF1 (o slot de textura e compartilhado). O runtime soltava a DMA
     inteira no primeiro unmask -> cada draw via a ultima textura do slot. Agora (ps2_memory.cpp, sem mexer no PCH):
     depois do primeiro MSKPATH3 o PATH3 vira fila de pacotes GIF (corte no EOP) e cada unmask solta UM pacote;
     sobras sao soltas no proximo envio ou reset do VIF. Os atalhos tryProcessNativeGif* ficam desligados nesse modo.
  - Diagnostico que achou: tools/gs_draw_textures.py (textura de cada draw), comparacao do atlas no EE com o PCSX2
    (identico) e o padrao U377/D1806 de tools/gs_draws.py; PS2X_DMA_STATS agora imprime [path3] mask/unmask/eops.
  - run134: cutscene igual ao PCSX2 (Jimmy, mae, portao, predio com tijolos, iluminacao). Falta: velocidade (~600 s
    para chegar onde o PCSX2 chega em ~160 s) e a fase do "Welcome" mostrando o mundo em vez de tela preta.

## Velocidade na cutscene (run135-149)
- PS2X_PERF_LOG: 2 vblanks/s na fase 3D (o PS2 faz 60). PS2X_DMA_STATS agora mostra [vu1cost] (ciclos/pares de
  instrucao do VU1) e [ioread] (leituras de GIF_STAT/VIF1_STAT/CHCR) - e da fflush (o log se perdia no taskkill).
- O "87% em FUN_00232988" (despachante de DMA do RenderWare) e o trabalho sincrono que roda dentro do kick do DMA:
  VIF1 -> interpretador do VU1 -> GS. Nao e espera em registrador (so ~17 leituras de GIF_STAT a cada 5 s).
- Volume: ~4,6 mi ciclos de VU1 por quadro (~1400 programas, ~1800 XGKICKs); o interpretador fazia ~5 mi pares/s
  (~190 ns por par). Para 30 qps precisaria de ~7 ns por par -> so com recompilador/JIT de microcodigo do VU1.
- Otimizacoes do interpretador (ps2_vu1_core.cpp, sem mexer no ps2_vu1.h que esta no PCH - estado extra numa tabela
  lateral por instancia): commit dos pipelines so nos slots ocupados (bitmask) e so quando algo vence; stalls
  (XGKICK) avancados em bloco ate o proximo vencimento; caminho rapido do resultado FMAC/sticky quando o expoente
  esta longe das bordas; vuNormalizeOperand inline (ps2_vu1_detail.h). Resultado: 2,0 -> 3,2 vblanks/s, imagem igual.

## Recompilador de microcodigo do VU1 (run150-156)
- PS2X_VU1_PROGRAMS=<dir> grava cada imagem de codigo do VU1 (16 KB, hash FNV-1a) e soma ciclos por (imagem, pc de
  entrada). Bully usa so 4 imagens; uma (mundo/predios) tem 88,5% dos ciclos, a de skinning 10,8%.
- tools/vu1_recomp.py <src/runner> runs/vu1code/*.bin gera src/runner/vu1img_<hash>.cpp + vu1img_registry.cpp
  (derivado de dados do jogo: fica no runner, fora do repo; stage_output.py preserva vu1img_*). Suporte em
  ps2xRuntime/src/lib/vu/vu1_recomp.h: registradores escritos na hora, mas cada leitura espera os mesmos ciclos de
  prontidao do interpretador; Q, pipeline de flags (4 ciclos) e XGKICK (1 qword/2 ciclos, copia progressiva) com
  ciclos reais; quirk do branch que le o VI antigo depois de IALU/LQI/SQI/MTIR. Aritmetica portada 1:1.
- VU1Interpreter::run usa a versao recompilada quando o hash da memoria de codigo bate (PS2X_VU1_RECOMP=0 desliga).
  PS2X_VU1_RECOMP_CHECK=1 roda as duas e compara registradores, flags, Q/I, memoria do VU e pacotes PATH1:
  180 mil programas, 0 diferencas. Os vu1img_* compilam com /O2 /Ob2 (CMakeLists: arquivos gigantes usam /O1).
- Velocidade na fase 3D: 3,2 -> ~6 vblanks/s (2,0 no inicio desta frente). Imagem conferida na cutscene.
- Proximo: o codigo gerado ainda paga checagem de prontidao, arrays de prontidao e contexto em memoria por par;
  dentro de um bloco basico quase tudo e calculavel na geracao (cyc local, stalls estaticos). E o GS: ~12% de espera.
- Regerar quando mudar o jogo/overlay: rodar com PS2X_VU1_PROGRAMS, depois tools/vu1_recomp.py.
- Patch: arquivos NOVOS do PS2Recomp precisam de `git -C PS2Recomp add -N <arquivo>` antes de gerar o patch
  (`git diff` ignora nao rastreados). iso9660_image.h faltava no patch desde a fase do ISO; agora entra.
- Otimizacoes do codigo gerado (run157-161), sempre conferidas com PS2X_VU1_RECOMP_CHECK (0 diferencas):
  ciclo em variavel local; analise estatica de stall por bloco basico (so checa leituras de registrador escrito
  ha menos de `latencia` pares no bloco, ou nos 3 primeiros pares do bloco); rotulos/dispatch so nos alvos reais
  (alvos de branch, retorno de BAL, entrada apos E-bit, constantes iaddiu vi,vi0 para JR); commitDue so onde se le
  Q/flags ou ha FDIV; fmac especializado por (op, dest) mas FORA de linha (inline em ~700 pares por imagem estoura o
  cache de instrucoes: 6,4 -> 5,6 -> 4,6 vps; fora de linha: 7,2).
- /fp:fast em todo o projeto deixava o compilador fundir a*b+c em FMA: o VU arredonda produto e soma separados.
  ps2_vu1_*.cpp e vu1_recomp.h agora usam float_control(precise) + fp_contract(off) (o interpretador tambem
  dependia disso: os resultados mudavam com o inlining).
- Medir: comparar guest_vps na MESMA janela de vsync (o quanto o jogo anda em 260 s e dominado pelo video).
  Fase 3D (vsync ~8200-8500): interpretador 2,0 -> 3,2 (otimizado) -> 7,2 (recompilado).
- Proximo gargalo: rasterizador do GS (threads do GS em DrawSprite/SampleTextureAxes/DrawTriangle; a thread do jogo
  espera ~50%). tools/sample_profile.py --threads lista CPU por thread.
- "Queda" intermitente no video (saida 1 sem mensagem) era o proprio tools/run_and_capture.sh: o taskkill global no
  fim matava execucoes iniciadas por outro script. Agora so mata o seu processo. Ficou em main.cpp um
  SetUnhandledExceptionFilter ([crash] codigo/endereco/modulo+offset; PS2X_CRASH_DUMP=<arq.dmp> grava minidump).
- Divisao atual (fase 3D, run165-167): GameThread 78% (VU1 recompilado ~50% dela, espera ~17%), GSThread 67% (56%
  ocioso), 8 workers de raster ~12% cada. Toda a espera da thread do jogo acontece dentro do kick de DMA
  (FUN_00232988 -> VIF1 -> VU1 -> GS): provavel espera do backend do GS a cada upload de textura (slots
  compartilhados, um upload por grupo de draws). Proxima frente: concorrencia do GS (snapshot de textura em vez de
  esperar, distribuicao para os workers).

## GS: fila de comandos (run168-173)
- tools/sample_profile.py --stacks --hoststacks <texto> agrega a cadeia de funcoes do runtime (ex.: das esperas);
  --name <thread> escolhe a thread. A espera da GameThread era GSCpuBackend::Enqueue (fila cheia) a partir de
  vertexKick: kMaxQueuedCommands=2048, mas um quadro 3D do Bully tem ~70 mil primitivas. Com 32768 a thread do jogo
  quase nao espera (2,8%) e a fase 3D foi de 7,2 para 8,4-8,8 vblanks/s.
- PS2X_GS_STATS (fase 3D): flushes/s transfer~475 + textureFlush~271 (upload de textura em slot compartilhado) e
  idle~4000; a GSThread fica ~57% ociosa, entao o GS nao limita agora. GameThread ~91%: VU1 recompilado ~65%.
- Proximo salto no VU1: gerar com registradores VF em __m128 locais (4 lanes de uma vez) e escrever o estado so nas
  saidas/chamadas; o resto (fila de flags, bkReg, prontidao) da ganhos de 5-10% cada.
- Pergunta do debugger (Threads): sao as threads do PS2 (EE de um nucleo so); uma roda e as outras ficam dormant/
  waiting, como no console. O paralelismo no PC e GS + 8 workers + IOP + audio.
- VU1 recompilado com SSE (fmacv __vectorcall fora de linha, caminho escalar so para lanes fora de 2..253) e uma
  funcao por bloco basico: o programa inteiro numa funcao fazia o MSVC reservar ~900 KB de pilha (0xC00000FD);
  /STACK:16MB no ps2EntryRunner por seguranca. Fase 3D: 7,2 -> ~12,5 vps.
- GS: a thread do GS (94% ocupada) desenhava ~400 primitivas/s "sozinha" (sem os workers). Motivos, vistos com o
  log [gsalone] (PS2X_GS_STATS=1): (1) spans de frame/depth calculados com o scissor (ate 2047x2047): o span do Z
  dava a volta na VRAM e "tocava" o frame; (2) depth contado mesmo com ZMSK=1 e ZTST=ALWAYS; (3) textura contada
  inteira (1024x1024) em vez dos texels amostrados. Agora: spans pela caixa da primitiva, depth so se lido
  (GEQUAL/GREATER) ou escrito, textura pela caixa UV/STQ dos vertices (+1 texel; REPEAT so se longe da borda).
  alone 400 -> 110/s (os que sobram leem o proprio frame, ex. blur), fase 3D ~12,5 -> 17,6 vps (run186).
- Depois do commit f2d7cd4 (17,6 vps):
  - Upload host->local nao espera mais os workers: so espera se a area escrita cruza paginas lidas/desenhadas
    pelo lote pendente ou em voo (FlushForVramWriteUnlocked). TEXFLUSH nao corta lote nao rastreado quando o cache
    de texturas nao pode ter copia velha (invalida na hora; o fim do lote trata como apos carga de paleta).
    flushes transfer 1265 -> 14/s, textureFlush -> 25/s, lote medio 280 -> 975 primitivas.
  - fmacv (SSE) trata lanes que dao zero exato (x-x, a*0, acc 0 + produto 0) sem cair no escalar.
  - Fila do GS: std::deque (MSVC aloca um bloco por Command) -> dois vectors trocados; progresso publicado a
    cada 256 comandos em vez de um lock por comando. PATH1 copia 16 bytes por memcpy e pula a espera por tag
    inteira. IOP: iequals sem std::tolower (locale). serviceIpuDma guarda o ponteiro do CHCR.
  - Fase 3D: 17,6 -> 20,4 vps (run194); VU1 conferido: 320k execucoes, 0 diferencas (run195).
  - Proximo grande ganho: rasterizar o GS na GPU (hoje o GS desenha na CPU; a thread do GS volta a ~98%).

## GS na GPU (paraLLEl-GS)

- paraLLEl-GS (Arntzen-Software/parallel-gs, LGPLv3+): emulacao do GS em compute shaders Vulkan, recebe os pacotes
  GIF crus, mantem a VRAM de 4 MB e tem SSAA 2x-16x. Checkout FORA do repo: C:\Users\mpoli\projetos\tools\parallel-gs
  (git clone + checkout_submodules.sh). Compila com MSVC; roda na RTX 5070.
- Build: cmake -DPS2X_PARALLEL_GS_DIR=C:/Users/mpoli/projetos/tools/parallel-gs (fica no cache do build-nolto).
  O CMake fixa CMAKE_MSVC_RUNTIME_LIBRARY em /MD antes do add_subdirectory (paraLLEl-GS forca /MT).
- Ligar: PS2X_GS=gpu (sem isso, rasterizador de CPU como antes; se o Vulkan falhar, volta para a CPU).
- ps2xRuntime/src/lib/gs/gs_gpu_backend.cpp: GSRasterBackend que ignora o trabalho ja interpretado pelo frontend e
  recebe tudo cru via GSRawSink (gs_gpu_backend.h): GS::processGIFPacket e GS::writeRegister repassam; os atalhos
  nativos de DMA (tryProcessNativeGif*) se desligam enquanto ha sink. O frontend continua interpretando (CSR,
  SIGNAL/FINISH etc.). Present: registradores privilegiados -> vsync() -> copia da imagem RGBA8 para a CPU.
  SMODE1 fica 0 (SetGsCrt e emulado em alto nivel): assume NTSC (CMOD=2, LC=32), senao vsync() nao devolve imagem.
- NAO mexer em gs_backend.h / gs_frontend.h / ps2_runtime.h / ps2_memory.h: sao incluidos por todo src/runner e
  recompilam tudo (~40 min). Por isso o sink fica em gs_gpu_backend.h e o estado em statics nos .cpp.
- PS2X_GS_GPU_DEBUG=<prefixo>: loga pacotes/bytes/VRAM a cada 300 frames e grava cada 1200o frame em <prefixo><n>.ppm.
- Primeiro resultado (run203): imagem correta (filme de abertura e cutscene 3D iguais a CPU), fase 3D ~22,4 vps
  (CPU: 20,4): o limite agora e a thread do jogo (VU1, frontend), nao o GS.
- Janela branca em 2026-11-30 ~00h: ate um programa raylib minimo pintando vermelho saia branco (PrintWindow e
  CopyFromScreen). Estado da maquina/monitor, nao do codigo; conferir a janela de novo com o usuario presente.
- Thread do jogo no modo GPU (run212/215, cutscene 3D): VU1 ~45% (codigo gerado ~20%, commitDueSlow 8%, fmacv ~12%),
  IOP ~13%, espera em EeScheduler::processDueDeadlines ~8%, advanceEeTimers ~4%.
- commitQ (vu1_recomp.h): instrucoes que so leem Q / iniciam FDIV comitam so o Q (bits de status disjuntos dos do
  FIFO de flags; com FSSET pendente cai no commit completo). Exato (320k execucoes, 0 diferencas), mas sem ganho:
  o commitDueSlow vem das leituras de clip (FCAND/FCOR por vertice), que precisam do FIFO em ordem.
- Proximo ganho grande provavel: rodar o VU1 em thread propria (como no hardware, em paralelo ao EE), ou o IOP.

## VU1 em thread propria (PS2X_VU1_THREAD=1)

- ps2_vu1_async.{h,cpp}: as transferencias DMA do VIF1 (interpretador VIF1 + microprogramas VU1 + saida PATH1/PATH2)
  rodam num worker, em ordem. Os bytes sao copiados no kick (como o DMA leria) e o DMA e dado como completo na hora
  (igual ao caminho sincrono). O EE espera o worker (sync) so antes de tocar GIF/VIF/FIFOs (0x10003000-0x10007000),
  memoria VU (0x11000000-0x11010000), registradores privilegiados do GS, kick de DMA do GIF, e entradas publicas do
  frontend do GS usadas pelas stubs. processPendingTransfers com GIF/VIF0 pendente sincroniza antes.
- Cuidado: o scratchpad (0x7000xxxx) com & 0x1FFFFFFF cai em 0x1000xxxx; tratado como falso positivo (antes, cada
  escrita no scratchpad esperava o VU1 e nao havia ganho nenhum).
- PS2X_VU1_THREAD_STATS=1: conta a cada 5 s as esperas por endereco/origem. Na cutscene sobra ~12/s, todas no CSR do
  GS (o jogo esperando o FINISH do frame), como no hardware.
- O callback do MSCAL/MSCNT so escreve vpu_stat se os bits D/T mudarem (roda no worker).
- Resultado (run220, PS2X_GS=gpu + PS2X_VU1_THREAD=1): cutscene 3D ~22,5 -> ~26,5 vps; imagem correta. O worker
  virou o caminho critico (~60% de CPU): VU1 + frontend do GS + gif_transfer do paraLLEl-GS.
- Leituras do GS (CSR) nao esperam mais o worker: o jogo faz polling do FINISH como no hardware. Escritas nos
  registradores de display (DISPFB/PMODE etc.) vao para a fila do worker (aplicadas depois do desenho anterior, sem
  o EE esperar). CSR continua imediato: um write-1-to-clear atrasado comia o VSINT seguinte e o jogo caia para
  ~9 vps (run224). Sem esperar a escrita do flip, a tela mostrava frames incompletos (sumiam as tarjas e objetos
  piscavam; usuario viu). Fila limitada a 2048 jobs. PS2X_VU1_THREAD_CSR_SYNC=1 volta a sincronizar tudo do GS.
- Resultado (run225): cutscene 3D ~35 vps estavel (era ~26,5), tarjas presentes, quadros consecutivos coerentes
  (PS2X_GS_GPU_DEBUG agora grava 6 quadros seguidos a cada 1200; tools: diff entre eles).
- Build: o build_game_profile.bat reconfigura o CMake a cada vez (~6 min de "Generating"), mesmo sem mudanca.
- Gargalo agora (run226): Vu1Thread 90% (codigo VU1 ~34%, commitDueSlow ~12%, fmacv ~15%, VIF1+frontend+paraLLEl ~8%);
  GameThread espera ~40%. Com GPU, o frontend so varre os tags GIF atras de SIGNAL/FINISH/LABEL (A+D) em vez de
  montar primitivas que ninguem desenha; commitDueSlow trabalha em variaveis locais (1 store no fim).
  Exato (320k, 0 dif.); cutscene ~35 -> ~37,5 vps (run228).
- Para chegar a 60: o VU1 (thread propria) e o limite. Ideias: analise estatica no gerador para nao empurrar flags
  de FMAC que nenhum leitor ve antes de serem sobrescritas (o FIFO e ~1/4 do custo), e tirar o gif_transfer do
  paraLLEl-GS da thread do VU1.
- Flags de FMAC mortas (gerador: compute_noflag): numa linha reta de pares (entrada so no inicio), o MAC/STATUS de
  um FMAC e visivel de 4 ciclos depois dele ate 4 ciclos depois do proximo FMAC; se nenhum FMEQ/FMAND/FMOR cai entre
  ele e 3 pares depois do proximo (dentro da linha), a entrada no FIFO e descartada e os bits sticky vao para a
  proxima (Vu1Rc::foldSticky). STATUS readers e FSSET nao sao suportados pelo gerador, logo nao ha outros leitores.
  38-65% dos FMACs por programa; exato (320k, 0 dif.); commitDueSlow 12% -> 7% da Vu1Thread; cutscene ~37,5 -> ~39 vps.
- Vu1Thread continua em 90%: codigo gerado ~37%, commitDueSlow 7%, VIF1 4%, fmacv ~12%, paraLLEl gif ~3%.
- Experimento (run232, revertido): tirar todo o rastreio de prontidao (vfRdy/viRdy/accRdy) do codigo VU1 gerado da
  so ~39 -> ~41,5 vps. Nao compensa perder a exatidao; o custo do VU1 esta na propria matematica/chamadas.
- Usuario (2026-11-30): bem mais proximo, mas o audio ainda corta e a imagem esta um pouco lenta. O audio corta
  porque o SPU2 produz amostras no ritmo do jogo emulado (~65% do tempo real); so some a 60 vps, ou com time-stretch.

## Travamento a ~9 vps (RESOLVIDO 2026-12-01, ver fim da secao)

- Sintoma: depois de alguns minutos (vsync 10000-20000, varia) o jogo cai para ~9 vps e nao volta; tela alterna entre
  os dois buffers (0/140) a cada vsync, audio em loop. O EE fica em 0x2336b8 esperando dois contadores globais
  (gp-0x1ED0 != gp-0x1ECC) que FUN_00232988 avanca: um enviador de texturas por PATH3 que espera GIF_STAT.M3P
  (PATH3 mascarado pelo VIF) e GIF_STAT.FQC != 0.
- Acontece com GPU com e sem thread do VU1; numa execucao so de CPU nao aconteceu ate vsync 19858 (1 amostra so).
- Causa provavel: a fila de PATH3 mascarada (g_ps2xPath3Gated / release-one da sessao anterior) acumula. Com
  PS2X_DMA_STATS=1, [path3] backlog= fica em 40-64 pacotes ja na cutscene e passa de 180-229 antes de travar.
  Liberar "uma textura (ate o 1o pacote IMAGE)" ou "1/4 das texturas" por desmascaramento NAO resolveu e
  estragou texturas (usuario viu) -> revertido para 1 pacote por desmascaramento.
- Proximo passo: emular o PATH3 por tempo (quantos qwords o GIF transfere entre o unmask e o proximo mask, pelos
  ciclos do VU1/EE no intervalo) em vez de regras por pacote; e fazer GIF_STAT.FQC refletir a fila mascarada.
- tools/run_watch.sh <nome> [s] [min_vps] [apos_vsync]: roda com audio e fecha sozinho se cair abaixo de min_vps.
  PS2X_MUTE=1 silencia (run_and_capture.sh silencia por padrao).
- Audio: time-stretch WSOLA no Spu2FrameRing (ate 1,6x); cortes na cutscene ~30 -> ~0 por intervalo.
- Investigacao (tarde 2026-11-30):
  - FUN_00232988 e o handler DMAC do jogo para VIF1 (1) e GIF (2) (registrado em 0x234c90 via func_1140F0); a
    rotina 0x2336b8 espera o anel de DMA por frame (cur gp-0x1ED0 ate end gp-0x1ECC; byte gp-0x1ED8) esvaziar.
    O handler, por tipo de entrada (byte 0x41/0x43/0x4F/1...), espera tudo ocioso (D1/D2_CHCR, VIF1_STAT, VPU_STAT,
    GIF_STAT) e chuta o proximo GIF DMA (0x145 em D2_CHCR), depois cur += 8.
  - No travamento a 9 vps falta UMA entrada (cur = end - 8) e os despachos do handler GIF caem a 0 (VIF1 segue):
    o handler deixa de chutar o ultimo GIF. Instrumentacao: PS2X_DMA_STATS -> [dmac] (o [dmaring] com enderecos
    fixos do Bully foi removido no commit; o estado do jogo se le dos snapshots PS2X_SNAP).
  - Tentativas: liberacao PATH3 por orcamento de ciclos do VU1 (mediana do backlog 40-64 -> 0, mas ainda trava);
    escoar PATH3 aberto no fim do VIF1; despacho de handlers DMAC nao reentrante (correto pelo hardware, nao resolveu).
  - Novo sintoma (usuario): preso na tela de loading (letras BULLY) a 60 vps: anel vazio, GIF a 60/s; parece esperar
    carregamento (IOP/CD?), nao o GIF. Pode ter vindo das mudancas no PATH3 desta tarde (nao confirmado).
  - GIF_STAT emulado so tem bits 0-3 (M3R/M3P/IMT/PSE) + FQC antigo em m_ioRegisters; APATH/PxQ/OPH sempre 0.
- Comparacao com PCSX2 (tools/pine_sample.py via PINE, porta 28011, ja ligado no PCSX2.ini): PINE le a RAM do EE mas
  devolve 0 para registradores de hardware (GIF_STAT/CHCR/VIF1_STAT), entao so da para ver o anel. No PCSX2, 150 s
  de jogo: anel vazio (cur == end) em 93% das amostras; entradas pendentes quase todas do tipo 0x42, no maximo 19 ms
  pendentes. Para os registradores do PCSX2 seria preciso o trace log dele (Settings > Advanced) ou o debugger.
- PCSX2 release nao tem trace log (categorias compiladas fora); config restaurada. Tentativa "segurar a conclusao do
  GIF DMA ate o PATH3 mascarado esvaziar + FQC/P3Q no GIF_STAT" (como o hardware) travou ja no inicio da cutscene
  (run252, entrada 0x21 no anel) -> desfeita (g_ps2xGifHeld fica sem uso). Estado atual: PATH3 por orcamento de
  ciclos (0,5 qw/ciclo), escoamento no fim do VIF1, fluxo livre com PATH3 aberto, handlers DMAC nao reentrantes.
  Melhor resultado ate aqui: trava ~vsync 18000 (run246/249). Comentario antigo no codigo: o Bully manda ~190
  uploads por GIF DMA e desmascara uma vez por upload.
- Investigacao (noite 2026-11-30, run253-256):
  - Desmontagem: FUN_00232988 so despacha a proxima entrada do anel com busy (gp-0x1ED8) == 0 e a flag de flip
    gp-0x1F39 == 0. Entrada 0x41/0x40 = "flip no proximo VBlank": liga a flag e pausa o anel; o handler INTC de
    VBlank (FUN_00232ef8) troca DISPFB, limpa a flag e continua o anel (ou chuta um GIF, busy++). Tipos: 1 = so VIF1,
    2 = so GIF, 0x21 = MSKPATH3 + GIF (espera M3P/FQC) + VIF1, 0x42 = contador, 0x4F = callback, 0x7F = salto.
  - FUN_002335e0 (fim do quadro) faz `di` e chama o handler (0x2337d4). O scheduler ignorava o `di` e entregava
    handlers pendentes no meio dele. Corrigido em EeScheduler.cpp: interrupcoes so entram com Status.EIE ligado
    (como o hardware); PS2X_DMA_STATS mostra irqdi= (quantas esperaram). Aconteceu 1 vez em 12 min. CORRETO MAS
    NAO ERA A CAUSA: run254/255/256 travaram igual (vsync 12700-13600, na cutscene, sem jogar).
  - PS2X_SCHED_STATS=1 ([sched] a cada 5 s): no "travamento" o EE NAO esta parado. calls=~21 mi/5 s (normal na
    cutscene: 0,4-3,7 mi), pc no laco de espera 0x2336b8-0x2336f0. Cada quadro tem so [flip, VIF1 0x1101] (nada de
    VU1/GIF: o mundo sumiu), e o jogo espera o VBlank girando nesse laco. O nosso runtime roda esse giro a ~15% da
    velocidade real (cada volta e uma chamada de funcao pelo despachante: ~4,4 mi/s, ~10 ciclos do EE cada) -> 9 vps.
    No PS2 o mesmo estado rodaria a 60 vps mostrando o quadro vazio.
  - Conclusao: o "travamento a 9 vps" e o estagio final do bug do cenario sumindo (arvores, ceu; usuario viu na
    cutscene logo depois que o carro sai). A causa a procurar e por que o mundo descarrega (streaming/carga), nao o
    anel de DMA. O giro lento e um segundo problema (desempenho de lacos de espera curtos).
  - Pista ainda nao verificada: [sched] mostra inv(rpc=0) e dmac(5=0) (SIF0) a partir do vsync ~7300 (fim do filme).
    Pode ser normal (o filme usava RPC com callback), conferir com PS2X_RPC_LOG/PS2X_FIO_LOG se o streaming do
    mundo (\STREAM\WORLD.IMG) continua lendo durante a cutscene.
  - run257 (PS2X_RPC_LOG=1): o streaming do Bully e a RPC sid 0x65686577: fn2 = pedido de leitura {canal, endereco
    no EE, LBN, setores} (pc 0x154c54), fn4 = consulta (devolve o LBN onde o drive parou; o pedido terminou quando
    vale LBN+setores), fn1/fn3 = stream do filme. No nosso IOP o sceCdRead termina na hora. Na cutscene os pedidos
    fn2 caem a zero (vsync 7750: 96, 8000: 76, 8250: 10, 8500: 3, depois do 8664 nenhum) enquanto o fn4 continua
    sendo chamado e um stream de fundo anda devagar (0x0a97xx, 24 setores a cada ~59 consultas). Os ultimos pedidos
    terminaram (fn4 devolveu LBN+setores). Ou seja: o jogo PARA DE PEDIR dados do mundo ~4000 vsyncs antes do 9 vps.
    Proximo passo: ver no PCSX2 (breakpoint em 0x154c54 ou PINE no buffer 0x649280) se ele continua pedindo fn2 nessa
    parte da cutscene, e no nosso por que o gerenciador de streaming deixa de enfileirar.
- CAUSA E CORRECAO (2026-12-01, run261-270): bug do despachante, nao do jogo. Repro: depois da cutscene, socos (Z)
  repetidos; PS2X_AUTO_PUNCH=<vsync>[,<periodo>] aperta Quadrado sozinho (testes sem o usuario).
  - PS2Runtime::dispatchGuestBranch: quando a funcao chamada volta ao C, o despachante tratava "ctx->pc == entrada
    da funcao" como "voltou sem mexer no pc". Um checkpoint do scheduler bem numa chamada recursiva (Bully:
    0x233168 -> 0x2337f8 -> 0x233168, o flush de pacotes DMA do RenderWare) tambem deixa pc == entrada. O chamador
    seguia com o $sp dos quadros internos e pulava os epilogos; um $ra salvo era sobrescrito (0x240c00) e o jogo
    ficava para sempre na funcao de raster da camera (quadro vazio + espera de DMA: 9 vps, cenario sumido).
  - Correcao: uma flag ligada quando um checkpoint desenrola (eeCheckpointDue / checkpoint do despachante);
    dispatchGuestBranch propaga o desenrolar em vez de adivinhar; o scheduler limpa a flag (ps2_runtime.cpp +
    EeScheduler.cpp). Achado com a sonda [raeqpc] (PS2X_CALL_HIST=1: historico dos ultimos 64 despachos).
  - Verificado: run268 (20 min, vsync 50338) e run269 (15 min) com socos automaticos sem travar; run270 com
    PS2X_VU1_RECOMP_CHECK: 600 mil programas, 0 diferencas.
  - Tambem: CVT.W.S agora trunca e satura sem depender do modo de arredondamento (ps2_cvt_w_s); o modo do
    GameThread ja era "toward zero" e nao muda durante o jogo (checagem [mxcsr]), entao isso so corrige saturacao.
- (RESOLVIDO, ver secao "Minimapa, nuvens e arvores de perto somem") arvores perto do predio principal, ceu e minimapa somem/voltam quando o Jimmy anda (parado nao
  muda; no PCSX2 nao acontece; igual com o GS de CPU, entao e do lado do jogo). Heap descartado (o PCSX2 tem menos
  livre). Pista: troca de LOD -> modelo de perto nao carrega/desenha; comparar o array de streaming por modelo
  (0x622ca0) com o PCSX2 no mesmo ponto.

## Minimapa, nuvens e arvores de perto somem (RESOLVIDO 2026-12-01)
- Sintoma: alguns segundos depois da cutscene (quando a caixa de dica do canto some / comecam os socos) somem o
  minimapa, os textos do HUD, as nuvens e as copas das arvores perto da camera; no PCSX2 continuam.
- Causa: bug do runtime, nao do jogo. O leitor de cadeias DMA (ps2_memory.cpp, modo chain) parava em
  kMaxChainTags = 4096 tags e descartava o resto em silencio. Na jogabilidade a cadeia VIF1 de um quadro do Bully
  passa de 4096 tags (run303: ate ~6200). O que cai no fim do quadro se perdia: a passada de alpha/efeitos
  (nuvens, copas, brilhos aditivos), o HUD 2D e o MSKPATH3 final (desmascaramento do PATH3).
- Pistas que levaram la: os desenhos do HUD continuavam sendo chamados pelo EE (arestas de chamada por janela) mas
  nao chegavam a tela; [path3] mask/unmask, equilibrado antes, passou a ter ~1 mask a mais por quadro.
- Correcao: o limite virou so protecao contra cadeia em laco (1<<21 tags) e loga se for atingido. Com isso,
  [path3] volta a ficar equilibrado e o minimapa/nuvens/arvores ficam na tela (run303, run304).
- Diagnosticos novos (por variavel de ambiente): [dmachain] maxTags/over4096 no PS2X_DMA_STATS; PS2X_CALL_HIST=1
  tambem grava arestas de chamada (origem -> alvo) por janela em <PS2X_SNAP>/edgesNNNN.txt; PS2X_GIF_DUMP agora fica
  em GS::processGIFPacket + atalhos nativos (o gancho antigo so via o arbitro: faltavam HUD/PATH3 e o XGKICK do
  worker) e grava <dump>.tags (pc/ra do EE por pacote), que o tools/gs_draws.py mostra.

## Velocidade e resolucao (2026-12-01 noite)
- Medicao (sample_profile.py --stacks --inclusive, novo: tempo inclusivo por funcao): na jogabilidade a Vu1Thread
  (VU1 + entrega ao paraLLEl-GS) e o caminho critico; a GameThread espera ela no VIF1_STAT (sceGsSyncPath, mascara
  FQC|VPS) e o VU1 espera trabalho do jogo.
- Ganhos pequenos e exatos (VU1 conferido: 380 mil programas, 0 diferencas): escrita de VF no codigo VU1 gerado
  como um store vetorial (antes 4 stores escalares + load de 16 bytes = falha de store forwarding); contas dos
  timers do EE com divisor constante; o lock do GS GPU solto antes de esperar a copia de volta.
- IOP: ~93% das instrucoes eram uma thread do AUDVAG.IRX em espera ativa (fila + relogio, sem dormir). Novo: pulo
  de espera ociosa no IOP (iop_emulator.cpp): uma thread que roda 4096 instrucoes sem efeito colateral (escrita fora
  da propria pilha, acesso a hardware ou import HLE alem do relogio) e sem IRQ pendente dorme ate o proximo evento,
  como se estivesse ociosa. IOP 25 mi -> 1,8 mi instrucoes/s, audio no mesmo ritmo. Nao acelerou o jogo (nao era o
  gargalo), mas libera CPU. PS2X_IOP_SPIN_SKIP=0 desliga; PS2X_IOP_PC_STATS=1 mostra as regioes mais executadas.
- Thread propria para o GS (gs_gpu_backend.cpp, GsFeedThread): o VU1 so enfileira os pacotes GIF/registradores;
  outra thread os entrega ao paraLLEl-GS em ordem. Leituras de estado do GS e o Present esperam o que foi enfileirado
  antes delas. Modo 2x: jogabilidade ~30 -> ~41-50 vps (run320). PS2X_GS_THREAD=0 volta ao modo antigo.
- Resolucao (fase 1): PS2X_GS_SSAA=4|8|16 liga o supersampling do paraLLEl-GS com saida em resolucao dobrada
  (1280x896); janela e textura acompanham. Bug achado: copyLatchedHostPresentationFrame supunha linhas de 640 px.
  Limite conhecido: efeitos que o jogo copia de uma parte da tela para outra podem ficar na resolucao original.
- Apresentacao direta (fase 2, padrao com PS2X_GS=gpu; PS2X_GS_SHARE=0 desliga): o scanout e copiado numa imagem
  Vulkan exportada (memoria externa) que o OpenGL da janela importa como textura; semaforos nos dois sentidos. Sem a
  volta pela CPU. Pegadinha (NVIDIA): a textura GL tem de ser criada por DSA com GL_TEXTURE_TILING_EXT =
  GL_OPTIMAL_TILING_EXT antes do glTextureStorageMem2DEXT, senao le zeros sem erro; reimportar apos mudanca de
  tamanho dava GL_OUT_OF_MEMORY, entao a imagem e unica (640x512 ou 1280x1024) e o quadro vai no canto.
  PS2X_GS_SHARE_CHECK=1 compara os pixels dos dois lados a cada 300 quadros.
- Ampliacao para a janela (fase 3): quando a janela e maior que a imagem, Catmull-Rom (9 taps) ate o tamanho da
  janela e depois o RCAS do FSR 1 (nitidez adaptativa) em resolucao final. PS2X_UPSCALE=0 desliga,
  PS2X_SHARPNESS=<stops> (0 = mais forte, padrao 0.25). F11 = tela cheia sem borda; PS2X_WINDOW=LxA define o
  tamanho inicial (uma janela maior que a tela e encolhida pelo Windows e a imagem saiu cortada embaixo, run327).
- DLSS: nao usado; precisa de vetores de movimento, profundidade e jitter que o jogo do PS2 nao fornece.
- Menu de opcoes (2026-12-02, ps2_options_menu.cpp): F2 (ou o botao central do controle) abre, por cima do jogo, uma
  tela no estilo da configuracao do sistema do PS2. Opcoes: resolucao (SSAA, muda na hora: o paraLLEl-GS e criado
  com dynamic_super_sampling, ~78 MB de VRAM, e a imagem compartilhada tem sempre 1280x1024; run332 trocou 2x -> 1x
  -> 16x -> 2x com o jogo rodando), renderizador (so este exige reabrir o jogo), ampliacao e nitidez, tela cheia (F11), volume, setas/WASD como analogico ou direcional, mostrar velocidade, painel de
  depuracao (F1). Salva em ps2x_settings.ini ao lado do .exe; as opcoes de inicializacao viram valores padrao das
  variaveis PS2X_* (a variavel ja definida no ambiente vence). Sem arquivo: GPU e 2x; VU1 em thread sempre
  ligado (PS2X_VU1_THREAD=0 ainda desliga, para testes). PS2X_SSAA_SWITCH_AT=<s>:<taxa>,... troca a resolucao
  sozinho (testes). Esc nao fecha
  mais o jogo (raylib usava Esc como tecla de saida). Com o menu aberto o jogo pausa: o EeScheduler segura a GameThread
  (e o IOP junto) no proximo vblank e o audio fica mudo; ao fechar, o vblank atrasado se reancora no agora (sem
  correr para compensar; run331: vsync parado 35 s, depois ~37 vps). PS2X_MENU_OPEN_AT=<s>[,item] abre o menu sozinho (capturas em testes).
- Teclado: setas/WASD agora vao para o analogico esquerdo por padrao (o Jimmy so anda pelo analogico).
- Widescreen (2026-12-02): o Bully le o tipo de TV da configuracao do sistema do PS2 (GetOsdConfigParam,
  screenType) e, com 16:9, desenha um campo de visao mais largo, tira as faixas de cinema das cutscenes e ajusta o
  HUD (minimapa continua redondo; run333/run334). PS2X_WIDESCREEN=1 informa 16:9 ao jogo e mostra a saida esticada
  para 16:9 (largura x 4/3). No menu: "Formato da tela" (vale ao reabrir, o jogo le o tipo de TV no boot). Padrao
  sem arquivo de configuracao: 16:9.
- Qualidade em resolucao alta (2026-12-02, run335-340): os "artefatos" do HUD (minimapa em degraus) aparecem no
  2x mesmo sem ampliacao/RCAS; no 1x ampliado ficam lisos so porque o bilinear borra tudo. Testado sem efeito
  visivel: backbuffer_promotion, disable_mipmaps (LOD0), super_sampled_textures, bilinear forcado (TEX1 reescrito:
  111702 escritas de TEX1 em 10 s, so 632 com MMAG nearest -- o jogo ja filtra quase tudo). Ou seja, os degraus sao
  a arte de baixa resolucao das texturas do HUD aparecendo. Caminhos reais: anti-aliasing pos-processo (FXAA/SMAA)
  na passada da janela, nitidez padrao menor (o RCAS realca halos em texto), ou substituicao/ampliacao de texturas
  (projeto grande). Ganchos de teste: PS2X_MENU_SCRIPT=<s>:<chave>=<valor>,... (ssaa, upscale, sharp, speed,
  bilinear, sstex, promotion, lod0, shot=<arquivo.png>), tools/png_crop.py para recortar/ampliar capturas.
- Suavizacao de bordas (2026-12-02): passada FXAA (estilo 3.11) na resolucao da imagem do jogo, antes da ampliacao
  (Catmull-Rom + RCAS). Suaviza a borda do minimapa, o "+", o cone e as linhas do mapa (run342, recortes em
  runs/textq); os degraus que sobram fazem parte da arte da textura. Menu: "Suavizacao de bordas" (ligada por
  padrao); nitidez padrao 7 -> 4 (o RCAS forte realca contorno em texto). Script: aa=0|1.
- Semaforos da apresentacao direta: um "GL terminou de ler" por quadro da janela acumulava esperas que so a proxima
  copia do Vulkan consumia (sem limite com o jogo pausado) ate vkCreateSemaphore falhar e o jogo cair (run341). Agora
  e um por copia, feito logo antes dela; se a criacao falhar, sincroniza direto (glFinish / wait_idle) e loga.
  run342: 12 min com 90 s de pausa no menu, sem falha.
- Shell de inicializacao no estilo do PS2 (2026-12-02, ps2_boot_shell.cpp): sem argumentos o programa abre num
  menu principal (Navegador, Configuracao do Sistema, Sair). O Navegador procura .iso/.bin na pasta do programa, em
  jogos/, na pasta do ultimo disco e no PS2X_CD_IMAGE; "Procurar arquivo..." abre o dialogo do Windows. Cada disco e
  identificado pelo SYSTEM.CNF (BOOT2) e marcado "Pronto para jogar" so se o ponto de entrada do ELF tiver funcao
  recompilada neste executavel. Iniciar extrai o ELF para cache/<ID>, monta a ISO e guarda last_disc no ini. Com o
  ELF fora da pasta do jogo, os arquivos cdrom0: (modulos IRX do IOP, overlays FLO, etc.) agora vem da imagem quando
  nao ha copia solta (iop_module_loader.cpp, ps2_vfs.cpp: open/stat); cartoes de memoria em memcard/ ao lado do .exe.
  Com argumentos (ELF + ISO, como os scripts de teste) o shell nao aparece; PS2X_SHELL=1 forca. Teste:
  PS2X_SHELL_AUTO=<s>:<acao>,... (up/down/left/right/ok/back/controls/shot=<png>); run343-347.
- Controles (ps2_controls.cpp): pagina "Controles" no menu de opcoes com 24 entradas (botoes, direcional, os dois
  analogicos), duas teclas e um botao de controle por entrada, captura por "pressione uma tecla", Backspace limpa,
  "Restaurar padroes". Salvo como ctl_<nome>=tecla1,tecla2,botao no ini. Substitui a opcao "Setas e WASD controlam"
  (WASD e setas ja vem no analogico esquerdo por padrao; IJKL no direito; direcional no teclado numerico).
- Visual compartilhado (ps2_ui.cpp): fonte, brilho, fundo, barra de selecao e guia de botoes do menu e do shell.

## Velocidade do VU1 (2026-12-02 tarde)
- Medicao com nomes de bloco: tools/sample_profile.py --map <ps2EntryRunner.map> (link com /MAP; o PDB deste build
  so tem simbolos publicos e o dbghelp nao acha linhas nem funcoes estaticas). Na cutscene a Vu1Thread fica 94-97%
  ocupada e a GameThread espera ~30% no VIF1_STAT. Custo espalhado: fmacv ~19%, blocos do programa a91f ~35%,
  commitDueSlow ~8-9%, processVIF1Data ~4,5%, despacho ~4%.
- Feito (exato: 220-360 mil programas, 0 diferencas): FMAC com caminho comum em linha (fmacvFast; casos de borda
  chamam o fmacv completo), fila de flags de 64 entradas com commit so perto de cheia, normalizacao pulada para
  operandos sabidamente normalizados no bloco (resultados de FMAC e VF0; ~1400 de ~2140 nv() viraram load),
  varredura de SIGNAL/FINISH pulando tags sem A+D, copia do XGKICK em blocos, contador de FSSET no lugar da busca na
  fila (a fila maior tinha piorado o commitQSlow).
- Resultado: cutscene ~41 -> ~43-44 vps (run360). Ganho pequeno: o custo e por instrucao do VU1 e esta espalhado.
  Para 60 vps precisa reescrever o recompilador do VU1 (registradores em variaveis locais por bloco, esperas do
  pipeline calculadas na geracao, flags so onde ha leitor).
- Rodada 2 (2026-12-02 noite), exata (220 mil programas, 0 diferencas): prontidao de 3-4 componentes de um registrador
  numa passada AVX2 (readyMax), clip e store do VU1 em linha com SSE, "c.bkReg = 0" repetido removido, e o contexto
  Vu1Rc nao e mais zerado a cada programa (~3 KB, ~32 mil programas/s): o relogio de cada programa comeca 4096
  ciclos depois do anterior, entao tempos de prontidao antigos ja estao no passado. Velocidade igual (~43 vps).
- Medida nova: PS2X_VU1_TIMING=1 imprime programas, ciclos do VU1 e ns por ciclo. Cutscene: ~32 mil programas/s,
  ~104 milhoes de ciclos do VU1/s, 8,2 ns por ciclo, ~85% da thread nos programas. Para 60 vps seriam ~145 milhoes
  de ciclos/s: precisa de <= ~5,8 ns por ciclo (~30% mais rapido). Cortar instrucoes de controle por par nao mudou
  o ns/ciclo; a proxima tentativa e tirar o encadeamento de tempo por par (cyc calculado estaticamente no bloco a
  partir dos tempos de prontidao na entrada: caminho mais longo num DAG) e juntar blocos para tirar o prologo de
  cada chamada (salva 10 registradores XMM).
- Rodada 3 (2026-12-02 noite), exata (380 mil programas, 0 diferencas), medida em ns por ciclo do VU1
  (PS2X_VU1_TIMING, cutscene):
  - tempos de prontidao como variaveis locais por bloco (carregados na entrada so os lidos, gravados nas saidas):
    8,2 -> 7,75 ns.
  - blocos vizinhos juntos em funcoes de ate ~1000 linhas (VU1_RECOMP_GROUP; saltos internos viram goto, o resto
    volta ao despachante): 7,75 -> 7,1 ns. 300 linhas: 7,5; 3000: 7,1; o programa inteiro numa funcao (~30 mil
    linhas, VU1_RECOMP_MERGE=1): 40 ns (o MSVC desiste de otimizar).
  - Cutscene ~41 -> ~45-46 vps (run373). Para 60 vps falta chegar a ~5,8 ns por ciclo.
- Rodada 4 (2026-12-02 noite): o relogio do par vai como argumento para fmacvFast/clip/store/storeInt e a gravacao de
  c.cyc so fica nos pares que chamam outra coisa (1583 -> 222 de 2260 pares); entrada da fila de flags nao e mais
  zerada. Exato (220 mil, 0 dif.), mas neutro: 7,1-7,25 ns por ciclo.
- Diagnosticos: o programa a91f tem 532 KB de codigo de maquina (~235 bytes por par); com o FMAC rapido fora de linha
  cai para 367 KB mas fica mais lento (8,5 ns), entao o cache de instrucoes nao e o limite principal. Sem registrar
  flags (experimento, inexato) daria 6,4 ns: as flags custam ~10%. O custo restante esta espalhado pelo desenho
  atual (um par = ~85 instrucoes, estado em memoria); 60 vps (~5,8 ns) pede outro desenho do recompilador do VU1
  (registradores do VU em registradores do host atraves de blocos, flags so com leitor, tempo estatico).
- Rodada 5 (2026-12-02): modo rapido no estilo do microVU do PCSX2 (padrao; PS2X_VU1_EXACT=1 volta ao exato, e o
  modo de conferencia PS2X_VU1_RECOMP_CHECK sempre usa o exato). O gerador emite as duas variantes de cada imagem
  (`<img>` e `<img>_fast`); o registro carrega os dois ponteiros.
  - Esperas do pipeline calculadas na geracao, por bloco: registradores escritos antes do bloco contam como prontos;
    dentro do bloco, `cyc += N` estatico. Nenhum tempo de prontidao e gravado em tempo de execucao (so a espera do
    Q/FDIV e o XGKICK continuam dinamicos).
  - Flags so onde alguem ve (compute_noflag_fast): observadores sao leitores de MAC, o slot depois do E-bit (as flags
    passam ao proximo programa) e JR/JALR (destinos desconhecidos). De cada observador, cada caminho para tras no
    grafo mantem os FMACs que encontra ate passar um a >= 4 pares de distancia. a91f: 660 de 753 FMACs sem entrada.
  - Bug achado: desde o FMAC em linha (4ac0eb6) o classify nao reconhecia `fmacvFast<`, entao a analise de flags do
    modo exato tambem estava desligada (0 de 0). Corrigido.
  - Resultado (run379/run380): 7,1 -> 4,66 ns por ciclo na cutscene (~4,1 no gameplay); a thread do VU1 caiu de ~86%
    para ~63-69% ocupada. Cutscene ~45 -> ~60 vps; gameplay ~33-38 -> ~48-60 vps. Imagem correta nas capturas.
  - tools/vu1_measure.sh <nome> [s] [intervalo]: roda mudo com autopilot e imprime ns/ciclo e vps por 1000 vsyncs.
- Resolucao 4x (2026-12-02, run382/run383): o paraLLEl-GS so tinha saida em 2x (as amostras extras do 8x/16x eram
  so mediadas). Com 16x em grade ordenada cada pixel do PS2 tem 4x4 amostras; a saida nova (quad_resolution_scanout)
  le uma amostra por pixel: 2560x1792 para 640x448. A ordem das amostras na VRAM segue o rasterizador (bits do
  indice: y0, x0, y1, x1). Mudanca no paraLLEl-GS (fora do repo) em patches/parallel-gs-quad-scanout.patch; o
  shader sample_circuit.frag vem pre-compilado em slangmosh.hpp e o checkout nao tem compilador (submodulos
  glslang/shaderc vazios), entao tools/pgs_inject_sample_circuit.py compila com um glslangValidator qualquer (o do
  emulador do Android SDK serve) e aponta o slangmosh.hpp para o SPIR-V novo. O modo vai na constante de
  especializacao 2 (32 = 16 amostras em 4x), porque a reflexao pre-compilada so conhece as constantes 0-2.
  - Runtime: PS2X_GS_SSAA=32 / menu "4x (2560x1792)" (padrao novo); imagem compartilhada com a janela 2560x2048.
  - Janela menor que a imagem (ex.: 1440p): reducao por media de area (grade n x n de amostras bilineares por pixel)
    em vez de um bilinear so, que serrilhava. Ou seja, o 4x vira supersampling no tamanho exato da tela.
  - Velocidade: igual ao 2x (~50-60 vps no gameplay, RTX 5070). Ganho visivel moderado (texto, HUD e bordas mais
    limpos); o limite agora e a resolucao das texturas do proprio jogo. super_sampled_textures: sem diferenca visivel.
- SSAA de verdade (2026-12-02, run387-398): medindo o scanout bruto (PS2X_GS_SHARE=0 + PS2X_GS_GPU_DEBUG), 100% dos
  blocos 2x2 (modo 2x) e 4x4 (modo 4x) tinham as amostras iguais: o supersampling NUNCA teve efeito no Bully; o
  "2x" era a imagem nativa ampliada. Duas causas, achadas com contagem de passes por FRAME e um shader de depuracao
  que pinta pixels "sem amostras validas" (tudo vermelho) e outro que le as fatias sem olhar a marca:
  1. Todo quadro o jogo desenha no buffer da tela pela vista de 16 bits (FRAME PSMCT16S, FBMSK 0x3fff: escreve so o
     bit 15 de cada metade, isto e, G7 e A7). O paraLLEl-GS rebaixa esses passes de "channel shuffle" para uma
     amostra. Novo hack no paraLLEl-GS: Hacks::super_sample_channel_shuffle (ligado; PS2X_GS_SS_SHUFFLE=0 desliga),
     e o renderer ja preserva as amostras nesses passes (color_preserve_samples).
  2. O jogo copia o quadro de outro buffer (fbp 0x118) para a tela como textura; textura lida em amostra unica
     descarta as amostras. super_sampled_textures do paraLLEl-GS agora vem ligado (PS2X_GS_SSAA_TEXTURES=0 desliga).
  - Resultado: 97% dos blocos 4x4 com amostras distintas; placa "BUS STOP" legivel na cutscene, bordas finas, muro e
    grama com detalhe (runs/quad c_/g_ old x new). Velocidade parecida (~50-60 vps no gameplay, RTX 5070).
  - A conclusao anterior ("degraus do HUD sao a arte das texturas"; "super_sampled_textures sem efeito") estava
    errada: era a falta de SSAA. Nao ha passe de borrado no jogo (nenhum desenho le o proprio quadro de volta) e
    quase todas as texturas tem MXL=0 (sem mipmaps), entao LOD/mipmap nao ajudam.
  - Janela menor que a imagem: reducao por area (+ RCAS quando a ampliacao esta ligada).
- Queda para 3 vps numa tela de carregamento (2026-12-02, jogo do usuario): uma funcao do jogo le, a cada quadro,
  uma tabela por um handle invalido; o endereco cai em KSEG2/3 sem TLB. Cada leitura lancava uma excecao C++
  (translateAddress) capturada no Load32: o desenrolar consumia a GameThread. Agora PS2Runtime::Load*/Store*
  testam o endereco antes (PS2Memory::isUnmappedTlbAddress): mesmo resultado (erro de endereco, leitura = 0), sem
  excecao; as 16 primeiras vao para o log ("[mem] unmapped ...", com o pc). Nao reproduzido nos testes automaticos.
- Trapacas (2026-12-02, ps2_cheats.cpp): pagina "Trapacas" no menu (F2). Le os .pnach da pasta cheats\ ao lado do
  executavel (formato PCSX2: byte/short/word/double/extended; extended 0/1/2 = escrita 8/16/32 bits, D/E =
  condicionais de 16 bits, ex. botoes do controle em 0x6D5DC2) e aplica os ligados a cada vblank. Escolhas no
  ps2x_settings.ini (cheat_on=<nome>). Patches que escrevem no codigo executavel (secoes SHF_EXECINSTR do ELF) sao
  listados como "nao suportado": o codigo foi recompilado para C++ e nao e lido da RAM. O arquivo de codigos do
  Bully (CRC 28703748) e local, fora do repo: vida, dinheiro, medidor de encrenca, relogio, sprint, invisivel,
  invulneravel (fontes: IRISHDEVELOPERDEV/pcsx2-cheats, gamehacking.org). Testes: PS2X_CHEATS_ON=<prefixo>|...,
  chave cheats=1 no PS2X_MENU_SCRIPT. Ainda nao testado no jogo.
  - Proximo passo possivel: patches de codigo (60 FPS, sem DOF, municao infinita, status 100%...) exigem aplicar a
    instrucao na recompilacao (PS2Recomp tem [patches] instructions no config.toml) ou gerar as duas versoes com
    uma chave em tempo de execucao.
- Fechamento do jogo na sessao do usuario (2026-12-03): o log acaba de repente, sem [crash] e sem evento do Windows.
  O jogo iniciou com 4 trapacas ligadas (vazaram do meu teste: o PS2X_CHEATS_ON era salvo no ini ao fechar o menu;
  corrigido, ligadas por variavel nao sao salvas). PS2X_CHEATS_PEEK mostrou que os enderecos dos codigos do PCSX2
  NAO batem com o nosso runtime: 0x1C68AC8 (vida) = 1.0 constante, 0x1C68AB0 (dinheiro) = 0, 0x1C682F8 = um float
  que varia, 0x6D5DC2 (botoes, usado pelos combos D/E) = 0. As trapacas escreviam em outros dados a cada quadro:
  causa provavel da corrupcao (thread saltando para pc=0) e do fechamento. Arquivo movido para cheats_unverified\.
  Pendente: entender por que o layout do heap difere do PCSX2 (e achar os enderecos certos).
  - Outros: o Granite reclamava de thread nao registrada a cada uso do dispositivo (133 mil linhas): agora todas as
    threads que usam o dispositivo registram o indice 0 (o acesso ja e serializado pelo mutex do backend). Novo:
    tratador vetorizado de estouro de pilha + reserva de pilha, dump padrao crash.dmp ao lado do exe
    (PS2X_CRASH_DUMP=0 desliga) e "[exit]" no log na saida normal.
- Trapacas desligadas por padrao (pedido do usuario): carregador, escrita no vblank e item do menu so com
  PS2X_CHEATS=1; cheat_on no ini e ignorado e some no proximo salvamento.
- Avaliacao de FPS (2026-12-03, run401, 4x + SSAA 16x real): cutscene 58-60 vps; inicio do gameplay perto da escola
  46-55 vps (igual ao de antes da correcao do SSAA, entao a GPU nao e o limite). Threads no trecho lento:
  Vu1Thread 87%, GameThread 77%, GsFeedThread 37%, MainThread 10%. No Vu1Thread: ~70% nos programas do VU1
  (a91f ~50%, 4,5-5,4 ns por ciclo, ~45 mil programas/s), resto em processVIF1Data (~7%), commitDueSlow (~3,6%),
  fmacv fora de linha (casos de borda), div e um pouco de interpretador. Nenhuma das duas threads principais
  chega a 100%: o jogo espera o VU1 (sincronia do VIF1) e o VU1 espera o jogo, entao o ganho vem de encurtar o
  trabalho do VU1 por quadro (registradores do VU em variaveis locais entre blocos, flags/commit, desempacotamento
  do VIF em SIMD) ou de sobrepor melhor as duas threads.
- Rodada 6 do VU1 (2026-12-03), so no modo rapido, medida no mesmo trecho da cutscene (PS2X_VU1_TIMING):
  - peculiaridade do desvio apos IALU resolvida na geracao (so o par anterior do mesmo bloco; local BKV), sem
    c.bkReg/c.bkVal a cada operacao inteira: 4,85 -> 4,61 ns por ciclo.
  - FMAC "relaxado" (fmacvRelaxed), como o microVU do PCSX2: sem verificacao de borda por instrucao (que obrigava
    o compilador a guardar vetores na pilha para o caminho lento); denormais zerados pelo MXCSR (DAZ|FTZ ligados
    so durante programas rapidos, o VU tambem zera), overflow limitado a +-FLT_MAX com min/max, flags de sinal e
    zero; O/U nao sao levantadas. Operandos: nv() (~6 instrucoes) virou cv() (clamp de 2). 4,61 -> 3,04 ns/ciclo.
  - Tentado e desligado: copia local dos registradores por grupo (VU1_RECOMP_LOCAL_REGS=1): 4,61 -> 4,91 (o MSVC
    mantem o array em memoria e as copias de 576 bytes custam).
  - Resultado (run404): inicio do gameplay que ficava em 46-55 vps agora 59-60; VU1 ocupa ~53% da thread
    (era ~70%). Imagem correta nas capturas. O modo exato nao mudou.
- Patches comutaveis em tempo de execucao (2026-12-03): no config.toml do jogo, [[patches.switchable]] com
  address/value/id; o ps2_recomp emite as duas versoes da instrucao (ou, para um desvio/chamada trocado por NOP,
  so o delay slot) escolhidas por ps2xRuntimePatchOn(id) (ps2_runtime_patches.cpp). writeToFile nao muda, mas o
  stage_output so reescreveu 4 arquivos. Menu: "Quadros por segundo" (30 / 60 patch; PS2X_60FPS=1) e "Desfoque de
  fundo" (PS2X_NO_DOF=1). Patches de Gabominated (PCSX2): 0x1F3AC8 slti v0,v0,2 -> 1 (espera 1 vblank por quadro)
  e 0x3DAD50 jal da profundidade de campo -> nop. Log: [perf] ganhou game_fps (trocas do buffer exibido).
  - Medido (run405-407): original 60 vps / 30 quadros. 60 FPS + sem DOF: cutscene 45 vps / 40-44 quadros,
    gameplay 35-39 vps / 32-36 quadros -> o jogo fica em camera lenta (o trabalho por segundo dobra; no PCSX2 o
    autor pede EE a 180%). Fica desligado por padrao ate o EE/VU1 aguentarem o dobro.
  - Sem DOF e o padrao (pedido do usuario). Sem DOF sozinho: imagem bem mais nitida ao fundo (predios, cerca, placas); velocidade parecida (54-60 vps no
    gameplay, a medicao oscila entre rodadas).
