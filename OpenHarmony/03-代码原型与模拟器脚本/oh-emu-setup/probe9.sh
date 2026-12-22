#!/bin/bash
cd ~/s5m2-emulator
ARGS="root=/dev/mtdblock0 slram=slram0,0x4012A0000,+0x00400000,slram1,0x4016A0000,+0x02060000 rootwait nr_cpu=1 nokaslr loglevel=7 console=ttyUSI0,115200n8 mem=160M init=/bin/sh"
(
  sleep 5
  echo ""
  echo "mount -t proc proc /proc"
  echo "mkdir -p /dev/pts /dev/shm"
  echo "mount -t devpts devpts /dev/pts"
  echo "mount -t tmpfs tmpfs /dev/shm"
  echo "mount -t squashfs -o ro /dev/mtdblock1 /mnt/rfs2"
  echo "ls -l /mnt/rfs2/bin/ps.procps"
  echo "echo WATCHER_START"
  echo "( i=0; while [ \$i -lt 22 ]; do echo ===DUMP\$i===; for p in /proc/[0-9]*; do printf '%s ' \$p; cat \$p/comm 2>/dev/null; done; i=\$((i+1)); sleep 1; done ) > /dev/ttyUSI0 2>&1 &"
  echo "sleep 1"
  echo "exec /sbin/init"
  sleep 35
) | timeout 55 ./emulator/run.sh --full --args "$ARGS" 2>&1 | tail -220
