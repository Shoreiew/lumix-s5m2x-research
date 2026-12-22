#!/bin/bash
cd ~/s5m2-emulator
ARGS="root=/dev/mtdblock0 slram=slram0,0x4012A0000,+0x00400000,slram1,0x4016A0000,+0x02060000 rootwait nr_cpu=1 nokaslr loglevel=7 console=ttyUSI0,115200n8 mem=160M init=/bin/sh"
(
  sleep 5
  echo ""
  echo "mount -t proc proc /proc"
  echo "mount -t squashfs -o ro /dev/mtdblock1 /mnt/rfs2"
  echo "mount -t tmpfs tmpfs /dev/shm"
  echo "echo MARK_ETC; ls /etc"
  echo "echo MARK_INIT; ls -l /sbin/finit; ls /mnt/rfs2/bin | grep -E 'ps|strings|sh' "
  echo "echo MARK_STRINGS; /mnt/rfs2/bin/strings /sbin/finit 2>&1 | head -30"
  echo "echo MARK_FINIT_START"
  echo "/sbin/finit &"
  echo "sleep 1"
  echo "echo MARK_PS1; /mnt/rfs2/bin/ps.procps 2>&1"
  echo "echo MARK_PROC1; for p in /proc/[0-9]*; do echo \$p \$(cat \$p/comm 2>/dev/null); done"
  echo "sleep 2"
  echo "echo MARK_PS2; /mnt/rfs2/bin/ps.procps 2>&1"
  echo "echo MARK_END"
  sleep 10
) | timeout 40 ./emulator/run.sh --full --args "$ARGS" 2>&1 | tail -180
