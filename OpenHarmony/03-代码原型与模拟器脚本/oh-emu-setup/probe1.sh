#!/bin/bash
echo "=== NET ==="
for u in https://gitee.com https://mirrors.tuna.tsinghua.edu.cn https://github.com https://repo.huaweicloud.com; do
  printf '%s -> ' "$u"
  curl -sI --max-time 12 -o /dev/null -w '%{http_code} %{time_total}s\n' "$u" || echo FAIL
done
echo "=== DISK ==="
df -h /
echo "=== HOST ==="
hostname; uname -m; nproc; free -g | head -2
echo "=== QEMU ==="
/usr/bin/qemu-system-aarch64 --version | head -1
~/ubverify/build/qemu-system-aarch64 --version | head -1
echo "=== S5M2 RUN.SH HEAD ==="
sed -n '1,80p' ~/s5m2-emulator/emulator/run.sh
echo "=== S5M2 README TAIL ==="
tail -60 ~/s5m2-emulator/README.md
