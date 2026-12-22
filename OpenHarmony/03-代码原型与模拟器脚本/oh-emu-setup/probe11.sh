#!/bin/bash
cd ~/s5m2-emulator
ARGS="root=/dev/mtdblock0 slram=slram0,0x4012A0000,+0x00400000,slram1,0x4016A0000,+0x02060000 rootwait nr_cpu=1 nokaslr loglevel=7 console=ttyUSI0,115200n8 mem=160M init=/bin/sh"
(
  sleep 5
  echo ""
  echo "mount -t proc proc /proc"
  echo "mount -t squashfs -o ro /dev/mtdblock1 /mnt/rfs2"
  echo "echo MARK_LIB; ls -l /lib/ld-linux-aarch64.so.1 /lib/ld-2.31.so 2>&1; ls /lib | head -5"
  echo "echo MARK_DEV; ls /dev"
  echo "echo MARK_CMDLINE_PRE; for p in /proc/[0-9]*; do printf '%s ' \$p; tr '\\0' ' ' < \$p/cmdline 2>/dev/null; echo; done"
  echo "echo MARK_FINIT; /sbin/finit &"
  echo "sleep 1"
  echo "echo MARK_CMDLINE_POST; for p in /proc/[0-9]*; do printf '%s ' \$p; tr '\\0' ' ' < \$p/cmdline 2>/dev/null; echo; done"
  echo "echo MARK_PS; /mnt/rfs2/bin/ps.procps 2>&1 | head -10"
  echo "echo MARK_END"
  sleep 10
) | timeout 40 ./emulator/run.sh --full --args "$ARGS" 2>&1 | tail -160
