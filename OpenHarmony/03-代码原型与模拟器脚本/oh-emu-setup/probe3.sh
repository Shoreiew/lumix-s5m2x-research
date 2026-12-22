#!/bin/bash
echo "=== DOCS ==="
ls ~/s5m2-emulator/docs
echo "=== grep shell/root/uart ==="
grep -rniE 'root shell|root@|ttyUSI0|getty|login|console|socat|serial' ~/s5m2-emulator/docs ~/s5m2-emulator/README.md ~/s5m2-emulator/emulator/README.md 2>/dev/null | head -60
echo "=== grep 9p/sd-image ==="
grep -rniE '9p|virtio|sd-image|sd_image' ~/s5m2-emulator/docs ~/s5m2-emulator/emulator/README.md 2>/dev/null | head -40
echo "=== download status ==="
tail -5 ~/oh-emu/logs/download.log 2>&1
ls -l ~/oh-emu/images/ 2>&1
df -h /
