# 440 — L2 突破：Linux 从 160 MiB 拿到 1561 MiB（9.8×）

> 对象：DC-S5M2X V2.7（SC2006B / Milbeaut M20V，8 GiB LPDDR4X）
> 日期：2026-12-07
> 方向：用户选定「一台跑 OH 的设备，相机功能以后再重建」⇒ L2（OH 为主，app 退化为薄启动器）
> 口径：◆ = 模拟器实测；◇ = 高置信推断；○ = 未闭环
> 合规：无密钥、无序列号、无公网 IP、无口令、无 S9 内容。

---

## ⓪ 一句话结论

**那 1274.61 MiB 的 SMU 池不是 RTOS 内核要的，是 compress_pr（应用）要的。**
把应用的分配器打成"永远失败"之后，它**照样通过 PSCI `CPU_ON(3)` 把 U-Boot/Linux 拉起来**，
而 Linux 在 1561 MiB 上**连续跑 5 分钟、0 次 panic、0 次 Bad page map**。

| 配置 | Linux 可用 | 稳定性 |
|---|---:|---|
| 原厂（160 MiB DTB） | 116,200 KiB | ✅ |
| 大 DTB 1575 MiB，**不打补丁** | 1,546,084 KiB | ❌ `Bad page map` + `Oops`（app 与 Linux 抢池区） |
| 大 DTB 1575 MiB，**打补丁** | 1,546,084 KiB | ✅ 0 panic |
| **1561 MiB（跳过池头 15 MiB），打补丁** | **1,531,748 KiB** | ✅ **5 分钟浸泡 0 异常** |

**⇒ 提升 9.8 倍。这是 H1 线上第一次真正突破 248 MiB 的天花板。**

---

## ① 为什么以前只有 160 MiB

`437`/`439` 的结论是"NS 2 GiB 已排满 1995.49 MiB，只剩 52.51 MiB"。
但那份账里最大的一项是 **SMU 池 1274.61 MiB**，而它的归属一直被写成"RTOS 占用"。

**这一步搞错了。** `260` §3 已经写明：SMU 分配器（`smuc.c` / `sfw_memory_smu_impl.c` /
`smu_handler.c`）**在 compress_pr 里**，7471 MB 的池容量常量在 `compress_pr` 的
`0x11D34BF6C`（`movz x1, #0x1D2F`）。`rtos.bin` 里没有这套东西。

⇒ **应用不分配，池就是空的。**

---

## ② 补丁怎么做

### 2.1 目标函数

`255` 记录的 `SMU_AllocMemory` 在 VA `0x11D345340`。反汇编确认是标准函数序言：

```
0x11d345340: stp  x19, x20, [sp, #-0x80]!
0x11d345344: and  w3, w2, #0xffff
...
```

### 2.2 错误返回约定（◆ 反汇编）

函数自己有两条错误出口：

| 出口 | 返回值 |
|---|---|
| `0x11d34542c`（常规失败） | `x19` = `0xFFFFFFFFFFFFFF01`（-255） |
| `0x11d34543c`（未初始化） | `0xFFFF0000000000FE` |

⇒ 用**它自己的错误码**做 fail-fast，调用方的错误处理路径就是原厂路径。

### 2.3 补丁字节

```
VA 0x11D345340  →  file offset 0x90F340
原: f3 53 b8 a9 43 3c 00 12
新: c0 1f 80 92 c0 03 5f d6     ; mov x0, #-255 ; ret
```

### 2.4 重新打包（关键工具链）

`compress_pr` 的容器格式（`work\upd_tools\lz4_pr.py` 已解开）：

```
0x000  u32  uncompressed_size = 36,160,000
0x004  u32  compressed_size
0x008  ..0x7FF  全零
0x800  ..       单个裸 LZ4 块（无 frame 头）
rest            0xFF 填充到 16 MiB
```

**用 LZ4HC level 12 重压可与原厂逐字节相同**，所以改完内容可以无损重打包：

| 项 | 原厂 | 补丁后 |
|---|---:|---:|
| 解压后 | 36,160,000 | 36,160,000 |
| 压缩块 | 14,783,531 | 14,783,530 |
| 容器 | 16,777,216 | 16,777,216 |

产物：`work\patch\06_compress_pr_noalloc.bin`
（sha256 `32049b4b21338bcbc92630fa0f88cfda9af941610143a1af7dd41ffa0c02b2ff`）

### 2.5 模拟器怎么喂

```sh
./emulator/run.sh --camera-ui --ram 4041M \
    --rtos-payload /tmp/noalloc.bin \
    --dtb /tmp/big1561.dtb \
    --args "root=/dev/mtdblock0 slram=... mem=1561M rootdelay=30 ..."
```

模型的非 raw 路径会读 8 字节头 `{unpacked, packed}`，落在"外来容器"区间就信任它，
不再比对 V3.7 的 stock hash ⇒ 我们的重打包可以直接用。

---

## ③ 内存布局（1561 MiB 版）

| 节点 | 起始 | 大小 | 说明 |
|---|---|---:|---|
| `memory@4,03700000` | `0x4_03700000` | 160 MiB | 原厂窗口 |
| `memory@4,0d700000` | `0x4_0D700000` | 32 MiB | 洞 A（`437`） |
| `memory@4,19134000` | `0x4_19134000` | 56 MiB | 洞 E（`437`，轻/重载均 0 页） |
| `memory@4,2df00000` | `0x4_2DF00000` | 1313 MiB | SMU 池主体（**跳过头部 15 MiB**） |
| **合计** | | **1561 MiB** | `Memory: 1531748K/1598464K available` |

### 为什么要跳过池头 15 MiB

即使分配全部失败，应用**仍然会往池头写 13 MB**（实测 3610 页，`0x4_2D0E0000–0x4_2DEF8000`）——
那是它自己的 bank 描述符/空闲链，与分配成败无关。
⇒ 池节点从 `0x4_2DF00000` 起步，避开这 15 MiB。

---

## ④ 稳定性证据

```
t=60s   ALIVE  bad=0
t=120s  ALIVE  bad=0
t=180s  ALIVE  bad=0
t=240s  ALIVE  bad=0
t=300s  ALIVE  bad=0
```

`bad` = `panic|Oops|Unable to handle|Internal error|Bad page map|Bad rss` 的累计命中数。

**对照组**（同样 1575 MiB 大 DTB，但不打补丁）在同一时段内出现：

```
BUG: Bad page map in process netstart  pte:20000404711234 pmd:46173d003
Unable to handle kernel paging request at virtual address ffffffbef0000008
Internal error: Oops: 96000006 [#1] SMP
```

⇒ **补丁是稳定性的分水岭**，不是巧合。

---

## ⑤ 副作用（必须记住）

| 现象 | 说明 | 影响 |
|---|---|---|
| `sdd attach` 不再出现 | 应用后半段初始化没完成 | Linux 侧拿不到 ICC 服务；显示/传感器链路断 |
| `INIT: no more processes left in this runlevel` | 相机 init 提前收工 | 对 OH 无影响（我们会换 rootfs） |
| 应用仍在池头写 13 MB | 分配器结构初始化 | 已用 DTB 跳过 15 MiB 规避 |
| 成像完全不可用 | 缓冲一块都没分配 | **符合 L2 的方向选择** |

---

## ⑥ 还没做的

1. ~~**OH 在这个配置上跑到 launcher**~~ —— **已做，见 ⑥.1**
2. **真实启动链整合**：现在是 `--camera-ui`（RTOS+app+U-Boot+Linux）和 `--full`（模型直载）
   两条路分别验证的；要合成一条：noalloc app → U-Boot → Linux(1561 MiB) → OH rootfs
3. **生产化的"瘦身"**：fail-all-allocations 是实验室手段；正式版应当只砍大块分配、
   保留必要的小分配，或者干脆换成自写的最小启动器
4. **真机落地**：program #6（compress_pr）可恢复，但**必须保留 SD 救砖引擎**
   （`0x988710` 查找 / `0x7D12C0` 更新引擎 / `0x73F0AC` 调用点），否则失去唯一恢复通道

### 6.1 OH 在 1561 MiB 上的实测（2026-12-07）

用 `436` 的 OH 配方（`~/e1p/src/arch/arm64/boot/Image` + `sd3.img` + `ohram13.cpio.gz`），
只把 DTB 换成 1561 MiB 版、`mem=1561M`、`--ram 4041M`：

| 指标 | 结果 |
|---|---|
| 内核内存 | **1,526,960 KiB / 1,598,464 KiB available** |
| 存活时长 | **450 s+ 持续 ALIVE**（`S5M2_TIMEOUT=600`） |
| init | 正常进入，服务陆续启动 |
| 到达的服务 | `foundation`、`render_service`、`appspawn`、`composer_host`、`allocator_host`、`netmanager`… |
| launcher | ❌ 未到达 |

**但所有服务仍然 exit 21 / 127**，与 `436` 在 160 MiB 下的现象**一模一样**：

```
foundation(pid 1042 uid 5523)  exit with code : 21
render_service(pid 1044 uid 1003) exit with code : 21
netmanager × 207 (21)   netsysnative × 179 (127)   hdcd × 23 (127)
```

伴随的错误也与 `436` 一致：

```
failed to set access token                      (-1)
failed to set secon u:r:render_service:s0       (err 22 = EINVAL)
```

### 6.2 这个负面结果的结论

**内存不是 OH 起不来的原因。** 把 Linux 从 160 MiB 抬到 1561 MiB（9.8×）之后，
服务的退出码、退出时机、伴随错误**一个字都没变**。

⇒ `436` 的判断被独立复现：**共同失败点在 init 派生子进程的那条路径上**
（access token + SELinux 适配），不在服务本体，也不在内存。

⇒ **内存这条线到此可以收口**；H1 的下一个瓶颈是 init 子进程启动路径。

---

## ⑦ 结论表

| 结论 | 等级 |
|---|---|
| SMU 池 1274.61 MiB 由 compress_pr 分配，不是 rtos.bin | ◆ `260` + 常量定位 |
| 应用能容忍分配全部失败，仍会 `CPU_ON(3)` 拉起 Linux | ◆ 本轮实测 |
| Linux 可在 1561 MiB 上稳定运行 ≥5 分钟 | ◆ 本轮浸泡 |
| 不打补丁直接用大 DTB 会内存冲突（Bad page map/Oops） | ◆ 对照组 |
| 应用在池头固定写 13 MB，与分配成败无关 | ◆ 本轮实测 |
| 提升幅度 | **160 → 1561 MiB（9.8×）** |

---

*440 完。合规：无密钥、无序列号、无公网 IP、无口令、无 S9 内容。*
