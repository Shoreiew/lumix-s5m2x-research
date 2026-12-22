# OH-L2 — 把 OpenHarmony 做成 S5M2X 的主系统

> 这条线独立于 `<workdir>\analysis\` 下的固件逆向系列（443/444 那批），
> 所有产物都收在本目录，避免和别的项目互相干扰。
>
> 建立：2026-12-07　｜　状态：**暂停**（等下一轮继续）

---

## 一、这是什么

DC-S5M2X 的原始架构是 **RTOS 为主、Linux 为客**：
`loader1 → rtos.bin(T-Kernel) → compress_pr(应用) → CPU_ON(3) → U-Boot → Linux(160 MiB)`。

这条线要做的是**倒过来**：OH 当主系统、尽量多拿内存，成像管线以后再说（L2/L3 路线）。

已经做到：
- Linux 内存 **160 MiB → 1561 MiB（9.8 倍）**
- OH 在这套内存上**能稳定跑起来**（init + 服务 + samgr 真实运行）
- 卡在最后一步：`foundation` 进程启动后自己退出，导致 launcher 起不来

---

## 二、三条核心结论

### 1. 那 1274 MiB 不属于 RTOS（`440`）

SMU 池是 **compress_pr（应用）** 分配的，不是 `rtos.bin`：
分配器 `smuc.c` / `sfw_memory_smu_impl.c` / `smu_handler.c` 在应用里，
`7471 MB` 常量在 `compress_pr` 的 `VA 0x11D34BF6C`（`movz x1, #0x1D2F`）。

把应用的 `SMU_AllocMemory` 打成"永远失败"后，它**照样把 Linux 拉起来**，
而池子就腾出来了。见 `patch/`。

### 2. 安全半区不属于 Linux，怎么绕都没用（`439`）

- "安全世界" **不是独立 TEE**，就是跑在 S-EL1 的三个 RTOS 核
  （EL3 `0x08200408` 按 MPIDR 投核；全镜像 TEE/TZASC 字符串 0 命中）
- 安全半区 2 GiB 实测：取景待机时**只有 5 个非零字节**
- 但墙是 TrustZone 地址属性，不是使用率 —— TZASC 入口找不到，
  loader1/bootmon 不可恢复 ⇒ **墙后内存永远给不了 Linux**

### 3. 服务 exit 21 的真正原因是内核没有 SELinux（`441`）

子进程在 `ServiceExec` **之前**调 `setcon()`，内核回 EINVAL，子进程直接 `_exit(21)`。
`ServiceExec` 在 `setcon` 之后才打印，所以 436 观察到的"从不打印 ServiceExec"就是它。

给 4.19 打开 SELinux 并加载 OH 自带 `policy.31`（版本 31，正好等于 4.19 的
`POLICYDB_VERSION_MAX`）之后：

| 指标 | 前 | 后 |
|---|---:|---:|
| `failed to set secon` | 满屏 | **0** |
| `ServiceExec` | **0** | **431** |
| 退出码 21 | 大量 | **0** |
| samgr | 起不来 | ✅ `SAMGR: main called`，`CanRequest` 正常 |

---

## 三、目录

> **⚠️ 编号说明（重要）**：本目录里的 `439` / `440` / `441` **与 `<workdir>\analysis\`
> 下的同号报告没有任何关系**。`analysis\` 下另有另一位同事/另一条线的
> `439-S5M2X稳定调试路径总表…`、`440-服务模式0x4A任意写…`、`441-H3_descB_H_win_运行时补丁假阳性…`。
> **引用本目录的报告时，一律用路径**（如 `OH-L2\reports\440-…`），不要只写编号。
> 2026-12-07 建立本目录时，这三份报告就是从 `analysis\` 里搬出来的，目的就是断开这个歧义。

```
OH-L2\
  README.md                  ← 本文件
  reports\
    439-安全世界身份与安全半区实测.md      安全世界是谁 / 2 GiB 实测 / 墙不可绕
    440-L2突破-Linux拿到1561MiB.md        内存突破的完整方法、对照实验、浸泡结果
    441-SELinux打通-setcon归零与ServiceExec出现.md   根因、策略兼容性、前后对比
    442-sa_main家族集体exit0-根因收敛与hilog取证缺口.md   死因收敛到 AddSystemProcess、hilog 盲区、难点评估
    443-RTOS替换可行性与存储启动架构评估.md   stub 路线、RTOS 真实资源需求、flash/SD 账本与启动架构
  patch\
    06_compress_pr_noalloc.bin            补丁版 compress_pr（16 MiB，原厂容器格式）
    PATCH.md                              补丁字节、重打包方法、如何回退
  scripts\                    本目录用到的本地分析脚本（解压/打补丁/反汇编/扫描）
  research\                   442/443 的支撑调查（RTOS 替换四路调查报告）
  demo\                       OH demo 工作区（PLAN.md = 实施计划：开机画面/进入系统/极简/SD）
  server\                     服务器侧镜像的说明与同步脚本
```

---

## 四、服务器上的镜像：`~/oh-l2`

本地的 `patch/` 只是副本；**完整环境在服务器上**，统一收在 `~/oh-l2/`：

| 子目录 | 内容 |
|---|---|
| `patch/` | 补丁版 compress_pr |
| `dtb/` | `factory_big_1561.dtb`（OH 用）、`camera_big_1561.dtb`、`camera_big_1575.dtb` |
| `initramfs/` | `ohram10–17.cpio.gz`（17 = 最新：含 samgr 补丁 + /data 骨架预建） |
| `initramfs-src/` | initramfs 源码树（`init.sh` 等） |
| `analysis/` | samgr（原版/已补丁）、`init`、`sa_main`、`libselinuxadp.z.so`、`policy.31`、`foundation.json`、反汇编 |
| `cfgs/` | 从 system.img 抽出的 137 个 `*.cfg` |
| `data/datadirs.txt` | 从 cfg 推出来的 120 个 `/data` 父目录 |
| `kernel/` | SELinux 配置增量 + 开启前的 `.config` 备份 |
| `logs/` | 关键轮次的串口日志（`oh-sel` / `oh-sc` / `oh-sd` / `oh-ps` / `oh-sg` / `oh-big2`） |
| `scripts/` | 所有跑过的启动/实验脚本 |

**内核产物**：`~/e1p/src/arch/arm64/boot/Image`（14,475,272 B，带 SELinux）
——它留在内核树里（不在 `~/oh-l2`），因为要复用 E1′ 的构建流程。

把服务器镜像拉回本地：

```powershell
.\server\sync.ps1 -SshHost <主机> -SshUser <账号> -KeyPath <私钥路径>
```

> 脚本故意不写死主机/账号，凭据请自己传参。

---

## 五、复现配方

### 1) 内存（1561 MiB）

DTB 四个 memory 节点：

| 节点 | 起始 | 大小 |
|---|---|---:|
| `memory@4,03700000` | `0x4_03700000` | 160 MiB |
| `memory@4,0d700000` | `0x4_0D700000` | 32 MiB（洞 A） |
| `memory@4,19134000` | `0x4_19134000` | 56 MiB（洞 E） |
| `memory@4,2df00000` | `0x4_2DF00000` | 1313 MiB（池，跳过头部 15 MiB） |

```sh
fdtput -c DTB /memory@4,0d700000
fdtput -t s DTB /memory@4,0d700000 device_type memory
fdtput -t x DTB /memory@4,0d700000 reg 4 0d700000 0 2000000
# 其余两个同理
```

cmdline 里 `mem=1561M` **必须保留**（去掉客户机零输出）。

### 2) 内核（SELinux）

见 `server/kernel/selinux.config-delta`，然后：

```sh
make ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- olddefconfig
make -f Makefile ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- PVCPF_MTYPE=pvc04v -j20 Image
```

cmdline 加 `selinux=1`。

### 3) 启动 OH

```sh
cd ~/s5m2-emulator
export S5M2_SDHCI_BASE=0x19830000 S5M2_SDHCI_SPI=186 S5M2_SDHCI_GLUE=1
export S5M2_TIMEOUT=700 S5M2_LOG=/tmp/oh.log
ARGS='console=ttyUSI0,115200n8 mem=1561M loglevel=7 rdinit=/init.sh hardware=virt selinux=1'
ARGS="$ARGS ohos.required_mount.system=/dev/mmcblk0p1@/usr@ext4@ro,barrier=1@wait,required"
ARGS="$ARGS ohos.required_mount.vendor=/dev/mmcblk0p2@/vendor@ext4@ro,barrier=1@wait,required"
ARGS="$ARGS ohos.required_mount.data=/dev/mmcblk0p3@/data@ext4@nosuid,nodev,noatime,barrier=1,data=ordered,noauto_da_alloc@wait,required"
./emulator/run.sh --kernel ~/e1p/src/arch/arm64/boot/Image --dtb ~/oh-l2/dtb/factory_big_1561.dtb \
  --args "$ARGS" --sd-image ~/oh-emu/sd/sd3.img --ram 4041M \
  --qemu-args -initrd ~/oh-l2/initramfs/ohram17.cpio.gz --full
```

---

## 六、当前阻塞与下一步

### 阻塞

`foundation`（`/system/bin/sa_main /system/profile/foundation.json`）
启动约 2–10 秒后 **`exit 0`**，`bootevent.appfwk.ready` 永不置位 ⇒ launcher 起不来。

已经排除的：token 类型校验（914 次拒绝→0）、`ServiceChecker` 检查（selinux 拒绝→0）、
`/data` 骨架缺失（ENOENT 已消）。权限都放行了，它还是自己退出。

**`442` 已把死因收敛**：这不是 foundation 一个进程的病——所有 `sa_main` 宿主服务都在 exec 后
~7–40 秒内干净退出（412.3s 处 11 个进程同批死亡）；"静默"是 hilog 取证盲区（错误走
`HILOGE`→hilogd 内存缓冲，串口只看得到 KLOG 的 "Set process name"）；死点被源码+avc 收敛到
**SA 库加载之前的 `AddSystemProcess`（进程向 samgr 注册）路径**，与 access token 链断裂吻合。
**⇒ 下一步先做 ohram18 hilog 取证（`hilog -x > /dev/console`），拿到死因字符串再谈驱动。**
存储与启动架构结论见 `443`：rootfs 必须走 SD（OH system.img 2 GiB 装不进 256 MB flash），
真机 kernel/DTB 走"flash 一字节不写"的 EL3 投桩路线，RTOS 替换留给 L3。

OH demo（开机画面→进入系统→极简→SD）的实施计划见 `demo/PLAN.md`：六个里程碑（M1 取证
→ M2 foundation 存活 → M3 显示链 → M4 极简化 → M5 桌面 → M6 真机 SD），M1 为唯一硬门槛。

### 下一步（按顺序）

1. **手工跑一次 `sa_main` 抓退出原因** —— 别再猜。用 initramfs 挂好
   `/usr /vendor /data` 后直接执行，看它的 stdout/stderr
2. **实现 `access_tokenid` 驱动** —— 接口已反出：
   `/dev/access_token_id`，`ioctl = 0x40084102`（`_IOW('A', 2, u64)`），
   open 失败返回 -2（见 `analysis/init.dis` 的 `0x5df2c` 函数）
3. **binder 传 SID** —— `GetCallingSid()` 返回空，`selinux permission denied! callSid:` 为空
4. **补 cgroup** —— `/dev/memcg`、`/sys/fs/cgroup`、`/sys/fs/bpf` 都挂不上
5. **压 audit 洪水** —— permissive 下 unlabeled 拒绝刷屏（`audit_lost` 6000+），拖慢启动

### 两个实验性补丁（已在 `analysis/samgr.patched`）

| 偏移 | 原 | 改 | 作用 |
|---|---|---|---|
| `0xa84c8` | `b.ne`（token 类型检查） | `nop` | 跳过 TOKEN_NATIVE 校验 |
| `0xa752c` | 函数序言 | `mov w0,#1 ; ret` | `ServiceChecker` 包装恒放行 |

> 这两个是**实验手段**，不是正式方案。正式方案应该是补内核的 token/SID 传递。

---

## 七、还留在原处的相关报告

这几份是**固件逆向主系列**的一部分，没有搬进本目录（避免破坏 `analysis\` 的编号）：

- `analysis\436-OH在4.19上的可达边界.md`
- `analysis\437-RTOS内存上限与真空区回收.md`（内存账本 + 洞 A/E 实测）
- `analysis\419-Linux内存窗口扩容可行性.md`
- `analysis\251-DDR训练结果解析与8GiB定论.md`
- `analysis\255-SMU内存分配完整解析.md`（SMU 台账）
- `analysis\434-全栈替换可行性研判.md`
- `HANDOVER\H1-OH.md`（H1 线交接，§八 是内存天花板定论）

---

## 八、合规

本目录不含：密钥本体、相机序列号、公网 IP、SSH 账号/口令、S9 相关内容。
服务器凭据一律通过参数传入，不落在文件里。
