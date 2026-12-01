#!/usr/bin/env bash
# Roda o jogo recompilado por N segundos, capturando a janela a cada INTERVAL segundos.
#   tools/run_and_capture.sh <nome_da_execucao> [segundos=120] [intervalo=20]
# A ISO vem de $BULLY_ISO (padrao: a ISO do usuario em projetos/Bully (USA)).
# Saida: runs/<nome>.log e runs/shots/<nome>_<t>s.png
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
NAME="$1"; SECS="${2:-120}"; INTERVAL="${3:-20}"
ISO="${BULLY_ISO:-C:/Users/mpoli/projetos/Bully (USA)/Bully (USA).iso}"
EXE="$ROOT/PS2Recomp/out/build-nolto/ps2xRuntime/ps2EntryRunner.exe"
mkdir -p "$ROOT/runs/shots"
cd "$(dirname "$EXE")"
PS2X_MUTE="${PS2X_MUTE:-1}" "$EXE" "$ROOT/game/SLUS_212.69" "$ISO" > "$ROOT/runs/$NAME.log" 2>&1 &
PID=$!
t=0
while [ $t -lt "$SECS" ] && kill -0 $PID 2>/dev/null; do
  sleep "$INTERVAL"; t=$((t + INTERVAL))
  powershell -NoProfile -ExecutionPolicy Bypass -File "$ROOT/tools/capture_window.ps1" \
    "$ROOT/runs/shots/${NAME}_${t}s.png" > /dev/null 2>&1
done
# only this run's process: a global taskkill also killed runs started meanwhile by other scripts
WPID=$(cat /proc/$PID/winpid 2>/dev/null); kill $PID 2>/dev/null; [ -n "$WPID" ] && taskkill //F //PID $WPID > /dev/null 2>&1
echo "run $NAME: ${t}s, log runs/$NAME.log, $(ls "$ROOT/runs/shots/${NAME}_"*.png 2>/dev/null | wc -l) capturas"
