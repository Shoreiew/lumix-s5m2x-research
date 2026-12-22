# 423 · E1′：4.19 内核补 Android 菜单，并在 s5m2 模拟器验证 binder/ashmem

> 日期：2026-12-05｜对象：松下 GPL 源码树 `linux-4.19.124`（服务器 `~/e1p/src`）、
> s5m2 QEMU 模拟器（`~/s5m2-emulator`）、出厂内核配置 `work\unpacked\kernel\kernel.config.embedded`。
> 只跑模拟器；未连相机、未写 NAND、未上传。
> 证据：◆ 直证（日志/设备节点）｜◇ 推断｜○ 未验证。

---

## 〇、结论（4 条）

1. **出厂 `.config` 原样重编，4.19.124 能启动到用户态。** ◆
   GCC 14.2 编译，0 error，Image 13,965,320 B；模拟器里到 `sh-3.2#`，
   `Linux version 4.19.124 (builder) (gcc 14.2.0) #1 SMP`。
2. **打开 Android 菜单后，binder/ashmem 全部出现。** ◆
   Image 14,045,192 B，`[1.202703] ashmem: initialized`；
   `/proc/misc`：`vndbinder 59 / hwbinder 60 / binder 61 / ashmem 62`；
   `/dev/binder`（10,61）、`/dev/ashmem`（10,62）节点存在。
3. **旧内核编的外部模块仍可加载（MODVERSIONS CRC 兼容）。** ◆
   `pvc_dfs_lock.ko` → `DFS_RC=0`；`sdd.ko` → `SDD_RC=0`，`/proc/modules` 有
   `sdd 249856 ... (PO)`、`pvc_dfs_lock 16384 ... (PO)`。
   有一条告警 `sdd: no symbol version for pvc_dfs_unlock`，但加载成功（见 §四）。
4. **OH 6.1 的 init 第一段已经在 4.19 上跑起来了（补记，◆）。** ◇/◆
   补开 `CONFIG_BLK_DEV_INITRD=y + CONFIG_RD_GZIP=y` 后，用 r8 的 `ramdisk.img` 启动：
   `Unpacking initramfs...` → `Run /init as init process` → OH init 打印
   `Start init first stage`、`mount dev tmpfs`；随后卡在
   `Mount selinuxfs failed`（本内核无 SELinux）与 `Failed get fstab.required`（缺 system/vendor 分区），
   第二段 `exec "/bin/init"` 因 ramdisk 里没有 `/bin/init` 而失败（err=2）→ `Attempted to kill init` panic。
   **这不是 4.19 ABI 不兼容，是缺 OH 的 system/vendor 分区挂载。**

---

## 一、构建配方（可复现）

```bash
# 服务器 ~/e1p
mkdir -p src && tar -xzf ~/s5m2x/linux-4.19.124.tar.gz -C src --strip-components=1
cd src
cp ../factory.config .config                              # 出厂内嵌 .config（111,532 B）

# 必须 -f Makefile：根目录 GNUmakefile 需要 PVCPF_MTYPE=pvc04v 等环境变量
make -f Makefile ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- olddefconfig

# 开 Android 菜单
scripts/config --file .config --enable ANDROID \
  --enable ANDROID_BINDER_IPC --enable ANDROID_BINDER_IPC_SELFTEST \
  --enable ASHMEM --set-str ANDROID_BINDER_DEVICES "binder,hwbinder,vndbinder"
make -f Makefile ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- olddefconfig

# 编译
make -f Makefile ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- -j24 Image
```

产物：`arch/arm64/boot/Image`，SHA-256 `893369b3e2edacd998443954a75814cd4a1a04f2a613f1cb410724251372a896`，
`include/config/kernel.release` = `4.19.124`（与出厂 vermagic 同版本）。

### 1.1 上次失败的两个真因（◆）

1. **根 `GNUmakefile` 是松下自加的包装器**，要求 `PVCPF_MTYPE=pvc04v`、`PVCPF_SUBMODEL`、`PVCPF_HW_VERSION`；
   没设时 GNU make 直接报 `GNUmakefile:17: *** 配方在第一个目标前开始`。
   **绕法：所有 make 显式 `-f Makefile`。**
2. **之前用的是通用 arm64 defconfig**（`# CONFIG_ARCH_MILBEAUT is not set`），
   于是 `pcie-designware` 参与链接、`pcie-milbeaut` 没参与 ⇒ `undefined symbol milbeaut_pcie_num_lanes`；
   同时 objtool 被拉起、GCC 14 把它编挂。**换出厂 `.config` 后两问题都消失。**

---

## 二、启动验证（◆）

命令（注意 `--full` 必须放最后，否则 `--kernel` 会把 MODE 设成 `kernel`，丢掉 rootfs/RTOS/RAM 默认值）：

```bash
( sleep 18; echo ''; echo 'mount -t proc proc /proc'; ... ) | \
timeout 90 ./emulator/run.sh \
  --kernel ~/e1p/src/arch/arm64/boot/Image \
  --args "root=/dev/mtdblock0 slram=slram0,0x4012A0000,+0x00400000,slram1,0x4016A0000,+0x02060000 \
          rootwait nr_cpu=1 nokaslr loglevel=7 console=ttyUSI0,115200n8 mem=160M init=/bin/sh" \
  --full
```

关键日志（`~/e1p/e1p-android.log`）：

```text
[    0.000000] Linux version 4.19.124 (builder) (gcc version 14.2.0 ...) #2 SMP Sat Dec 5 14:48:55 CST 2026
[    1.202703] ashmem: initialized
[    1.416481] VFS: Mounted root (squashfs filesystem) readonly on device 31:0.
[    1.676960] Run /bin/sh as init process
sh-3.2#

/proc/misc:
 59 vndbinder
 60 hwbinder
 61 binder
 62 ashmem

ls -l /dev/binder /dev/ashmem:
crw------- 1 0 0 10, 61 ... /dev/binder
crw------- 1 0 0 10, 62 ... /dev/ashmem
```

- 设备节点权限是内核 misc 默认的 `0600`；OH 的 ueventd 配置里是 `0666 0 0`，
  由用户态 ueventd 改权限，内核侧不需要改。◇
- 环境注意：guest 的 busybox 没有 `head`/`tail`，脚本里用 `grep`/`sed`/`cat`；
  `/dev` 要在 `init=/bin/sh` 下手动 `mount -t devtmpfs dev /dev` 才看得到节点。

---

## 三、Android 配置增量（相对出厂 .config）

```diff
+CONFIG_ANDROID=y
+CONFIG_ANDROID_BINDER_IPC=y
+CONFIG_ANDROID_BINDER_DEVICES="binder,hwbinder,vndbinder"
+CONFIG_ANDROID_BINDER_IPC_SELFTEST=y
+CONFIG_ASHMEM=y
```

- `CONFIG_STAGING=y` 出厂已有；`CONFIG_SHMEM=y` 出厂已有（ashmem 的依赖）。
- 这份 4.19 树**没有 binderfs**（5.x 特性），`/dev/binder*` 由 `ANDROID_BINDER_DEVICES` 在
  `binder_init` 里用 misc device 创建——正好匹配 OH ueventd 的期望。◆
- `ANDROID_BINDER_IPC_SELFTEST=y` 是为验证加的；量产/后续构建可以关掉，避免 init 期多余开销。◇

---

## 四、模块兼容性（◆，`~/e1p/e1p-mod.log`）

```text
insmod .../pvc_dfs_lock.ko   → DFS_RC=0
insmod .../sdd.ko            → [21.793492] sdd: no symbol version for pvc_dfs_unlock
                               [21.806541] v11 sdd attach start
                               [21.809368] v11 sdd attach finish
                               SDD_RC=0
/proc/modules:
sdd 249856 0 - Live 0xffffff8000828000 (PO)
pvc_dfs_lock 16384 1 sdd, Live 0xffffff8000820000 (PO)
```

- **vermagic 一致**：出厂模块 `4.19.124 SMP mod_unload modversions aarch64`；
  新内核 `kernel.release = 4.19.124`、`PREEMPT_NONE`、`SMP`、`MODVERSIONS=y`，同串。
- `no symbol version for pvc_dfs_unlock` 不是错误：`pvc_dfs_lock.ko` 自身导出该符号时
  没有带 CRC（私有模块常见），sdd 引用时内核只告警，不拒绝加载。◇
- **未测**：`wlan.ko`（依赖 `cfg80211/mac80211`，在 rfs2 里，需要先挂 squashfs）；
  `nvmd.ko`（依赖 `pvc_pci_power`）；以及 OH 用户态真正 open/ioctl binder。○

---

## 五、与 OH 社区移植案例的对照（简述）

| 案例 | 做了什么 | 与本案的差别 |
|---|---|---|
| 树莓派 4B / 小米 6 / POCO F1 / 香橙派 5（vendor_opc） | OH 6.0/6.1 标准系统整机移植 | 都是公开文档 SoC + 主线/BSP 内核 + 开源外设驱动；没有闭源成像栈 |
| RK3568 DAYU200 | 标准系统全量 BSP（Camera/TP/LCD/WiFi/BT/sensor） | Rockchip 提供 rkisp 等内核驱动与 SDK，HDF 相机有现成 pipeline |
| Hi3516CV610 IPC 相机 | OH 上相机 SoC | 海思 SDK 自带 ISP/VPSS/VENC 驱动与工具链，不是"无 TRM 逆向" |
| 广州颐能 RK3568 AMP（OH Linux + RT-Thread） | CPU0–2 OH、CPU3 RT-Thread，OpenAMP/RPMsg/共享内存 | **架构最接近**"Linux+RTOS 异构"，但 RTOS 侧跑的是**新写的**实时任务，不是重宿主闭源 36 MB 成像应用 |
| 非华为手机刷 OH 的经验 | 相机最先废 | ISP/HAL3/传感器/AF 是厂商私有 blob，HDF 相机对接≈重写 |

**共同点：所有成功案例都依赖 SoC 厂商的内核/驱动/SDK。** 没有一个是"把厂商闭源 RTOS 应用搬到一个新 RTOS 上"。
⇒ 这些案例证明 OH 的 Linux 侧可移植、4.19 是官方支持基线（`kernel_linux_patches` 有 4.19/5.10/6.6），
但**不证明成像栈可搬**——那仍是全栈替换的生死线。

---

## 六、下一步

1. **OH 用户态 on 4.19**（E1′-c）：用 r8 的 `ramdisk.img` + `rdinit=/init` 起 OH init，看 4.19 缺哪些 syscall/驱动；
   s5m2 无 virtio-blk，`system.img/vendor.img` 挂不上 ⇒ 先只看 init/samgr 能走多远。
2. **wlan.ko / cfg80211 链**：挂 rfs2 后依次 insmod，补全模块兼容性结论。
3. **真机核验**（后续）：新 Image 写 program #3 属可盲刷恢复区（335），但仍应先在模拟器把 OH 用户态跑通。

---

## 七、OH init 首跑补记（2026-12-05 15:0x）

- 新 Image（含 initramfs）：`arch/arm64/boot/Image` = **14,110,728 B**，
  SHA-256 `34144fe62912df019e2375c4d26d5c5795a7eb85254021ab6fa1dabb004a6bcd`，
  `#3 SMP ... 14:58`。
- 启动日志（`/tmp/e1p-oh-init2.log` 摘录）：

```text
[    0.866607] Unpacking initramfs...
[    1.443766] Freeing initrd memory: 2732K
[    1.764917] ashmem: initialized
[    2.173052] Run /init as init process
[    2.383911] [pid=1][Init][INFO][init_firststage.c:215]Start init first stage.
[    2.385353] [pid=1][Init][INFO][device.c:33]mount dev tmpfs
[    2.401632] [pid=1][Init][ERROR][device.c:74]Mount selinuxfs failed. No such file or directory
[    2.415478] [pid=1][Init][INFO][init_mount.c:39]Cannot load fstab from command line, try read from fstab.required
[    2.418040] [pid=1][Init][ERROR][init_mount.c:42]Failed get fstab.required
[    2.419379] [pid=1][Init][INFO][init_firststage.c:174]Start init second stage.
[    2.430840] [pid=1][Init][ERROR][init_firststage.c:195]Failed to exec "/bin/init", err = 2
[    2.437372] Kernel panic - not syncing: Attempted to kill init! exitcode=0x0000ff00
```

- 结论：**OH init 的第一段能在 4.19 上执行**（包括 devtmpfs 挂载），说明 4.19 与该用户态之间
  没有立即的 syscall/ABI 阻塞；挡路的是 **system/vendor 分区 + fstab.required + SELinux**。
- ramdisk 里只有根 `/init`，**没有 `/bin/init`**；第二段 init 来自 system 分区。
- s5m2 模拟器没有 virtio-blk/9p，要挂 `system.img`（2 GiB）需要：
  ① 给 machine 模型加 virtio-mmio/blk（改 QEMU 源码，零风险）；或
  ② 把 `system.img` 拆到 SD 卡（SDHCI）并在 fstab/cmdline 指向它。
  两条都应在模拟器里做，不碰真机。

---

*423 完。合规：无密钥、序列号、公网 IP、口令、S9 内容。*
