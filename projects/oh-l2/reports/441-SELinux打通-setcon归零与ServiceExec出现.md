# 441 — SELinux 打通：setcon 归零、ServiceExec 首次出现、samgr 真正运行

> 对象：DC-S5M2X V2.7（SC2006B），s5m2 模拟器 + OH 6.1 r8
> 日期：2026-12-07
> 前置：`436`（发现"30 个服务集体 exit 21/127"）、`440`（内存已不是瓶颈）
> 口径：◆ = 本轮实测；◇ = 高置信推断；○ = 未闭环
> 合规：无密钥、无序列号、无公网 IP、无口令、无 S9 内容。

---

## ⓪ 一句话结论

`436` 盯了很久的 "服务集体 exit 21/127"，**根因是内核没有 SELinux**：
子进程在 `ServiceExec` 之前调 `setcon()`，内核回 `EINVAL`，子进程**直接 `_exit(21)`**。

给 4.19 打开 SELinux、加载 OH 自带的 `policy.31` 之后：

| 指标 | 打开前 | 打开后 |
|---|---:|---:|
| `failed to set secon` | 满屏 | **0** |
| `ServiceExec`（`436` 说"从不打印"） | **0** | **431** |
| 退出码 21 | 大量 | **0** |
| 退出码 0（正常退出/被重启） | 0 | 298 |
| `samgr` | 起不来 | **`SAMGR: main called` + `InitProfile spend 19518ms`** |
| `bootevent.samgr.ready` | ❌ | ✅ 176 s |
| `bootevent.renderservice.ready` | ❌ | ✅ 494 s |

---

## ① 根因：一句话的因果链

从 `foundation` 子进程（pid 365）的完整日志可以逐行读出这条链：

```
104.463   Service warning -1 foundation, failed to set access token.      ← 警告，不致命
104.497   [SELINUX][ERROR] Failed to load ignore cfg!                      ← 配置缺失，不致命
104.655   Create directory '/data/storage/el1/bundle' failed, err=2        ← 目录没建好
105.317   Deal service foundation job end                                  ← 前置 job 正常结束
105.331   Failed to open realPath: /dev/memcg/perf_sensitive/cgroup.procs  ← cgroup 不存在
105.443   [PLUGIN][ERROR][selinux_adp.c:83] Service error 22 foundation,
          failed to set secon u:r:foundation:s0.                           ← ★ EINVAL
105.510   Child process foundation(pid 365) exit with code : 21            ← ★ 立刻退出
```

**`setcon` 返回 22（EINVAL）→ 子进程 `_exit(21)`。**
`ServiceExec` 是**在 `setcon` 之后**才打印的，所以它以前从来没出现过——`436` 观察到的正是这个。

---

## ② 为什么 setcon 会失败：内核没有 SELinux

`e1p` 内核原来的配置：

```
# CONFIG_AUDIT is not set
CONFIG_SECURITY=y
# CONFIG_SECURITYFS is not set
# CONFIG_SECURITY_NETWORK is not set
（没有 CONFIG_SECURITY_SELINUX）
```

没有 SELinux，`/sys/fs/selinux` 不存在，`setcon` 必然 EINVAL。

### 2.1 策略其实是齐的

OH 镜像里本来就有完整的策略：

| 文件 | 大小 |
|---|---:|
| `system/etc/selinux/targeted/policy/policy.31` | 515,997 B |
| `system/etc/selinux/config` | 625 B（`SELINUX=permissive`） |
| `system/etc/selinux/ignore_cfg` | **0 B**（所以"load ignore cfg"必然失败，但只是警告） |

### 2.2 版本兼容性（关键，先验证再动手）

`policy.31` 头 16 字节：

```
8c ff 7c f9   magic = 0xF97CFF8C     ✓
08 00 00 00   "SE Linux" 字符串长度 8  ✓
"SE Linux"
1f 00 00 00   policy version = 31     ✓
```

4.19 的 `security/selinux/include/security.h`：

```c
#define POLICYDB_VERSION_XPERMS_IOCTL  30
#define POLICYDB_VERSION_INFINIBAND    31
#define POLICYDB_VERSION_MAX   POLICYDB_VERSION_INFINIBAND   /* = 31 */
```

⇒ **31 ≤ 31，可以直接加载。** 这一条如果对不上，后面的工作全白费，所以先查。

---

## ③ 内核改动

```
scripts/config --enable AUDIT
scripts/config --enable SECURITYFS
scripts/config --enable SECURITY_NETWORK
scripts/config --enable SECURITY_SELINUX
scripts/config --enable SECURITY_SELINUX_BOOTPARAM
scripts/config --enable SECURITY_SELINUX_DISABLE
scripts/config --enable SECURITY_SELINUX_DEVELOP
scripts/config --enable SECURITY_SELINUX_AVC_STATS
scripts/config --set-val SECURITY_SELINUX_CHECKREQPROT_VALUE 0
scripts/config --enable DEFAULT_SECURITY_SELINUX
make ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- olddefconfig
```

最终：

```
CONFIG_AUDIT=y                    CONFIG_SECURITY_SELINUX=y
CONFIG_SECURITYFS=y               CONFIG_SECURITY_SELINUX_BOOTPARAM=y (value=1)
CONFIG_SECURITY_NETWORK=y         CONFIG_SECURITY_SELINUX_DEVELOP=y
CONFIG_DEFAULT_SECURITY_SELINUX=y
CONFIG_DEFAULT_SECURITY="selinux"
```

编译：`make -f Makefile ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- PVCPF_MTYPE=pvc04v -j20 Image`
产物：`~/e1p/src/arch/arm64/boot/Image`（14,475,272 B）

cmdline 追加 `selinux=1`。

---

## ④ 实测：策略被内核接受

```
[ 0.035239] SELinux:  Initializing.
[32.717717] [pid=1][SELINUX][WARNING] No cil file found, load .../policy.31
[33.160263] SELinux:  policy capability network_peer_controls=1
[33.161447] SELinux:  policy capability open_perms=1
[33.161872] SELinux:  policy capability extended_socket_class=1
[33.162356] SELinux:  policy capability always_check_network=0
[33.162969] SELinux:  policy capability cgroup_seclabel=0
[33.163554] SELinux:  policy capability nnp_nosuid_transition=1
```

**六条 policy capability 全部打印出来 = 策略真的加载进内核了**（`cond_read_list` 之后的标志位）。

`permissive=1` ⇒ 拒绝只记日志、不阻断，正合我们需要。

---

## ⑤ 打开之后，世界变了

### 5.1 服务真的被 exec 了

```
[64.192771] ServiceExec samgr
[81.037766] SAMGR: main called, enter System Ability Manager
[100.594322] SAMGR: InitProfile spend 19518ms
[100.632423] SAMGR: System Ability Manager enter init
[596.054469] SAMGR: CanRequest callingTkid:3020, tokenType:0
```

⇒ **samgr 不但起来了，而且已经在处理访问控制请求。**

### 5.2 SAFWK 在加载系统能力

```
SAFWK: operator() Set process name to audio_server
SAFWK: operator() Set process name to memmgrservice
SAFWK: operator() Set process name to netmanager
SAFWK: operator() Set process name to resource_schedule_service
...
```

⇒ 系统能力框架（safwk）真正跑起来了。

### 5.3 启动事件链开始推进

| 事件 | 时间 |
|---|---:|
| `bootevent.samgr.ready` | 176 s ✅ |
| `bootevent.renderservice.ready` | 494 s ✅ |
| `bootevent.appfwk.ready` | ❌ |
| `bootevent.lockscreen.ready` | ❌ |
| `bootevent.launcher.ready` | ❌ |

### 5.4 退出码分布彻底变了

| 退出码 | 次数 | 含义 |
|---:|---:|---|
| 0 | 298 | 正常退出 / 被 init 重启 |
| 255 | 85 | 服务自己报错退出（teecd、audio_host、各类 `*_host`） |
| 1 | 18 | hdf_devmgr、watchdog_service |
| **21** | **0** | ✅ 已消失 |
| 127 | 6 | 少量 |

---

## ⑥ 新暴露的四个问题（按优先级）

### 6.1 `foundation` 起来后 3 秒 exit 0（当前头号阻塞）

```
[380.608543] ServiceExec foundation
[393.770400] SAFWK: operator() Set process name to foundation
[396.915375] Child process foundation(pid 988) exit with code : 0
[396.924600] ServiceReap start failed! foundation will reStart 240 second later
```

**exit 0 不是崩溃，是它自己正常返回。** 但 `foundation` 是 AppFramework 的宿主，
它一退，`bootevent.appfwk.ready` 永远不置位，launcher 就永远起不来。

⇒ 这是现在唯一挡在 launcher 前面的东西。

### 6.2 `failed to set access token -1`（每个服务都有）

内核没有 OH 私有的 `access_token_id` 驱动，init 用 `c 1 3`（/dev/null）顶着，
ioctl 必然 ENOTTY。目前是**警告级**（服务照样 exec），
但 `accesstoken_service` 自己也 exit 0，说明 token 链是断的。

**注意**：samgr 已经在打印 `callingTkid:3020`，说明 token 至少有部分通路，
所以**不能简单断定它是 foundation 退出的原因**，需要实验区分。

### 6.3 audit 洪水

```
audit: audit_backlog=65 > audit_backlog_limit=64
audit: audit_lost=6258 audit_rate_limit=0 audit_backlog_limit=64
audit: backlog limit exceeded
```

permissive 下每条拒绝都进 audit，把日志刷爆、也拖慢启动。
可以在 cmdline 加 `audit=0` 或调大 `audit_backlog_limit`。

### 6.4 ext4 没有 security xattr handler

```
SELinux: (dev mmcblk0p1, type ext4) has no security xattr handler
```

⇒ 所有文件都是 `u:object_r:unlabeled:s0`，策略里针对具体类型的允许规则全部落空。
permissive 下不阻断，但**一旦改成 enforcing 就会全线拒绝**。
这是将来要做 enforcing 时必须先解决的前置问题（内核 xattr 支持或重新打标签）。

---

## ⑦ 复现配方

```sh
cd ~/s5m2-emulator
export S5M2_SDHCI_BASE=0x19830000 S5M2_SDHCI_SPI=186 S5M2_SDHCI_GLUE=1
export S5M2_TIMEOUT=600 S5M2_LOG=/tmp/oh-sel.log
ARGS='console=ttyUSI0,115200n8 mem=1561M loglevel=7 rdinit=/init.sh hardware=virt selinux=1'
ARGS="$ARGS ohos.required_mount.system=/dev/mmcblk0p1@/usr@ext4@ro,barrier=1@wait,required"
ARGS="$ARGS ohos.required_mount.vendor=/dev/mmcblk0p2@/vendor@ext4@ro,barrier=1@wait,required"
ARGS="$ARGS ohos.required_mount.data=/dev/mmcblk0p3@/data@ext4@nosuid,nodev,noatime,barrier=1,data=ordered,noauto_da_alloc@wait,required"
./emulator/run.sh --kernel ~/e1p/src/arch/arm64/boot/Image --dtb /tmp/factory_big.dtb \
  --args "$ARGS" --sd-image ~/oh-emu/sd/sd3.img --ram 4041M \
  --qemu-args -initrd /tmp/ohram13.cpio.gz --full
```

---

## ⑧ 结论表

| 结论 | 等级 |
|---|---|
| 服务 exit 21 的直接原因是 `setcon` EINVAL | ◆ 逐行日志 + 时序 |
| `ServiceExec` 在 `setcon` 之后，所以以前从没出现 | ◆ |
| 4.19 可加载 policy.31（版本 31 = MAX） | ◆ 头解析 + 内核枚举 |
| 打开 SELinux 后 setcon 失败归零、ServiceExec 出现 431 次 | ◆ |
| samgr 完整启动并处理访问控制 | ◆ `SAMGR: main called` / `CanRequest` |
| 启动链推进到 renderservice.ready | ◆ |
| `foundation` exit 0 是当前唯一挡 launcher 的问题 | ◇ 待实验证实 |
| access token 是否是 foundation 退出原因 | ○ **未定** |

---

*441 完。合规：无密钥、无序列号、无公网 IP、无口令、无 S9 内容。*
