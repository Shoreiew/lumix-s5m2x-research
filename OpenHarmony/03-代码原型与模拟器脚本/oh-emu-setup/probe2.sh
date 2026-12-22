#!/bin/bash
echo "=== RUN.SH 180-370 ==="
sed -n '180,370p' ~/s5m2-emulator/emulator/run.sh
echo "=== OBSERVE-CAMERA 1-200 ==="
sed -n '1,200p' ~/s5m2-emulator/emulator/tools/observe-camera.py
