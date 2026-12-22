#!/bin/bash
cd ~/s5m2-emulator
ARGS="root=/dev/mtdblock0 slram=slram0,0x4012A0000,+0x00400000,slram1,0x4016A0000,+0x02060000 rootwait nr_cpu=1 nokaslr loglevel=7 console=ttyUSI0,115200n8 mem=160M init=/bin/sh"
(
  sleep 5
  echo ""
  echo "mount -t proc proc /proc"
  echo "mount -t squashfs -o ro /dev/mtdblock1 /mnt/rfs2"
  echo "echo MARK_SETUP"
  echo "mkdir -p /dev/shm/lib"
  echo "cp -a /mnt/rfs2/lib/. /dev/shm/lib/"
  echo "cp /mnt/rfs2/bin/ps.procps /dev/shm/ps"
  echo "chmod +x /dev/shm/ps"
  echo "echo MARK_BASE; /lib/ld-linux-aarch64.so.1 --library-path /dev/shm/lib:/lib /dev/shm/ps | tail -8"
  echo "echo MARK_FINIT; /sbin/finit &"
  echo "sleep 1"
  echo "echo MARK_PS1; /lib/ld-linux-aarch64.so.1 --library-path /dev/shm/lib:/lib /dev/shm/ps | tail -12"
  echo "sleep 2"
  echo "echo MARK_PS2; /lib/ld-linux-aarch64.so.1 --library-path /dev/shm/lib:/lib /dev/shm/ps | tail -12"
  echo "echo MARK_END"
  sleep 6
) | timeout 40 ./emulator/run.sh --full --args "$ARGS" 2>&1 | tail -90
