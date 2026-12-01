#!/bin/bash
# Runs the game with the perf log and closes it as soon as it stalls (guest_vps below a floor after the boot), or
# after the time limit. Only this run's process is closed. Audio is on unless PS2X_MUTE=1 is set.
#   tools/run_watch.sh <name> [seconds=600] [min_vps=12] [after_vsync=9000]
# PS2X_WATCH_GRACE=<s> keeps a stalled run open that many seconds more (for diagnostics).
# Output: runs/<name>.log; prints the outcome (stall vsync or reached vsync) on exit.
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
NAME="$1"; SECS="${2:-600}"; MINVPS="${3:-12}"; AFTER="${4:-9000}"
EXE="$ROOT/PS2Recomp/out/build-nolto/ps2xRuntime/ps2EntryRunner.exe"
ISO="C:/Users/mpoli/projetos/Bully (USA)/Bully (USA).iso"
LOG="$ROOT/runs/$NAME.log"
cd "$(dirname "$EXE")"
PS2X_PERF_LOG=1 PS2X_MUTE="${PS2X_MUTE:-0}" "$EXE" "$ROOT/game/SLUS_212.69" "$ISO" > "$LOG" 2>&1 &
PID=$!
WPID=""
start=$(date +%s)
outcome="time limit"
while kill -0 $PID 2>/dev/null; do
  [ -z "$WPID" ] && WPID=$(cat /proc/$PID/winpid 2>/dev/null)
  sleep 5
  stall=$(grep -a "guest_vps" "$LOG" | awk -v a="$AFTER" -v m="$MINVPS" '{for(i=1;i<=NF;i++){if($i ~ /^vsync=/) v=substr($i,7); if($i ~ /^guest_vps=/) g=substr($i,11)}} (v+0)>(a+0) && (g+0)<(m+0) {print v; exit}')
  if [ -n "$stall" ]; then outcome="stalled at vsync $stall"; sleep "${PS2X_WATCH_GRACE:-0}"; break; fi
  if [ $(( $(date +%s) - start )) -ge "$SECS" ]; then break; fi
done
kill $PID 2>/dev/null; [ -n "$WPID" ] && taskkill //F //PID $WPID > /dev/null 2>&1
last=$(grep -a "guest_vps" "$LOG" | tail -1 | grep -o "vsync=[0-9]*")
echo "$NAME: $outcome ($last, $(( $(date +%s) - start ))s)"
