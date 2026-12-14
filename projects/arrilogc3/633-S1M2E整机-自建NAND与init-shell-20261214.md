# 633 · S1M2E 整机推进：自建 NAND 证伪、`init=/bin/sh` 证明内核/rootfs 可用

2026-12-14 · 续 [632](632-S1M2E整机模拟器部署-20261214.md)。服务器部署 + 启动实测。未连接相机、未写固件/NAND。

**一句话结论。** ① 用 S1M2E 自己的 56 个分区（含 postboot1–5 与全部数据资源）**自建了 264 MB NAND 镜像**并在模型上启动——结果与用 S5M2X NAND 时**完全相同**（rootfs+init 到达、无 PSM、黑屏）⇒ **「缺 S1M2E NAND postboot」假设被证伪**。② 用 `init=/bin/sh` 启动**成功进入 root shell**（`sh-3.2#`）⇒ **内核与 rootfs 完全可用**，卡点在 **rc 启动脚本序列**，不在内核。

---

## 1. 自建 NAND（◆ 构建 + 启动验证）

| 项 | 值 |
|---|---|
| 镜像 | `nand_s1m2e.raw`，276,824,064 B（264 MiB） |
| SHA-256 前 16 | `89e4c537191eaf30`（第一版只含解密分区时为 `656d7d4b2ed65854`） |
| 几何 | page 2048 + spare 64，64 page/块，2048 块，保留 8 块，MBR 块 0 |
| 写入分区 | **56 个**：program、postboot1–5（含 A/B 副本）、eep_ow/adj/fix/act/exp、history、osdover/osddata、usbcharge、hm/hr/dsp/fstack/raw_kizu、ai_awb 等 |
| 缺失 | 仅 `loader2/3/storage`（TOC 中 size=0，本来就空） |
| 构建脚本 | `work/emu-s1m2e/build-nand-s1m2e.py` |

分区地址/大小取自 UPD TOC 记录（92 B：`name[12] + addr_a@12 + size@16 + addr_b@20 + flags@24 + sha256@28`）。

## 2. 启动结果（对比）

| 配置 | rootfs | init | icsm | NWA/dfs | PSM | 屏幕 |
|---|---|---|---|---|---|---|
| S5M2X 基线 | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| S1M2E + S5M2X NAND | ✅ | ✅ | ✅ | ❌ | ❌ | 黑 |
| **S1M2E + 自建 S1M2E NAND** | ✅ | ✅ | ✅ | ❌ | ❌ | 黑 |

⇒ NAND 内容不是卡点。

## 3. `init=/bin/sh` 反证（◆）

`--args "... rootdelay=0 nosmp maxcpus=1 init=/bin/sh"`：

```text
[    1.365487] VFS: Mounted root (squashfs filesystem) readonly on device 31:0.
[    1.604365] Run /bin/sh as init process
sh-3.2#
```

⇒ 内核、rootfs、控制台全部正常；**卡点在 SysV rc 脚本执行到 icc/icsm 之后**。

## 4. 差异定位：S5M2X 在 icsm 之后还有一串输出

| S5M2X 基线（`ctrl01`） | S1M2E（`s1m2e08`） |
|---|---|
| `NWA: modprobe pvc_eepromdrv` | — |
| `pvc_eeprom driver version 1.0` | — |
| `**** dfs process start ****` | — |
| 网络 sysctl 回显（约 12 行） | — |
| `PSM:` ×15 → 首屏 | — |

⇒ S1M2E 的 rc 在 `icsm` 之后**卡住或静默退出**；下一步要拿到交互控制台逐段执行 rc。

## 5. 下一路线（已确认可行）

1. **交互控制台**：`run.sh --serial unix:/tmp/s1m2e-console.sock,server=on` + 服务端 Python/socat 脚本，在 `init=/bin/sh` 下逐段执行 `/etc/init.d/...`，定位卡点脚本；
2. 或解包 rfs1/rfs2 看 `rc5.d` 里的 PSM 启动项（服务器无 `unsquashfs`，需本地实现 squashfs 读取）；
3. 一旦定位到卡点，再判断是否需要模型侧补齐（例如 pvc_eeprom/dfs 依赖的设备）。

## 6. 复跑

```sh
# 服务器：完整 NAND（自建）
TAG=s1m2e08 WAIT=80 NAND=/home/<user>/emus1m2e/nand_s1m2e.raw ~/emus1m2e/run-s1m2e.sh
# 直接进 shell（判据：sh-3.2#）
TAG=s1m2e09 WAIT=45 NAND=/home/<user>/emus1m2e/nand_s1m2e.raw \
  APPEND='root=/dev/mtdblock0 slram=slram0,0x4012A0000,+0x00400000,slram1,0x4016A0000,+0x02060000 rootwait nr_cpu=1 nokaslr loglevel=7 console=ttyUSI0,115200n8 mem=160M rootdelay=0 nosmp maxcpus=1 init=/bin/sh' \
  ~/emus1m2e/run-s1m2e.sh
```

## 7. 边界

- 自建 NAND **未被真机验证**（仅模型）；缺失的空分区（loader2/3/storage）按 TOC 本来就为 0。
- `init=/bin/sh` 下未做进一步命令注入（当前串口后端不可交互）。
- 仍未到首屏（C ❌）；因此 631 的两项断点实验仍无法在整机里做。
- 全部离线；相机与手上固件未动。
