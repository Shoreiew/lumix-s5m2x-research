#!/bin/bash
cd ~/s5m2-emulator
ARGS="root=/dev/mtdblock0 slram=slram0,0x4012A0000,+0x00400000,slram1,0x4016A0000,+0x02060000 rootwait nr_cpu=1 nokaslr loglevel=7 console=ttyUSI0,115200n8 mem=160M init=/bin/sh"
(
  sleep 5
  echo ""
  echo "echo MARK_A"
  echo "mount -t proc proc /proc; echo proc_rc=\$?"
  echo "cat /proc/version"
  echo "echo MARK_B_INITTAB; cat /etc/inittab"
  echo "echo MARK_C_FSTAB; cat /etc/fstab"
  echo "echo MARK_D_DEV; ls -l /dev/mtdblock0 /dev/mtdblock1 /dev/mtdblock2 /dev/mtdblock3"
  echo "echo MARK_E_BINS; ls -l /sbin/init /bin/ps /bin/mount /bin/sh /bin/ls"
  echo "echo MARK_F_RCS; cat /etc/init.d/rcS"
  echo "echo MARK_G_ROOT; ls /"
  echo "echo MARK_H_USR; ls /usr"
  echo "echo MARK_I_PS; ps"
  echo "echo MARK_J_PROCS; for p in /proc/[0-9]*; do echo \$p \$(cat \$p/comm 2>/dev/null); done"
  echo "echo MARK_K_END"
  sleep 12
) | timeout 40 ./emulator/run.sh --full --args "$ARGS" 2>&1 | tail -140
