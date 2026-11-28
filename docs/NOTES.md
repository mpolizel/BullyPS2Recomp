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
