# 419 · Linux 内存窗口扩容可行性

> 对象：DC-S5M2X（MC8223X，V2.7）｜SoC SC2006B / Milbeaut M20V｜只读分析 + 模拟器论证；未碰相机、未写 NAND、未上传｜◆直证 ◇高置信推断 ○未闭环｜不含密钥、机身标识、公网地址。

## 〇 结论（先看 6 条）

1. ◆ **160 MiB 有两处声明，不是一个 DTB 字段。** 内核 DTB（program #4）的 `memory@4,03700000` 声明 160 MiB；U-Boot 内嵌 FDT（program #2）也声明 160 MiB，运行期变成 `bi_dram[0]`，`booti` 再往内核 DTB 里**追加一个 `/memory` 节点**（也是 160 MiB）。◇ Linux 扫描所有 `device_type="memory"` 节点、memblock 取并集（4.19 标准路径；225 的 215 MiB 实验证明 U-Boot 追加的节点会被采纳，但“内核 DTB 节点 + U-Boot 节点”的双节点对照尚未在本机内核上单独做）。
2. ◆ **真机 bootargs 没有 `mem=160M`。** 真机内核命令行就是 DTB 的 `/chosen/bootargs`（下文原文），没有 `mem=`；`mem=160M` 是模拟器 `run.sh` 自己加的。⇒ 真机上 160 MiB 完全由 memory 节点决定。模拟器 `run.sh` 的当前副本把 DTB 设成 256 MiB、同时 append `mem=160M`，209 实测 MemTotal 131.5，说明 `mem=` 是有效封顶（◇：那次启动的 DTB 是否确为 256 MiB 未逐次核对）。
3. ◆ **NS 2 GiB 已分完，没有 1–2 GiB 空洞。** 低区 720.875 MiB（Linux 160 + loader1 55 + RTOS 约 110 + 洞约 395）+ SMU 池 114 笔 1274.61 MiB ≈ 2 GiB。低区唯一连续候选是 Linux 结束到 eep_fix 之间的洞 A，约 33.4 MiB。
4. ◇ **在现有证据下，1–2 GiB 只能来自 secure 2 GiB**（上层 `0x5_0–0x5_7` 是 0/F 假值、`0x5_8+` 无解码；除非重新训练/解码，那是另一个课题）。secure 2 GiB 里已知 video 180 + RAW_RCM 200 + IPC/audio 2.5 + 训练记录 0.4 ≈ 383 MiB，理论空闲约 1.6 GiB；但它在 `0x4_80000000` 的 NS 墙后面，TZASC/NoC 配置没找到。
5. ◆ **不写 flash 的真机验证做不到。** DTB 在 NAND 的 program #4（U-Boot 在 #2），`booti` 的 fdt 地址写死 `0x401290000`，`bootdelay=-2` 没有 U-Boot 窗口。模拟器可验证“内核 DTB + mem= 的尺寸/启动/RTOS 覆盖”，但它绕过 U-Boot、不建模 TZ 墙，也到不了 UI。
6. **推荐：** 不做 1–2 GiB；先做 **160→192 MiB（+32 MiB）** 的模拟器验证；H1 的“1–2 GiB 或替代”走替代（OH 小型化 / 160 MiB）。1–2 GiB 若必须，只有“重排 RTOS/SMU + 改 EL3/TZASC”一条路，属不可恢复的 NAND 写，不建议。

## ① 窗口在哪里定义

### 1.1 内核 DTB（program #4）

来源：`program` 子镜像 #4，文件偏移 **0x74EC00**，26,624 B，load **0x4_01290000**（128 §2.2；FDT `totalsize=0x6718=26,392`）。在 `devicetree.dtb` 内：

- `/memory@4,03700000` 节点：结构块偏移 **0x5F3C**；`reg` 值在 **0x5F60**，16 B：`00 00 00 04 03 70 00 00 00 00 00 00 0A 00 00 00`。
- `/chosen/bootargs`：值在 **0x5CC0**，157 B（156 字符 + NUL）。
- FDT memreserve map 在 0x28，只有 `(0,0)`：**没有 memreserve 保留区**；DTS 里也没有 `reserved-memory`/CMA 节点。

原文（DTS 行 1017–1051，节选；两个属性原文，中间节点省略）：

```dts
	chosen {
		bootargs = "rdinit=/sbin/finit root=/dev/mtdblock0 slram=slram0,0x4012A0000,+0x00400000,slram1,0x4016A0000,+0x02060000 rootwait nr_cpu=1 nokaslr loglevel=0 console=null";
	};

	memory@4,03700000 {
		device_type = "memory";
		reg = <0x4 0x3700000 0x0 0xa000000>;
	};
```

⇒ `0x4_03700000 + 0xA000000 = 0x4_0D700000`，**160.000 MiB**；DTB 里没有 `mem=`，也没有第二个 memory 节点。◆

### 1.2 U-Boot 内嵌 FDT（program #2）

来源：program #2，偏移 **0x1A5C00**，309,248 B，load **0x4_00180000**；内嵌 FDT 在 uboot.bin **0x4AC00**（totalsize 0xA97）。`/memory@4,03700000` 节点在 **0x4B584**，`reg` 值在 **0x4B5A8**，同样 16 B：

```
00000004 03700000 00000000 0a000000
```

原文（`uboot_fdt.dts` 行 148–151）：

```dts
	memory@4,03700000 {
		device_type = "memory";
		reg = <0x04 0x3700000 0x00 0xa000000>;
	};
```

U-Boot 的 `/chosen` 只有 `stdout-path`，**没有 bootargs**；32 条 env 里也没有 `bootargs`。`bootcmd`：

```
bootcmd=unzip 0x400200000 0x403700000; booti 0x403700000 - 0x401290000
bootdelay=-2
```

`bdinfo` 实测（225 §2.3）：`DRAM bank start=0x4_03700000 size=0xA000000 (160 MiB)`，`fdt_blob=0x4_0D29A338`，`relocaddr=0x4_0D69E000`。◆

### 1.3 运行期：booti 不是“覆盖”，是“追加一个 /memory”

U-Boot 2019.07 源码（`work\ub_src`）：

- `arch/arm/lib/bootm-fdt.c:34-54`：`arch_fixup_fdt()` 把 `bd->bi_dram[]` 交给 `fdt_fixup_memory_banks()`。
- `common/fdt_support.c:417-467`：该函数调 `fdt_find_or_add_subnode(blob, 0, "memory")`，再写 `device_type="memory"` 和 `reg`。
- 内核 DTB 节点名是 **`memory@4,03700000`**，不是 `memory`；按名字精确匹配 ⇒ 它**新加一个 `/memory`**，不改/不删原来的 `memory@...`。
- `common/image-fdt.c:519-543`：`image_setup_libfdt()` 在 `booti` 路径调 `arch_fixup_fdt()`。
- `common/fdt_support.c:274-303`：`fdt_chosen()` 只在 env **有** `bootargs` 时才覆盖 `/chosen/bootargs`；本机 env 没有 ⇒ **DTB 的 bootargs 原样进内核**。

⇒ 今天 Linux 看到两个 memory 节点：内核 DTB 的 160 MiB + U-Boot 追加的 160 MiB，完全重叠，并集 = 160 MiB。◆（U-Boot 行为）／◇（Linux 扫描所有 `device_type="memory"` 节点、memblock 取并集；4.19 标准路径，225 的 215 MiB 实验也证明 U-Boot 追加的节点会被采纳）。

**三个推论：**

- **只改 U-Boot 内嵌 FDT 是已证的路径**：225 把 U-Boot 的 `/memory` 改成 215 MiB，`booti` 后 Linux 拿到 215 MiB（`DRAM: 215 MiB`，完整到 `Starting kernel ...`）。◆
- **只改内核 DTB 大概率也够（◇）**：Linux 4.19 的 `early_init_dt_scan_memory` 按 `of_scan_flat_dt` 扫描所有 `device_type="memory"` 节点；U-Boot 追加的 160 MiB 与它重叠，memblock 取并集。但这台内核没单独做过“双节点”实验，Step 3 要验证；若不成立，就以 U-Boot FDT 为准。
- **两处都改最稳**：内核 DTB 和 U-Boot FDT 都写 192 MiB，U-Boot 的 `bi_dram`/LMB 与内核 memblock 一致。◆（U-Boot 侧）/◇（内核并集）

### 1.4 为什么真机没有 mem=160M、模拟器有

- 真机：`fdt_chosen()` 只在 env 有 `bootargs` 时覆盖；env 没有 ⇒ 用 DTB 字符串（上文），**没有 mem=**。◆
- 模拟器：`run.sh --full` 默认 APPEND 是 `... console=ttyUSI0,115200n8 mem=160M`（`repo_run.sh:233-237`），QEMU `-append` 会把它写进 `/chosen/bootargs`。◆
- 更关键：模拟器 `run.sh` 的当前副本把生成 DTB 的 memory 节点设为 **256 MiB**（`repo_run.sh:220`：`fdtput ... /memory@4,03700000 reg 4 3700000 0 10000000`），同时默认 append 写 `mem=160M`（`:237`）；这两个值不一致，正是“`mem=` 会封顶”的现成例子。209 实测 MemTotal 131.5，说明 160 那一档生效。◆（脚本行）/◇（那次启动的 DTB 确实是 256 MiB 未逐次核对）
- ⇒ 模拟器上做扩容，**必须同时改 DTB 和 `mem=`（或直接删掉 `mem=`）**；只改 DTB 会被 `mem=160M` 封回 160。真机没有 `mem=`，只改 DTB 就生效（但 DTB 在 NAND 上，见 §⑤）。

### 1.5 EL3 / bootmon 有没有对 DRAM 做区间保留

**负结果（不猜）：**

- loader1（`01_loader1.bin`，131,072 B）与 bootmon（`bootmon_27_full.bin`，129,024 B）里搜 `TZASC`/`TZC`/`TrustZone`/`TZPC`/`protect`：**0 命中**。◆（本轮扫描）
- 254 已扫过 loader1 的 352 个 MMIO 地址：没有 TZASC/TZC；`0x1BA00000` 是 reset 控制器，不是 TZASC。◆
- bootmon 在 `0x4_80000000` 写 `MILBEAUT` 三份（各 `0x65F8` B）+ `0x60000` 的 0xFF（251/260）⇒ **EL3 能写 secure 半区**，但这不是“配置 NS 墙”的寄存器证据。◆
- 新发现（○，语义未解）：loader1 文件 **0x13AE0–0x13DDF** 有 **24 条** 0x20 B 记录，写 `0x14088000 + 0x20n`（n=0..23），值覆盖 `0x4_00000000–0x7_80000010`（2 GiB 步进，直到 7.5 GiB）。这更像 DRAM 控制器地址/容量配置（覆盖 8 GiB 地址空间），**没有 NS/S region 描述符的形态**；消费代码未定位。不能拿它当 TZ 分区证据（但它与“物理 8 GiB、解码 6 GiB”的后续口径一致）。

⇒ **没有找到 EL3/bootmon 里可命名的 DRAM 区间保留配置**；`0x4_80000000` 的 NS 墙更像 Boot ROM / NoC / DRAM controller 的硬件分区（◇），不是 DTB 或 U-Boot 能改的。要改只能动 loader1/bootmon（不可恢复，见 §⑤）。

## ② DRAM 物理地图

### 2.1 口径说明（重要）

209 的“整机 4 GiB、静态占用约 450 MiB”是**低 4 GiB 块的静态可确认对象**，不是物理颗粒总量，也不是全部运行时占用。243/251/254 的后续结论：

- 物理颗粒 **8 GiB（2×4 GB LPDDR4X-4266，拆机）**；地址解码上限 **6 GiB**（`0x4_0–0x5_7`）；**NS 可读只有 2 GiB**（`0x4_0–0x4_7`）；`0x4_8–0x4_F` 是 2 GiB secure；`0x5_0–0x5_7` 是 0/F 假值；`0x5_8+` 无解码。◆/◇（251 勘误口径）
- 本报告以“低 4 GiB 块 = NS 2 GiB + S 2 GiB”为主表；8 GiB 物理只影响“上层 4 GiB 能不能用”，不影响“NS 2 GiB 已分完”。

### 2.2 低 4 GiB 块总表（核心产出）

| # | 区间 | 大小 | 归属 | 证据 | 可否给 Linux |
|---:|---|---:|---|---|---|
| 1 | `0x4_00000000–0x4_03700000` | 55.0 MiB | loader1 carveout：program 表 1.5 + U-Boot 0.295 + gzip kernel 5.365 + DTB 0.025 + rootfs0/1 窗 36.375 | ◆128/265 | ❌ |
| 2 | `0x4_03700000–0x4_0D700000` | 160.0 MiB | Linux RAM（现状） | ◆DTB | ✅ 现状 |
| 3 | `0x4_0D700000–0x4_0F870000` | 33.4 MiB | 洞 A：0 真实数据（9/10 点 `FFFFFFBF/BB` 伪值）；末端 eep_fix | ◆265 | ⚠️ +32 MiB 候选 |
| 4 | `0x4_0F870000–0x4_0F926000` | 0.71 MiB | eep_fix RAM 副本 128 KiB + 到 RTOS 镜像的 gap | ◆265 | ❌ |
| 5 | `0x4_0F926000–0x4_0FACBA00` | 1.65 MiB | RTOS T-Kernel 镜像 | ◆128 | ❌ |
| 6 | `0x4_0FACBA00–0x4_1464EE20` | 75.5 MiB | 洞 B：RTOS 页表 0.093 + `SMU_USED[1000]` 0.618 + 其余 18/20 点全零 | ◆265 | ❌ |
| 7 | `0x4_1464EE20–0x4_17D3A5F0` | 54.92 MiB | RTOS BSS | ◆260/265 | ❌ |
| 8 | `0x4_17D3A5F0–0x4_17E64810` | 1.16 MiB | 对齐洞 C 0.260 + TCB 池 510×0x150（0.163）+ 对齐洞 D 0.741 | ◆265 | ❌ |
| 9 | `0x4_17E64810–0x4_19133810` | 18.81 MiB | 508 个任务栈 | ◆265 | ❌ |
| 10 | `0x4_19133810–0x4_1CA36000` | 57.01 MiB | 洞 E：15/16 点全零，清零保留/未用堆 | ◆265 | ❌/⚠️ |
| 11 | `0x4_1CA36000–0x4_1ECB2200` | 34.48 MiB | `compress_pr` 应用镜像 | ◆128 | ❌ |
| 12 | `0x4_1ECB2200–0x4_2D0E0000` | 228.18 MiB | 洞 F：postboot 14.7 + 浮点表 13 + 0xFA 填充 9 + 16-bit 样本 8 + 其余零/F | ◆265 | ⚠️ 碎片 |
| 13 | `0x4_2D0E0000–0x4_7E31E580` | **1299.8 MiB**（已分配 1274.61） | SMU 池 114 笔 NS 分配（RESERVE_REC/PLAY/APL/MONW、YC、IMGMAIN 等） | ◆`smu_slots.csv` | ❌ |
| 14 | `0x4_7E31E580–0x4_80000000` | 28.9 MiB | SMU 池尾未分配 | ◇ 算术 | ⚠️ 小 |
| 15 | `0x4_80000000–0x4_FFFFFFFF` | **2 GiB** | secure：训练记录 0.375 @`0x480000000`、RAW_RCM 2×100（`0x480000000`/`0x486400000`）、video 180 @`0x4C27E0000`、IPC 0x48+768 KiB+96 B @`0x4AC00000`、audio 1.5 @`0x4ACF08000`；其余未命名 | ◆254/209，◇子表 | ❌ NS 墙 |
| 16 | `0x5_00000000–0x5_7FFFFFFF` | 2 GiB | 读回 0/F 假值（无真实 DRAM 应答） | ◆251/254 | ❌ |
| 17 | `0x5_80000000–0x5_FFFFFFFF` | 2 GiB | 无解码，首读即总线异常 | ◆254 | ❌ |
| 18 | `0x9xxxxxxx` | ? | DISP 扫描 Y/C 缓冲（`0x9F2F6D00`/`0xA7636E00`，每次启动变） | ◆416 | ❌ 非本地址空间 |

> 表 15 子对象有重叠：`0x480000000` 既是 EL3 训练记录，又是 SMU 的 RAW_RCM 记录；secure 子表边界是 ◇，不要按行精确引用。
> 表 13 的 114 笔合计 1274.61 MiB，最低 `0x4_2D0E0000`，最高 `0x4_7E31E580`；池跨度约 1299.8 MiB，已用 98%，只剩约 25 MiB 碎片 + 28.9 MiB 池尾。◆

### 2.3 NS 2 GiB 的账（为什么没有 1–2 GiB）

```
低区 0x4_00000000–0x4_2D0E0000        720.875 MiB
  ├ Linux 160.000
  ├ loader1 carveout 55.000
  ├ RTOS 镜像/BSS/TCB/栈/app        110.0  （1.647+54.920+0.163+18.809+34.485）
  └ 6 个洞（A–F）                    395.85
SMU 池 0x4_2D0E0000–0x4_7E31E580     1299.8 MiB（已分配 1274.61）
池尾 0x4_7E31E580–0x4_80000000        28.9 MiB
────────────────────────────────────────────
NS 2 GiB 合计                         ≈ 2049.6 MiB  ✅
```

- **没有 1 GiB 连续空洞**：最大的洞 F 是 228 MiB，但底部 88 MiB 是数据富集带（postboot/浮点/`0xFA`/16-bit），不是空的；洞 E 57 MiB、洞 B 75.5 MiB、洞 A 34 MiB，全部是“按现有布局保留/清零”的地址，不是“空闲可用”。265 的原话：**“洞 ≠ 空闲可用”**。◆
- **SMU 池不是空的**：114 笔 NS 分配 1274.61 MiB，覆盖连拍/RAW/YC/IMGMAIN/PLAY 等；池尾只剩 28.9 MiB。◆
- **唯一低风险连续候选**：洞 A 的 `0x4_0D700000–0x4_0F870000`，33.4 MiB；按 32 MiB 对齐给 Linux，止于 `0x4_0F700000`，距 eep_fix 还有 1.44 MiB，距 RTOS 镜像 2.2 MiB。◆（地址算术）/○（真机是否 backed，见 §④）。

### 2.4 “4 GiB 里有多少真正没被任何人碰？”

- **NS 2 GiB**：没有 1–2 GiB；**最多 +32 MiB 连续**（洞 A），另有 28.9 MiB 池尾、约 350 MiB 碎片洞（B/E/F），但都不是“可安全分配”，需逐段证明“没人用 + backed”。◆/◇
- **secure 2 GiB**：已知约 383 MiB（video 180 + RAW_RCM 200 + IPC/audio 2.5 + 训练 0.4），理论空闲约 **1.6 GiB**；但在 NS 墙后，Linux 直接访问会总线异常。◇
- **上层 2 GiB（`0x5_0–0x5_7`）**：0/F 假值，不是真 DRAM；`0x5_8+` 无解码。◆
- **DISP `0x9xxxxxxx`**：不在低 4 GiB 块，也不在 6 GiB 解码范围；是 DISP 侧地址（32 位局部地址/带基址 aperture，416 的 H-b 更可能），**不能加进 `/memory`**。◆（不在）／◇（成因）

⇒ 在现有证据下，**1–2 GiB 不在 NS 世界里**；要么打开 secure 半区（EL3/TZASC/重排），要么承认拿不到。160 MiB 不是“DTB 写小了”，而是“NS 2 GiB 里只给 Linux 留了 160 MiB”。

## ③ 三套方案

| | ① 只改 DTB（最小） | ② DTB + bootargs | ③ 再改 EL3/TZASC（最大） |
|---|---|---|---|
| **改动点** | 内核 DTB `memory@.../reg`（program #4，文件 0x754B60）改 0x0A000000→0x0C000000；或 U-Boot FDT `/memory@.../reg`（program #2，0x1F11A8）；模拟器再加 `--ram` | ① + `/chosen/bootargs` 加 `mem=192M`（program #4 0x7548C0），或 U-Boot env `bootargs`（program #2）；模拟器改 `--args` | ② + 重配 NS/S 防火墙，把 secure 半区空闲 ~1.6 GiB 划给 NS；同时保护/搬走 video 180、RAW_RCM 200、IPC/audio 2.5、训练 0.4 |
| **风险** | 192 MiB 只碰洞 A（○ backed 未证）；>194.1 MiB 覆盖 RTOS 镜像 `0x4_0F926000`；1 GiB 覆盖 RTOS BSS/TCB/栈/app/SMU 池；1–2 GiB 必然“静默踩内存” | 同①；`mem=` 只能**封顶**，不能超过 DTB；两边不一致时小的赢，容易“改了没效果” | 最高：TZASC 未找到；2 GiB 粒度可能无法“只开空闲、保住 383 MiB 媒体缓冲”；loader1/bootmon 写坏 = 不可恢复；video/IPC 暴露 = 花屏/断流/录像坏 |
| **可验证性** | 模拟器：可验 MemTotal/启动/RTOS 覆盖；U-Boot 链用 225 模型；真机：只能写 NAND 后验 | 同①；模拟器必须先去掉 `mem=160M`，否则假阴性 | 模拟器不建模 TZ；真机只能写 loader1/bootmon 后验；**无 no-flash 路径** |
| **碰 NAND?** | 真机：是（program #4 或 #2；335 说 #2–#7 可盲刷救）；模拟器：否 | 真机：是（bootargs 在 DTB #4 或 env #2）；模拟器：否 | 真机：是（loader1/bootmon，**不可救**）；模拟器：否 |

**①的细节**：**改 U-Boot FDT 是已证路径（◆，225 的 215 MiB）；改内核 DTB 是 ◇（标准行为，需 Step 3 的双节点对照）**。两处都改最稳。**但 1 GiB 不是“扩窗口”，是“把 RTOS 划进 Linux”**：`0x4_03700000 + 0x40000000 = 0x4_43700000`，覆盖 RTOS 镜像（+194.1 MiB）、BSS（+271 MiB）、TCB/栈（+326 MiB）、app（+403 MiB）、SMU 池（+666 MiB）。

**②的细节**：真机 bootargs 本来没有 `mem=`，所以“DTB + bootargs”在真机上不是必须；`mem=` 的唯一作用是**封顶**（例如你只想给 192 MiB，不想让内核拿到 256 MiB）。模拟器上则必须改 `mem=`，因为 `run.sh` 默认写死 `mem=160M`，它会盖过更大的 DTB（run.sh 当前副本的 DTB 是 256 MiB；209 实测 131.5 说明 160 档生效）。

**③的细节**：secure 半区 2 GiB 里已知对象约 383 MiB，理论空闲约 1.6 GiB。但 `0x4_80000000` 是 2 GiB 对齐的墙（◇），若硬件按 2 GiB 粒度分区，就不能“只开 1.6 GiB、保住 383 MiB”；要么整体开（video/IPC 暴露给 Linux），要么整体关。TZASC/TZC 在 loader1/bootmon 里 0 命中，安全侧也没有可命名的 region 寄存器；要改只能动 loader1/bootmon，而这两级写坏 = 无恢复通道（335）。⇒ **不建议**。

## ④ 推荐方案与首次验证

### 4.1 推荐

**不做 1–2 GiB；先做 160→192 MiB（+32 MiB）的受控实验。** 理由：这是 NS 2 GiB 里唯一连续的候选，风险 bounded（只碰洞 A），且能用一个 DTB 字段 + `mem=` 验证；1–2 GiB 必须动 RTOS/SMU 或 EL3，收益/风险不成比例。H1 的“1–2 GiB 或替代”应走替代（OH 小型化、160 MiB + zram/裁剪），不要把 1–2 GiB 当硬前提。

### 4.2 模拟器首次验证（服务器 `~/s5m2-emulator`，不碰相机）

**Step 0 基线**：
```bash
cd ~/s5m2-emulator
./emulator/run.sh --full            # 默认 mem=160M，DTB 256 MiB
```
判据：UART `Memory limited to 160MB`；guest `MemTotal 131.5 MiB`；`INIT: Entering runlevel: 5`；RTOS 启动、无 assert。◆（209 已实测）

**Step 1 +32 MiB（推荐先做）**：
```bash
cp work/dtb/s5m2-1cpu.dtb /tmp/dtb192.dtb
fdtput -t x /tmp/dtb192.dtb /memory@4,03700000 reg 4 3700000 0 C000000   # 192 MiB
./emulator/run.sh --full --dtb /tmp/dtb192.dtb --ram 256M \
  --args "root=/dev/mtdblock0 slram=slram0,0x4012A0000,+0x00400000,slram1,0x4016A0000,+0x02060000 rootwait nr_cpu=1 nokaslr loglevel=7 console=ttyUSI0,115200n8"
```
**注意**：`--args` 里**不要**写 `mem=160M`（否则封回 160）；`--dtb` 覆盖 run.sh 生成的 256 MiB DTB；`--ram 256M` 保证 page table/RTOS 有 backing。
判据：内核 `Memory: ... available` 的 total 从 160→192 MiB；`MemTotal` 从 131.5→约 163.5 MiB；`/proc/iomem` 的 System RAM 到 `0x4_0F700000`；RTOS 仍启动、无 assert；`--full` 仍到 runlevel 5（不是 UI，见 4.3）。

**Step 2 负对照（1 GiB，证明“扩进去 = 踩 RTOS”）**：
```bash
cp work/dtb/s5m2-1cpu.dtb /tmp/dtb1g.dtb
fdtput -t x /tmp/dtb1g.dtb /memory@4,03700000 reg 4 3700000 0 40000000   # 1 GiB
./emulator/run.sh --full --dtb /tmp/dtb1g.dtb --ram 1280M \
  --args "root=/dev/mtdblock0 slram=slram0,0x4012A0000,+0x00400000,slram1,0x4016A0000,+0x02060000 rootwait nr_cpu=1 nokaslr loglevel=7 console=ttyUSI0,115200n8 mem=1G"
```
判据：`MemTotal` 约 1 GiB；`/proc/iomem` 的 System RAM 覆盖 `0x4_0F926000`（第一步）；再用 `init=/bin/sh` + 触内存程序（或 `dd` 写 tmpfs 直到 MemFree 明显下降）逼内核分配这段（第二步）；RTOS 随后崩/assert 才是“踩到”的证据。内核不一定会立刻触碰 RTOS 镜像，**不能只看开机是否崩**。

**Step 3 U-Boot 链验证（真机启动链的代理）**：
`--full` 是 QEMU `-kernel`/`-dtb` 直启，**绕过 U-Boot**，只验证“内核 DTB + mem=”。要验证真机链，用 225 的 U-Boot 模型（`ubverify`/`qemuflash`）：把 U-Boot 内嵌 FDT 的 `/memory` 改成 192 MiB，`bdinfo` 应显示 `DRAM: 192 MiB`，`booti` 后 Linux `MemTotal` 约 163.5 MiB，并检查内核 DTB 的 `memory@...` + U-Boot 追加 `/memory` 并集。◆/◇（225 已证 215 MiB 的同类路径）

**Step 4 真机**：**不要现在做**。真机没有“只读改 DTB”的路径（DTB 在 NAND program #4；U-Boot `bootcmd` 写死，`bootdelay=-2` 无窗口）。要上真机，必须先写 program #4（或 #2），并准备原文件 + SD 盲刷回滚（335）。写之前，至少要在模拟器完成 Step 1/2/3。

### 4.3 模拟器能证明什么、不能证明什么

- **能**：内核 DTB 的 `/memory` 大小是否生效；`mem=` 与 DTB 的优先级；`MemTotal`/`/proc/iomem` 变化；Linux 覆盖 RTOS 地址后 RTOS 是否 assert；U-Boot 链的 `bdinfo`/`booti`（用 225 模型）。
- **不能**：真实 U-Boot fixup（`--full` 绕过）；TZ 墙/secure 半区（模型不建模）；洞 A 在真机上是否 backed；相机 UI（`--full` 只到 runlevel 5 + nwa assert，没有 psm/lvdp）。
- **所以**：“全机是否仍能启动到 UI”在模拟器里**做不到**；能做到的是“内核 + RTOS + init 不崩”。UI 必须真机，而真机必须写 NAND。

## ⑤ 风险与回滚

### 5.1 若把 RTOS 正在用的 DRAM 划给 Linux

| 被划走的区域 | 现象 |
|---|---|
| RTOS 镜像 `0x4_0F926000` | 取景/对焦/存储/传感器时序全停；UART 可能 T-Kernel panic/assert；Linux 可能还活着，但相机“死” |
| RTOS BSS/TCB/栈 `0x4_1464EE20+` | RTOS 任务调度崩、随机挂死；Linux 写 RTOS 代码/数据在 NS 半区是**允许**的（TZ 只保护 `0x4_8+`），写入时不报错，等 RTOS 执行到才崩 ⇒ **静默踩内存** |
| `compress_pr`/SMU 池 `0x4_1CA36000+` | 录像/回放/YC/RAW 缓冲被覆盖；花屏、绿屏、录像损坏、USB/PTP 掉线；SMU 记账与实际不符，后续分配踩到 Linux |
| secure 半区（若 TZ 被错误打开） | Linux 访问本应 fault 的地址：SIGBUS/panic；若真打开，video/IPC/audio 被踩 ⇒ 取景花屏/断流、录像坏、音频爆音 |

### 5.2 回滚

- **只动 DTB/U-Boot（方案①②）**：把 program #4（DTB）或 #2（U-Boot）换回原文件即可；335 的可恢复边界是 **program #2–#7 都能被 SD 盲刷救**（通道在 UPD 的 `compress_pr` 组件 + program #0 的 rtos 完好即可）。不需要动 loader1/program #0。
- **动了 loader1/bootmon（方案③）**：loader1 → program#0 → compress_pr 这三级任何一级坏 = **无通道**；编程器整片回写/第二台机身是唯一兜底。**不要做**。
- **模拟器**：换回原 DTB、`--ram`/`--args` 即可；不涉及 NAND。

### 5.3 明确回答：不写 flash 能不能验证？

- **模拟器：能**（验证内核侧尺寸/启动/RTOS 覆盖；U-Boot 链用 225 模型）。这是“不碰相机、不写 NAND”的唯一路径。
- **真机：不能**。DTB 在 NAND 的 program #4，U-Boot 的 `booti` fdt 地址写死 `0x401290000`，`bootdelay=-2` 没有 U-Boot 窗口，也没有 SD 启动覆盖（`bootcmd` 写死）。任何真机 DTB 改变都必须写 program #4（或 #2）——这是 NAND 写，不是 DRAM 替换。
- **⇒** “Linux 从 160 MiB 扩到 1–2 GiB”在**不写 flash** 的前提下，**只能在模拟器验证“机制”，不能验证“真机安全”**；而机制验证会直接暴露“1 GiB 覆盖 RTOS”的事实。所以“不写 flash 就能安全扩到 1–2 GiB”这个命题**不成立**。

## ⑥ 未找到 / 未验证（诚实清单）

| 项 | 状态 | 搜了什么 |
|---|---|---|
| TZASC/TZC/TrustZone 寄存器 | **未找到** | loader1/bootmon 字符串 0 命中；254 的 352 MMIO 地址；RTOS/compress_pr 的 ADRP |
| EL3 的 NS/S 区间配置表 | **未找到**；只有 0x14088 候选（○） | loader1 0x13AE0 表、0x14088xxx 写；消费代码未定位 |
| secure 半区精确地图 | ◇/○ | SMU 5 笔 secure（RAW_RCM 2×100、YC 3×99，但 3 笔在 `0x5E...`，超出 4 GiB 块，疑未 backing）；训练记录/RAW_RCM 重叠 |
| 洞 A 在真机是否 backed | ○ | 265 的 9/10 `FFFFFFBF/BB` 只是读采样；没有写-读-校验（只读约束） |
| 内核是否扫描多个 memory 节点 | ◇ | U-Boot 源码 `fdt_fixup_memory_banks` + 225 的 215 MiB 实验；本机内核未单独做“双节点”实验 |
| 1–2 GiB 的真机行为 | ○ | 没有真机实验（约束禁止） |

## 附录：关键文件

- DTB：`work\unpacked\dtb\devicetree.dtb`（26,624 B，SHA-256 `d7d5db72…`）；`devicetree.dts`。
- U-Boot：`work\unpacked\uboot\uboot.bin`（309,248 B）；`uboot_env.txt`；`uboot_fdt.dts`。
- U-Boot 源码：`work\ub_src\u-boot\arch\arm\lib\bootm-fdt.c`、`common\fdt_support.c`、`common\image-fdt.c`。
- 低区账本：`work\lowmem\ledger.md`、`smu_pa_report.md`、`work\smuparse\smu_slots.csv`。
- 模拟器：`work\emus5m2x\repo_run.sh`（本地副本）、`s5m2.c`；服务器 `~/s5m2-emulator`。
- 历史报告：209（4 GiB 静态图）、225（U-Boot 215 MiB）、243/251（8 GiB/6 GiB）、254（2 GiB 墙）、255/260/265（SMU/低区）、394（RTOS 对象）、408（模拟器）、416（DISP）。

*419 完。*
