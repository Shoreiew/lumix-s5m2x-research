# v5.7 · 填充目标/时序探针（memcpy 后目标池归属 + Begin memset 前门值）

> 子代理 `build-v57-pool`，2026-12-10 16:1x–17:0x（时间盒 45 min），**纯离线**：
> 只读 `work/compress_pr_app.bin`（S5M2X V2.7 / MC8223X，36,160,000B，sha256 `75a4946f…`，
> VA 基址 `0x1_1CA36000` / PA 基址 `0x4_1CA36000`）与既有报告；**未连相机、未碰 USB、未跑 gate**。
> 换算：**file = VA − `0x1_1CA36000`**；PA = VA + `0x3_00000000`。
> 等级：**◆ 指令/字节直读可复核｜◇ 多源自洽推断｜○ 未闭环**。

## 〇、目标（为什么填了 End 还是 0）

v5.6 实测（◆ 已确认）：填充 thunk 命中 **21 次/30s**（LR=`0x89E930` 视频路径），
`msg+4=0x204502… ≠ 0` ⇒ 写者 `0xD4BB90` 的 `cbz w5` 门通过、`memcpy` 应已执行；
但 v5.5 采样 End 消费的记录池（`0x1_17B74398+n*0x22B8`，5 槽 cmd2）`record+0x1C6C=0`。
本包用 4 desc 只读采样判定两个可证伪假设：

1. **①目标池归属**：填充 memcpy 之后 `x22` 落在哪个池？是否就是 End 消费的 cmd2 池？
2. **②时序（被 memset 清掉）**：Begin `0xD3B080` 的 `memset(record,0,0x22B8)` **之前**，
   `record+0x1C6C` 是否已经非 0（=填充早写过、随后被 memset 清掉）？

## 一、站点确认结果（◆ 原字节从镜像断言）

| hook | file | VA / PA | 原字（LE） | 原指令 | 处理 |
|---|---|---|---|---|---|
| D 填充后 | `0xD4BCD0` | `0x1_1D782CD0` / `0x4_1D782CD0` | `014084d2` | **`mov x1,#0x2200`** | 4B 替换 `b cave_d`；cave 内重放原指令后 `b 0xD4BCD4` |
| E Begin 前 | `0xD3B514` | `0x1_1D771514` / `0x4_1D771514` | `e00317aa` | **`mov x0,x23`** | 4B 替换 `b cave_e`；cave 内重放原指令后 `b 0xD3B518` |

上下文逐字断言（`HOOK_CTX`，build 时逐条比对防镜像漂移）：

```
写者 fill 块（◆）：
  0xD4BCAC mov w0,#0x22B8            ; 记录大小
  0xD4BCB0 adrp x2, #0x1_1D782000
  0xD4BCB4 ldr x22,[x2,#0xF8]        ; x22 = u64[VA 0x1_1D7820F8] 池全局指针
  0xD4BCB8 umaddl x22,w1,w0,x22      ; x22 = 池基 + w1*0x22B8
  0xD4BCBC mov x2,#0x120
  0xD4BCC0 mov x1,x19                ; msg
  0xD4BCC4 mov x0,#0x1C68
  0xD4BCC8 add x0,x22,x0
  0xD4BCCC bl memcpy(veneer 0x1_1CA370A4)   ; memcpy(x22+0x1C68,msg,0x120)
  0xD4BCD0 mov x1,#0x2200            ; ★hook D（memcpy 已完成）
  0xD4BCD4 add x1,x22,x1
Begin 块（◆）：
  0xD3B514 mov x0,x23                ; ★hook E（x23=record，memset 之前）
  0xD3B518 bl memset(veneer 0x1_1CA3625C)   ; memset(record,0,0x22B8)
  0xD3B51C..0xD3B528 mov x2,#0xD20; mov x1,x20; mov x0,x23; bl memcpy  ; 只覆盖 plan 0xD20B
```

⇒ `record+0x1C68/+0x1C6C` 在 Begin 的 `0xD20` 拷贝范围之外，**唯一写者就是填充写者**；
若 Begin memset 前门值非 0，则「填充先写、Begin 后清」时序假设成立。

## 二、cave 设计（◆ capstone 审计；含对任务选址的如实偏差）

### 选址

stock 零区 `file 0x1B78..0x3000` 全零（build 断言；`0x19BC..0x1B78` 是 veneer 表，非零，禁止覆盖）。
历史 cave：v5.4 `0x1DC0..0x1E84`、v5.5 `0x1E90..0x1F6C`、v5.6 `0x1B80/0x1C40/0x1CE0`。
本包：

| cave | file 区间 | VA | 长度/指令 | 内容 |
|---|---|---|---|---|
| `cave_d.bin` | `0x1F80..0x2014` | `0x1_1CA37F80` | **148B / 37 insn** | 洞 0x800 区采样（跨 0x2000 页界） |
| `cave_e.bin` | `0x2040..0x20B8` | `0x1_1CA38040` | **120B / 30 insn** | 洞 0x940 区采样（64B 对齐） |

> ⚠ **与任务行文的偏差（如实说明）**：任务给「file `0x1F80`（≤0x80B）与 `0x2000`（≤0x80B）」。
> 实测 cave_d 在**保留全部规定采样字段（x22/全局指针/4 个 u32）+ 范围守卫 + 重放/尾 b + 双 flush**
> 下最短 **37 条 = 148B**，**放不进 0x1F80..0x2000（128B）**；
> 故 cave_d 仍起始 **0x1F80**（跨 0x2000 到 0x2014），cave_e 顺延到 **0x2040**（独立 cache line）。
> 两段 stock 全零均已在 build 内逐字节断言；若后续要求严格 0x2000 起点，可把两 cave 顺序对调
> （cave_e 128B 内含守卫；cave_d 放 0x2080）——本包按「D 起点 0x1F80」优先。

### 约束（build/Unicorn 双验）

- 只用 **x10-x17 scratch**，**无栈帧**（不动 SP）；不写 x0-x9/x18-x30（重放语义例外：D 写 x1、E 写 x0）。
- `magic/count` 用 **一条 `stp w13,w12,[x14]`** 最先落盘，立刻 `dc civac` + `dsb ish`。
- 范围守卫 `x22/x23 ∈ [0x1_0F000000, 0x1_40000000)`：边界对 2^24 精确对齐，
  故 `lsr #24; sub #0x10F; cmp #0x31; b.hs` 四条即**精确**判定（下界含/上界开，与 v5.5 同语义）。
- 一切 deref 在守卫之后；每个 cave 尾部 `dc civac` 循环覆盖自己的写入行 + `dsb ish`；
- 尾两条 = 原指令重放（字面 `0xD2844001` / `0xAA1703E0`，与镜像逐字节一致）+ `b 原 next`。

## 三、洞字段布局（PA `0x4_1A000000` = VA `0x1_1A000000`；本包只写/只读 `0x800..0xA00`）

```
D) 填充写者 memcpy 之后（file 0xD4BCD0）           E) Begin memset 之前（file 0xD3B514）
  0x800 magic=0xBDBD   0x804 count                  0x940 magic=0xBEBE   0x944 count
  0x840+idx*8  x22（本次 memcpy 的目标记录）         0x980+idx*8  x23（Begin 的 record）
  0x880+idx*8  u64[VA 0x1_1D7820F8]（池全局指针）    0x9C0+idx*4  u32[x23+0x1C6C]（★memset 前门值）
  0x8C0+idx*4  u32[x22]                             0x9E0+idx*4  u32[x23+0xC98]（pas[0] 交叉）
  0x8E0+idx*4  u32[x22+4]
  0x900+idx*4  u32[x22+0x1C68]（memcpy 目标首字）
  0x920+idx*4  u32[x22+0x1C6C]（★填充门，=u32[msg+4]）
```

idx = count&7（首次写组 1）；每 cave 8 组样本，read 脚本全部打印。

## 四、Unicorn 离线验证（115 断言全 PASS）

`.venv-mac/bin/python work/s9port/probe/v57/unicorn_test.py` → **PASS 115 / FAIL 0**
（包级 4 desc/NEW/窗口/stock 零区/原字节/重放/尾 b + capstone 审计；cave_d 有效现场
`PC→0x1_1D781CD4`、x22/全局指针/u32 四字段、x1=0x2200、寄存器保持、仅写 0x800..0x9FF、8 组轮转；
cave_d 守卫：0/0xDEADBEEF/低于下界/命中上界不 fault、窗口边界 0x1_0F000000 放行、
未映射页 fault 且 magic/count/x22/全局在 fault 前落盘；cave_e 有效现场 `PC→0x1_1D771518`、
x23/门值/C98、x0=x23、寄存器保持、不碰 D 区；cave_e 守卫同上；两洞同内存连跑互不污染）。

## 五、staging 包（4 desc / NEW=276B / MB_FLAGS=1）

| desc | 目标 PA | 长度 | src_off | EXP 门禁 |
|---|---|---|---|---|
| 0 cave_d | `0x4_1CA37F80` | 148 | 0 | live ∈ {stock 全零, 本包} |
| 1 hook_d | `0x4_1D781CD0` | 4 | 148 | live ∈ {`014084d2`, `acd8ca17`} |
| 2 cave_e | `0x4_1CA38040` | 120 | 152 | live ∈ {stock 全零, 本包} |
| 3 hook_e | `0x4_1D771514` | 4 | 272 | live ∈ {`e00317aa`, `cb1acb17`} |

窗0 `0x4_10000000..0x4_30000000`、窗1 洞 `0x4_1A000000..+0x1000`；NEW=276B ≤ 0x400；
回读 NEW/EXP/DESC 一致后才 ARM。上机：装桩 PASS → `stage_v57.py`（+ARM）→ 同 boot 拍照/录 10s
触发 → 读 DONE=`0x5A5AA5A5`/STATUS=0 → 电源周期 → 正常模式 **录 60p ≥30s**（填充+Begin 都跑）
→ 电源周期 → 服务模式 `read_v57.py` 判读。回滚：电源周期/拔电池（DRAM 补丁与洞全部失效）。

## 六、read 判读逻辑（`read_v57.py`）

- live 门禁：cave_d/cave_e == `cave_*.bin`；hook_d/hook_e ∈ {stock, 本包 b}（==本包才算装）；
  h1v3（SDM10 + 四段）/ E1 / E2 只读核对（与 v5.6 相同）。
- 洞解码 `0x800..0xA00`：D 8 组 {x22、池全局指针、u32[x22]、u32[x22+4]、u32[+0x1C68]、u32[+0x1C6C]}；
  E 8 组 {x23、u32[+0x1C6C]（★memset 前）、u32[+0xC98]}；全部打印 + 统计。
- 自动判读：
  - `FILL_NOT_RUN`：D magic/count 无效；
  - `FILL_DEST_POOL`：逐样本 x22 池归属（cmd2 池窗口 `0x1_17B74000..0x1_17B80000`、槽号 n）；
    写者语义反推 `w1=(x22−global)/0x22B8`（不整除记 None）用于对账；
  - `POOL_MATCH` / `POOL_DIFFER`：x22 是否落在 End 消费的 cmd2 池
    （`0x1_17B74398+n*0x22B8`；窗口内非槽基址记 `cmd2_window`）；
  - `WIPE_BY_MEMSET` / `NOT_WIPE`：E 有样本 `u32[x23+0x1C6C]≠0` ⇒ 填充先写过、Begin memset 后清；
  - 组合：`FILL_WRITTEN_THEN_WIPED`（POOL_MATCH+WIPE，★时序解释）/
    `FILL_WRITTEN_NOT_WIPED`（POOL_MATCH+NOT_WIPE）/
    `FILL_DEST_DIFFER_POOL`（POOL_DIFFER，填充写别的池 ⇒ End 永远 0）；
  - 交叉：E 的 record 与 D 的 x22 重叠时打印同一批记录。
- `--self-test` 离线自测 **9/9 PASS**（空洞 / 四判读码 / pool_class / implied_idx / 槽轮转）。

## 七、自测命令

```
.venv-mac/bin/python work/s9port/probe/v57/build_v57.py            # 构建 + 镜像断言 + capstone 审计
.venv-mac/bin/python work/s9port/probe/v57/unicorn_test.py         # 115 断言
.venv-mac/bin/python work/s9port/probe/v57/read_v57.py --self-test # 判读自测（9/9）
.venv-mac/bin/python work/s9port/probe/v57/stage_v57.py --plan-only # 4 desc 计划（零写入）
```

## 八、边界（○）

- 洞是 DRAM（VA `0x1_1A000000`），掉电即失效；本包不写 NAND/启动区，也不写游戏数据（记录只读）。
- 固定数据地址 `u64[0x1_1D7820F8]` 在 app 数据段（file 0xD4C0F8 内），设计上始终映射；
  该读没有范围守卫（守卫只针对 record 指针 x22/x23 的 deref）。
- 若 x22 在窗口内但页未映射，cave 会 fault：magic/count/x22/全局指针在 fault 前已落盘
  （Unicorn 已覆盖 fault-location），只丢该次样本，不影响其它 hook。
- 守卫用于防野指针：真机若出现 fault 只会让该 hook 少一次样本；`read` 先看 magic/count 再判读。
- cave_d 跨 file 0x2000 页界：两页都在 stock 零区、由同一 desc 连续写入；v3.14 曾有 cave 跨同界
  （历史真机已执行），但仍属需留意的点位，若上机异常优先回退到「cave_e 0x2000 / cave_d 0x2080」顺序。
- 判读语义只覆盖「池归属 + 时序」两假设；若两者都不成立（POOL_DIFFER 且 NOT_WIPE），
  说明还有第三条路径（如 End record 身份不同/池被复用），需下一包。
