#!/bin/bash
cd ~/s5m2-emulator
ARGS="root=/dev/mtdblock0 slram=slram0,0x4012A0000,+0x00400000,slram1,0x4016A0000,+0x02060000 rootwait nr_cpu=1 nokaslr loglevel=7 console=ttyUSI0,115200n8 mem=160M init=/bin/sh"
(
  sleep 5
  echo ""
  echo "echo MARK_A"
  echo "mount -t proc proc /proc"
  echo "echo PATH=\$PATH"
  echo "ls -l /bin/ps.procps /bin/finit /sbin/finit 2>&1"
  echo "echo MARK_B; ls -l /usr/pvc/bin 2>&1"
  echo "echo MARK_C; mount -t squashfs -o ro /dev/mtdblock1 /usr; echo mount_rc=\$?"
  echo "echo MARK_D; ls /usr/pvc/bin 2>&1"
  echo "echo MARK_E; cat /etc/rcS.d/* 2>&1"
  echo "echo MARK_F; cat /etc/default/rcS 2>&1"
  echo "echo MARK_G_FINIT; ls -l /sbin/finit; file /sbin/finit 2>&1"
  echo "echo MARK_H_END"
  sleep 12
) | timeout 40 ./emulator/run.sh --full --args "$ARGS" 2>&1 | tail -160
