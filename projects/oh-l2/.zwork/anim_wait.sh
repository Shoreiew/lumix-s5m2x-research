#!/bin/bash
PY="/c<home>/.workbuddy/binaries/python/envs/default/Scripts/python"
RUN="OH-L2/scripts/ssh_run.py"
export OH_SSH_HOST=192.168.5.209 OH_SSH_USER=yp OH_SSH_PASS=900929 OH_SSH_PORT=22
for i in $(seq 1 12); do
  out=$("$PY" "$RUN" "grep -c CAPTURE_DONE ~/oh-emu/anim-demo/capture.out 2>/dev/null || echo 0" 2>/dev/null | tr -d '\r\n ')
  n=$(echo "$out" | grep -oE '[0-9]+' | tail -1)
  echo "[poll $i] done=${n:-0}"
  if [ "${n:-0}" -ge 1 ]; then
    echo "=== CAPTURE COMPLETE ==="
    "$PY" "$RUN" "echo '--- frames ---'; ls -l ~/oh-emu/anim-demo/frames/ | tail -30; echo '--- capture.out ---'; tail -30 ~/oh-emu/anim-demo/capture.out"
    break
  fi
  sleep 30
done
echo ANIM_WAIT_DONE
