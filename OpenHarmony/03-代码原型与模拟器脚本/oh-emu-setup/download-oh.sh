#!/bin/bash
set -e
cd ~/oh-emu
HREF=$(jq -r '.objects[0].actions.download.href' logs/lfs.json)
echo "href_len=${#HREF}"
curl -L --fail --max-time 1800 -o images/ohos-arm64-desktop-r8.tar.zst "$HREF" 2>&1 | tail -5
echo "=== SIZE ==="
ls -l images/ohos-arm64-desktop-r8.tar.zst
sha256sum images/ohos-arm64-desktop-r8.tar.zst
df -h /
