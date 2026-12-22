#!/bin/bash
cd ~/s5m2-emulator
ARGS="root=/dev/mtdblock0 slram=slram0,0x4012A0000,+0x00400000,slram1,0x4016A0000,+0x02060000 rootwait nr_cpu=1 nokaslr loglevel=7 console=ttyUSI0,115200n8 mem=160M init=/bin/sh"
(
  sleep 5
  echo ""
  echo "mount -t proc proc /proc"
  echo "mount -t squashfs -o ro /dev/mtdblock1 /mnt/rfs2"
  echo "echo MARK_A; grep -a -o '/[^ ]*ld-linux[^ ]*' /mnt/rfs2/bin/ps.procps | head -3"
  echo "echo MARK_B; /lib/ld-linux-aarch64.so.1 --library-path /mnt/rfs2/lib:/lib /mnt/rfs2/bin/ps.procps; echo ps_rc=\$?"
  echo "echo MARK_C; mount -o remount,rw /dev; echo remount_rc=\$?"
  echo "echo MARK_D; mkdir -p /dev/pts; mount -t devpts devpts /dev/pts; echo pts_rc=\$?"
  echo "echo MARK_E; ls -ld /dev/pts /dev/shm"
  echo "echo MARK_F; /sbin/finit &"
  echo "sleep 1"
  echo "echo MARK_G; for p in /proc/[0-9]*; do printf '%s ' \$p; cat \$p/stat 2>/dev/null | cut -d' ' -f2; done"
  echo "echo MARK_H; /lib/ld-linux-aarch64.so.1 --library-path /mnt/rfs2/lib:/lib /mnt/rfs2/bin/ps.procps; echo ps2_rc=\$?"
  echo "echo MARK_I; /sbin/finit &"
  echo "sleep 3"
  echo "echo MARK_J; /lib/ld-linux-aarch64.so.1 --library-path /mnt/rfs2/lib:/lib /mnt/rfs2/bin/ps.procps; echo ps3_rc=\$?"
  echo "echo MARK_END"
  sleep 8
) | timeout 40 ./emulator/run.sh --full --args "$ARGS" 2>&1 | tail -170
