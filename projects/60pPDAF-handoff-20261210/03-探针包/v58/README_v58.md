# v5.8 · fill 函数前段门探针（P1 entry / P2 msg+4 / P3 类型分派前 / P4 早退 A / P5 早退 B）

> 子代理 `build-v58-gates`，2026-12-10 16:34–17:0x（时间盒 45 min），**纯离线**：
> 只读 `work/compress_pr_app.bin`（S5M2X V2.7 / MC8223X，36,160,000B，sha256 `75a4946f…`，
> VA 基址 `0x1_1CA36000` / PA 基址 `0x4_1CA36000`）与既有报告；**未连相机、未碰 USB、未跑 gate**。
> 换算：**file = VA − `0x1_1CA36000`**；PA = VA + `0x3_00000000`。
> 等级：**◆ 指令/字节直读可复核｜◇ 多源自洽推断｜○ 未闭环**。

## 〇、目标（0xD4BB90 在到达类型分派/描述符 memcpy 前从哪道门提前返回）

v5.6 实测（◆）：fill thunk 入口命中 **21 次/30s**（LR=`0x89E930` 视频路径），`msg+4=0x204502… ≠ 0`。
v5.7 实测（◆）：在描述符 memcpy 之后 `file 0xD4BCD0` 的 D hook **count=0**。
⇒ 写者函数 `file 0xD4BB90` 在到 memcpy 之前就提前返回。本包在 **5 个前段站点**只读采样判据：

```
file 0xD4BB90 fill 函数前段（◆ 镜像逐字断言）：
  ... 0xD4BBA8 bl 0x11D829A40; tst w0,#0xff; b.eq 0xD4BD6C(→ret 1)   ← 未埋点前置门
  0xD4BBC0 cmp x21,#0; ccmp x20,#0; ccmp x19,#0      ← P1（入口三参存活）
  0xD4BBCC ldr x0,[x23]; ldrh w0,[x0]; and w0,w0,#0x1000
  0xD4BBD8 b.eq 0xD4BD00                            → P4 路径（w0=0 : bit12 清）
  0xD4BBDC ldr x1,[x20,#8]; cbz x1,0xD4BD00         → P4 路径（w0=0x1000 : x1==0）
  0xD4BBE4 ldr w5,[x19,#4]                          ← P2（msg+4）
  0xD4BBE8 cbz w5,0xD4BD80                          → P5 路径（msg+4==0）
  0xD4BBEC ldr w1,[x19,#0xc]; cbnz w1,0xD4BC04
  0xD4BBF4 ldr x2,[x19,#0x28]; ldr x1,[x19,#0x40]; cmp; b.ne 0xD4BE10
  0xD4BC70 mov w1,#0; mov x0,x19; bl 0x11D761E50
  0xD4BC7C ldr w0,[x19,#4]                          ← P3（类型分派前）
  0xD4BC80 ubfx x1,w0,#0x10,#4; ubfx x0,w0,#0x14,#8; cmp w0,#4 ...
  0xD4BCBC..0xD4BCCC 描述符 memcpy 块                   （v5.7 D hook 0xD4BCD0 count=0）
早退路径 A：0xD4BD00 adrp x19,#0x11D782000 → ... 0xD4BD54 mov w0,#4 / 0xD4BD68 ret
早退路径 B：0xD4BD80 adrp x20,#0x11D782000 → ... 0xD4BDD8 mov w0,#2 / ret
```

**判据**：`P1>0 且 P3=0` ⇒ 在 `0xD4BBC0..0xD4BC7C` 之间早退；再看 `P2/P4/P5` 次数定位
（P2=已过 msg+4 读取；P4=经 0xD4BD00 返回 4；P5=经 0xD4BD80 返回 2）。

## 一、站点确认结果（◆ 原字节从镜像断言）

| hook | file | VA / PA | 原字（LE） | 原指令 | 处理 |
|---|---|---|---|---|---|
| P1 | `0xD4BBC0` | `0x1_1D781BC0` / `0x4_1D781BC0` | `bf0200f1` | **`cmp x21, #0`** | 4B 替换 `b cave_p1`；cave 内**逐字重放原字** + `b 0xD4BBC4`（NZCV 保留） |
| P2 | `0xD4BBE4` | `0x1_1D781BE4` / `0x4_1D781BE4` | `650640b9` | **`ldr w5, [x19, #4]`** | 4B 替换 `b cave_p2`；采 `u32[msg+4]` 后**逐字重放** + `b 0xD4BBE8` |
| P3 | `0xD4BC7C` | `0x1_1D781C7C` / `0x4_1D781C7C` | `600640b9` | **`ldr w0, [x19, #4]`** | 4B 替换 `b cave_p3`；采 4 字段后**逐字重放** + `b 0xD4BC80` |
| P4 | `0xD4BD00` | `0x1_1D781D00` / `0x4_1D781D00` | `130000b0` | **`adrp x19, #0x11d782000`** | 4B 替换 `b cave_p4`；cave 内**语义重编码 adrp**（目标页不变）+ `b 0xD4BD04` |
| P5 | `0xD4BD80` | `0x1_1D781D80` / `0x4_1D781D80` | `140000b0` | **`adrp x20, #0x11d782000`** | 4B 替换 `b cave_p5`；cave 内**语义重编码 adrp** + `b 0xD4BD84` |

站点上下文逐字断言见 `build_v58.py` 的 `HOOK_CTX`（build 时逐条比对，防镜像漂移）。
**P4/P5 原指令是 PC 相对 adrp**：搬进 cave 后必须按 cave VA 重新编码而不是逐字搬原字；
build 内已断言重编码后目标页 == `0x1_1D782000`（Semantic replay）。

## 二、cave 合并设计（◆ 5 cave 连续、stock 零区、capstone 审计）

5 hook 若各配 cave = 10 desc **超过引擎 NDESC 上限 8**。本包把 5 个 cave **连续合并进同一个
cave 区**并用 **1 个 desc 覆盖整段**（64B 对齐，空洞全零），hook 描述符仍分开 ⇒ **6 desc**。

选址（◆ 镜像断言）：任务指定 stock 零区 `file 0x2000..0x2F00`；
历史 cave：v5.4 `0x1DC0`、v5.5 `0x1E90`、v5.6 `0x1B80/0x1C40/0x1CE0`、v5.7 `0x1F80/0x2040`（到 `0x20B8`）。
⇒ 本包**从 `0x2100` 起**连续放置（避开 v5.7 尾），整段 stock 全零逐字节断言。

| cave | file 区间 | VA | 长度/指令 | 洞区 | 内容 |
|---|---|---|---|---|---|
| `cave_p1` | `0x2100..0x2158` | `0x1_1CA38100` | **88B / 22 insn** | 0xA00 | x19/x20/x21 |
| `cave_p2` | `0x2180..0x21E4` | `0x1_1CA38180` | **100B / 25 insn** | 0xB00 | u32[msg+4]（守卫 x19） |
| `cave_p3` | `0x2200..0x227C` | `0x1_1CA38200` | **124B / 31 insn** | 0xC00 | msg+4/+0xC/+0x28/+0x40（守卫 x19） |
| `cave_p4` | `0x2280..0x22F0` | `0x1_1CA38280` | **112B / 28 insn** | 0xD00 | x30 / x0(范围) / w0（守卫 x0） |
| `cave_p5` | `0x2300..0x2350` | `0x1_1CA38300` | **80B / 20 insn** | 0xE00 | x30(LR) |
| **合并** | **`0x2100..0x2350`** | `0x1_1CA38100` | **592B（含 88B 全零对齐空洞）** | — | 一个 desc 覆盖整段 |

约束（build + Unicorn 双验）：
- 只用 **x10-x17 scratch**，**无栈帧**（不动 SP），不写 x0-x9/x18-x29/x30（重放语义例外）；
- `magic/count` 用**一条 `stp w13,w12,[x14]`** 最先落盘，立刻 `dc civac` + `dsb ish`；
- 范围守卫 `[0x1_0F000000,0x1_40000000)`（2^24 对齐 ⇒ `lsr #24; sub #0x10F; cmp #0x31; b.hs` 精确）；
  P2/P3 守卫 `x19`（msg）后 deref；P4 守卫 `x0` 后落 x0 槽；一切 deref 都在守卫之后；
- 每个 cave 尾部 `dc civac` 循环覆盖自己写入的 cache line + `dsb ish`；
- 尾两条 = 原指令（语义）重放 + `b 原 next`（b 不改 NZCV）。

**合并 desc 的含义**：一个 592B 的 desc 把 5 个 cave 与 64B 对齐空洞一并写入（空洞写 0 到 stock 零，
语义无变化）；staging 门禁对整段做 `live ∈ {stock 全零, cave_merged.bin}` 判定后 EXP=live。

## 三、洞字段布局（PA `0x4_1A000000` = VA `0x1_1A000000`；只写 `0xA00..0xE7F`）

```
P1 前段入口（file 0xD4BBC0）              P4 早退路径 A（file 0xD4BD00）
  0xA00 magic=0xC1C1  0xA04 count           0xD00 magic=0xC4C4  0xD04 count
  0xA40+idx*8 x19(msg)                      0xD40+idx*8 x30（LR，本函数内恒 0xD4BBAC）
  0xA80+idx*8 x20                           0xD80+idx*8 x0（仅当在范围才写，否则保持 0）
  0xAC0+idx*8 x21                           0xDC0+idx*4 w0（0=bit12 清来路；0x1000=x1==0 来路）
P2 msg+4 现场（file 0xD4BBE4）             P5 早退路径 B（file 0xD4BD80）
  0xB00 magic=0xC2C2  0xB04 count           0xE00 magic=0xC5C5  0xE04 count
  0xB40+idx*4 u32[msg+4]                    0xE40+idx*8 x30（LR）
P3 类型分派前（file 0xD4BC7C）
  0xC00 magic=0xC3C3  0xC04 count
  0xC40+idx*4 u32[msg+4]   0xC60+idx*4 u32[msg+0xC]
  0xC80+idx*4 u32[msg+0x28] 0xCA0+idx*4 u32[msg+0x40]
idx = count&7（count 先 ++ 再取 idx ⇒ 首次写组 1）；每站点 8 组样本，read 全部打印。
```

## 四、Unicorn 离线验证（**PASS 71 / FAIL 0**）

`.venv-mac/bin/python work/s9port/probe/v58/unicorn_test.py` → **PASS 71 / FAIL 0**
（包级 20 + 5 cave 有效现场 32 + 守卫 10 + 轮转/隔离 9）：
- 包级：6 desc ≤8 / NEW=612B ≤0x400 / FLAGS=1 / 两窗口 / desc 顺序与 src_off / 合并区组成 /
  stock 零区与避开历史 cave / 原字镜像断言 / b 目标 = cave / PA=VA+0x3_00000000 /
  尾部重放语义 + 尾 b / 洞写范围 / guard 表 / dc×2+dsb×2；
- 每个 cave：PC→原 next、magic/count、规定采样字段值、重放语义（P1 NZCV 两种 x21；
  P2 x5；P3 x0；P4 x19=页基；P5 x20=页基）、非 scratch 寄存器保持、只写自己的洞区；
- 守卫：P2/P3 msg=0xDEADBEEF 越界 ⇒ 不 deref、fault 在重放指令、magic/count 已先落盘；
  窗口下界 0x1_0F000000 放行；P4 x0 上界开区间判定 + 在范围落槽；
- 轮转/隔离：P1 连跑 9 次槽轮转、5 cave 同内存各跑 3 次互不污染、洞 0x000..0xA00 全程不写。

## 五、staging 包（6 desc / NEW=612B / MB_FLAGS=1；`stage_v58.py`）

| desc | 目标 PA | 长度 | src_off | EXP 门禁 |
|---|---|---|---|---|
| 0 cave_merged | `0x4_1CA38100` | 592 | 0 | live ∈ {stock 全零, 本包 cave_merged.bin} |
| 1 hook_p1 | `0x4_1D781BC0` | 4 | 592 | live ∈ {`bf0200f1`, `50d9ca17`} |
| 2 hook_p2 | `0x4_1D781BE4` | 4 | 596 | live ∈ {`650640b9`, `67d9ca17`} |
| 3 hook_p3 | `0x4_1D781C7C` | 4 | 600 | live ∈ {`600640b9`, `61d9ca17`} |
| 4 hook_p4 | `0x4_1D781D00` | 4 | 604 | live ∈ {`130000b0`, `60d9ca17`} |
| 5 hook_p5 | `0x4_1D781D80` | 4 | 608 | live ∈ {`140000b0`, `60d9ca17`} |

窗0 `0x4_10000000..0x4_30000000`、窗1 洞 `0x4_1A000000..+0x1000`；NEW=612B ≤ 0x400；
回读 NEW/EXP/DESC 一致后才 ARM。staging 读：合并 cave 148 帧 + 5 hook = 153 帧 @0x48。
上机：装桩 PASS → `stage_v58.py`（+ARM）→ 同 boot 拍照/录 10s 触发 → 读 DONE=`0x5A5AA5A5`/STATUS=0
→ 电源周期 → 正常模式 **录 60p ≥30s**（fill 链跑）→ 电源周期 → 服务模式 `read_v58.py` 判读。
回滚：电源周期/拔电池（DRAM 补丁与洞全部失效）。

## 六、read 判读逻辑（`read_v58.py`）

- live 门禁：合并 cave 区 592B == `cave_merged.bin`；5 hook ∈ {stock, 本包 b}（==本包才算装）。
- 洞解码：分段读（`0xA00..0xB00` / `0xB00..0xB60` / `0xC00..0xCC0` / `0xD00..0xDE0` /
  `0xE00..0xE60`，共 ~216 帧）→ P1..P5 各样本打印。
- **帧预算拆分**：门禁 153 帧（本进程）+ 洞 216 帧（自动拆独立子进程，帧预算按新会话重新计数）；
  `--inline` 可单进程读（~369 帧，可能触 0x48 会话预算，不推荐）。
- 自动判读：
  - `P1>0 且 P3=0` ⇒ **EARLY_RETURN_BEFORE_DISPATCH**：在 `0xD4BBC0..0xD4BC7C` 之间早退；
    再看 P2/P4/P5 次数定位；P4 的 w0 分布区分 `0xD4BBD8`（w0=0，bit12 清）与
    `0xD4BBE0`（w0=0x1000，x1=[x20+8]==0）两条来路；P5 有命中 ⇒ msg+4==0 门返回 2；
  - `P1>0 且 P3>0` ⇒ **REACHED_TYPE_DISPATCH**（前段门全过；若 D hook 仍 0，看 P3 之后分支）；
  - `P1=0 且其余全 0` ⇒ **P1_NOT_RUN**（thunk 未执行/未录制/未装，或早退在 0xD4BBB0 前置门）；
  - P2..P5 有命中但 P1=0 ⇒ INCONSISTENT_COUNTERS（旧残留/采样缺失，按各站点 magic 判读）。
- `--self-test` 离线自测 **8/8 PASS**（空 / P1 only / P1+P2+P4 / P1+P2+P5 / P1+P3 /
  count 轮转 / 计数不一致 / 分段读覆盖）。

## 七、自测命令

```
.venv-mac/bin/python work/s9port/probe/v58/build_v58.py             # 构建 + 镜像断言 + capstone 审计
.venv-mac/bin/python work/s9port/probe/v58/unicorn_test.py          # PASS 71 / FAIL 0
.venv-mac/bin/python work/s9port/probe/v58/read_v58.py --self-test  # 判读自测 8/8
.venv-mac/bin/python work/s9port/probe/v58/stage_v58.py --plan-only # 6 desc 计划（零写入）
```

## 八、边界与注意（○）

- 洞是 DRAM（VA `0x1_1A000000`），掉电即失效；本包不写 NAND/启动区，也不写游戏数据。
- **P1=0 的歧义**：P1 站点在 `0xD4BBAC/0xD4BBB0`（`tst w0,#0xff` → `b.eq 0xD4BD6C` 返回 1）
  之门**之后**；若 thunk 有命中但 P1=0，说明早退在前置门（本包未埋点）⇒ 下一包补 P0。
- **P4 的 x0 槽**：`x0` 在该现场不是 msg（已在 `0xD4BBD0 ldrh w0,[x0]` 被覆盖，值为 0 或 0x1000），
  故范围守卫下该槽通常保持 0；P4 的 `w0` 槽才是来路判据。若将来现场变化（x0 落在
  `[0x1_0F000000,0x1_40000000)`）该槽会自动落值（Unicorn 已覆盖正/负例）。
- **P4/P5 的 x30** 在本函数内被 `0xD4BBA8 bl` 覆盖为 `0xD4BBAC`，只作现场自洽校验，不区分调用者。
- **与任务行文的偏差（如实）**：
  ① 任务写 cave 区 `file 0x2000..0x2F00`，但 v5.7 占用到 `0x20B8` ⇒ 本包实际从 **`0x2100`** 起
  （仍在该零区内；历史 cave 全部避开，已逐字节断言 stock 零）；
  ② P5 规格只写 “LR” 未给洞偏移 ⇒ 取 `0xE40+idx*8`（与 P4 一致）；
  ③ P4/P5 的 adrp 原指令 PC 相对 ⇒ cave 内**语义重编码**（非逐字搬原字），已在 build/Unicorn 断言；
  ④ P2/P3 的 msg deref 加了范围守卫（任务未要求，与 v5.5–v5.7 一致；不改变原指令语义）。
- 合并 desc 的 EXP=live：若洞里已有旧残留/部分旧 cave（非全零且非本包）⇒ staging 门禁 abort，
  **不会**静默跳过；重新电源周期后 DRAM 清空即可重跑。
- read 门禁若出现 `!! 非本包/未知值`，先查是否装桩/是否电源周期后重进服务模式；读失败 ≠ 内容不一致。
