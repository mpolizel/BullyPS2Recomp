#!/bin/bash
# Runs the game muted with the autopilot, the perf log and PS2X_VU1_TIMING, captures the window every INTERVAL s,
# then prints the VU1 timing lines and guest vps averaged per 1000 vsyncs.
#   tools/vu1_measure.sh <name> [seconds=150] [interval=30]   (extra env vars, e.g. PS2X_VU1_EXACT=1, pass through)
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
NAME="$1"; SECS="${2:-150}"; INTERVAL="${3:-30}"
PS2X_PERF_LOG=1 PS2X_VU1_TIMING=1 PS2X_AUTO_PUNCH="${PS2X_AUTO_PUNCH:-1}" PS2X_MUTE=1 \
  "$ROOT/tools/run_and_capture.sh" "$NAME" "$SECS" "$INTERVAL" > /dev/null
LOG="$ROOT/runs/$NAME.log"
grep -a "\[vu1-timing\]" "$LOG" | tail -6
grep -a "\[vu1recomp\]" "$LOG" | tail -1
grep -a "guest_vps" "$LOG" | awk '{for(i=1;i<=NF;i++){if($i ~ /^vsync=/) v=substr($i,7); if($i ~ /^guest_vps=/) g=substr($i,11)}
  b=int(v/1000); s[b]+=g; n[b]++} END {for (b in s) printf "%dk:%.1f\n", b, s[b]/n[b]}' | sort -n | tr '\n' ' '
echo
