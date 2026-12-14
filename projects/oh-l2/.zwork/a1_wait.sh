#!/bin/bash
# A1 守望：等 oh-demo1.log 出现 4 个 hilog dump 完成标记，然后提取结果。
HOST=192.168.5.209 USER=yp PASS=900929 PORT=22
PY="/c<home>/.workbuddy/binaries/python/envs/default/Scripts/python"
RUN="OH-L2/scripts/ssh_run.py"
export OH_SSH_HOST=$HOST OH_SSH_USER=$USER OH_SSH_PASS=$PASS OH_SSH_PORT=$PORT

for i in $(seq 1 20); do
  n=$("$PY" "$RUN" "grep -ac '=== HILOG DUMP END' /tmp/oh-demo1.log 2>/dev/null || echo 0" 2>/dev/null | tr -d '\r\n ')
  echo "[poll $i] dump markers: ${n:-0}"
  if [ "${n:-0}" -ge 4 ]; then
    echo "=== ALL DUMPS PRESENT, extracting ==="
    "$PY" "$RUN" "echo '=== dump markers ==='; grep -an '=== HILOG' /tmp/oh-demo1.log | head -20; echo '=== foundation/composer exit window ==='; grep -anE 'exit with code : (0|255)' /tmp/oh-demo1.log | grep -E 'foundation|composer' | tail -12; echo '=== log size ==='; wc -c /tmp/oh-demo1.log"
    cp_result=$?
    echo "extract rc=$cp_result"
    break
  fi
  sleep 60
done
echo "A1_WAIT_DONE"
