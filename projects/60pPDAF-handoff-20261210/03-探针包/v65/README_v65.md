# v6.5 · G2 调用点现场采样只读探针（desc[0..3]/数值门/ctx pas 标志）

> 子代理 `build-v65-g2probe`，2026-12-10（**纯离线**：只读 `work/compress_pr_app.bin`
> （S5M2X V2.7 / MC8223X，36,160,000 B，sha256 `75a4946f…`）；**未连相机、未碰 USB/写桩、
> 未写任何固件/NAND/DRAM**）。换算：**file = VA − `0x1_1CA36000`；PA = VA + `0x3_00000000`**。
> 等级：**◆ 指令/字节直读可复核｜◇ 强推断｜○ 未闭环**。

---

## 〇、本包回答什么

`capture_seq_monitor 0x89C0E0` 在直线路径 **`0x89C438 bl 0x89B050`（G2 sanitize，x0=desc=sp+0x358，
x1=ctx=x19）** 调 G2；G2 逐位：`ctx+0x3C+i≠0 && desc[i]==0 ⇒ ctx+0x3C+i=0`（`0x89B050–0x89B0C0`）。
本包在 **G2 调用点之前** 现场采样，判 **G2 为何清掉 ctx 的 pas 标志**：

- `desc[0..3]`（8 组 ring，逐次调用）；
- 数值门 `desc[8]/desc[0x10]/desc[0x18]/desc[0x20]`（最新一组；构建者 0x7F26F0 的几何门阈值 ≤0x3F）；
- `ctx+0x3C`（8 组 ring，= G2 前的 pas 标志）。

判读码（互斥主判 + flag）：

| 码 | 条件 | 含义 |
|---|---|---|
| **DESC_ZERO** | G2 入口 `desc[0..3]` 全 0 | G2 会按位清 ctx+0x3C..0x3F ⇒ **清 pas 的直接原因 = desc 构建结果为 0**（根因 0x89B560/0x7F26F0：drive 描述符 +0x8E / 几何门） |
| **DESC_NUM_GATE** | `desc[0..3]`≠0 但数值门有 0（/≤0x3F） | 现场与 0x7F26F0 静态路径不一致（时序/分支）；G2 本轮不清 |
| **DESC_OK** | `desc[0..3]` 全非 0 且 4 门全非 0（/>0x3F） | **G2 不会清**；pas 若仍 0 ⇒ G2 前已 0 或 G2 后另有清理者 |
| **CTX_FLAGS** | ctx+0x3C 8 组样本 zero/nonzero 计数 + top 分布 | 配合上面三码判"谁清的/何时清的" |

- `CTX_FLAGS` 最新样本=0 且 `DESC_OK` ⇒ pas 在 **G2 之前**已 0（E1/派发器侧，非 G2 清除）；
- `DESC_OK` 且 ctx 非 0 ⇒ G2 不清 ⇒ 看 G2 之后的写者（与 v6.4 门 B 数据合判）。

---

## 一、包结构（**2 desc = 1 cave + 1 hook** / NEW=260B ≤ 0x400 / FLAGS=1 / 窗1 洞）

| # | desc | dst PA | len | src_off | 站点/file | 说明 |
|---|---|---|---|---|---|---|
| 0 | `cave_v65` | `0x4_1CA38100` | 256 | 0 | file `0x2100` | 64 条 cave（stock 零区 `0x2100..0x2200` 恰好占满） |
| 1 | `hook_H` | `0x4_1D2D2438` | 4 | 256 | file `0x89C438` | `06fbff97`（`bl 0x89B050`）→ `3297dd17`（`b cave`） |

- 窗0 `0x4_10000000..0x4_30000000`；窗1（洞）`0x4_1A000000..0x4_1A002000`；MB_FLAGS=1；2 desc。
- `DESC` = `0081a31c040000000001000000000000 38242d1d040000000400000000010000`
- `payload_new.bin`（260B）sha256 前 16 = `2c7ee306e5226e04`；`cave_v65.bin`（256B）sha256 前 16 = `809062447b840695`。
- **站点原字 ◆ 镜像断言**：`file 0x89C438 = 06fbff97`（`bl #0x1d2d1050` = G2 VA `0x1_1D2D1050`）；
  上下文 `0x89C430 mov x1,x19`（`aa1303e1`）、`0x89C434 add x0,sp,#0x358`（`910d63e0`）、
  next `0x89C43C = f0000000`（adrp）、G2 首条 `0x89B050 = 020080d2`（`mov x2,#0`）——全部镜像断言。
- **cave 选址 ◆**：file `0x2100..0x2200` stock 全零（镜像断言；在大零区 `0x1B78..0x3168` 内），
  cave=256B 恰好占满、**尾部 = `0x2200`，不碰 v6.4 cave `0x2200..0x23D0`**。
  ⚠ v5.8 历史 cave 曾在 `0x2100..0x2350`：若同 boot 残留旧包，`stage_v65.py` 的 cave live 门禁
  （只允许 stock 全零/本包）会 abort（零写入），不会覆盖。

---

## 二、cave 行为（64 条，◆ 汇编 + Unicorn 逐条验收）

```
stp x9,x10,[sp,#-0x30]! ; stp x11,x12,[sp,#0x10] ; str x13,[sp,#0x20] ; mrs x16,nzcv   ; 保存 x9-x13 + NZCV
movz/movk×3 → x9 = 洞首 VA 0x1_1A001E00
ldr/add/stp：magic 0xDEDE + count++（0x1E00/0x1E04）            ; 先落盘
and w12,count,#7 → 0x1E08 idx
dc civac(x9) + dsb ish                                          ; 任何 deref 前先 flush
0x1E40+idx*8 = x0(desc) ; 0x1E80+idx*8 = x1(ctx)                ; x13 递推 +0x40
范围检查：x0 与 x1 各 `lsr #28; cmp #0x11; b.ne Lskip`          ; 高 4bit 前缀 0x11 才 deref
0x1EC0+idx*4 = u32[x0]（= desc[0..3] 逐字节）
0x1EE0/0x1EE4/0x1EE8/0x1EEC = u32[desc+8]/+0x10/+0x18/+0x20     ; 数值门最新一组
0x1F00+idx*4 = u32[ctx+0x3C]                                     ; pas 标志 ring
Lskip: flush 5 条 cache line（0x1E00/40/80/C0/100）+ dsb ish
msr nzcv,x16 ; ldr x13 ; ldp x11,x12 ; ldp x9,x10,[sp],#0x30     ; 完全恢复
movz/movk×3 → x30 = next 0x1_1D2D243C ; bl 0x89B050               ; 重放原 bl（G2 返回到 cave）
movz/movk×3 → x30 = next ; b 0x1_1D2D243C                          ; 再置 x30 后回 next
```

**x30 / NZCV / bl 重放语义（◆）**：

- stock：site 处 `bl` 写 `x30 = site+4`；G2 入口 x30=site+4，G2 `ret` 回 `0x89C43C`，返回后 x30=site+4。
- cave：`bl G2` 后 x30 = cave 内返回地址，G2 `ret` 回 cave；cave **再显式置 x30=site+4 后 `b next`**
  ⇒ **到达 site+4 时 x30=site+4、SP=入口值、NZCV=G2 的**（与 stock 可观测状态一致）。
  G2 **入口**的 x30 是 cave 内 bl 的返回地址（≠stock 的 site+4，仅影响 G2 自己的 ret 落点，
  不影响任何入口参数/标志）；这是"cave 内重放 bl + 回 next"的唯一可行形式（`b` 尾调用则会吞掉
  site+4 的后续直线，不做）。
- NZCV：采样指令会改标志 ⇒ **入口 mrs 保存、采样后 msr 恢复**，G2 在"与 stock 相同的标志"下执行，
  出口标志由 G2 自身决定。x14/x15/x17-x29 完全未触碰；x16 只作 NZCV scratch（caller-saved）。

**洞布局（PA `0x4_1A000000` = VA `0x1_1A000000`）**：

| 偏移 | 字段 | 说明 |
|---|---|---|
| `0x1E00` | magic `0xDEDE`（u32） | 有效性判据 |
| `0x1E04` | count（u32） | G2 调用点执行次数（**先 ++ 再取 idx**：首写槽 1，槽 0 要等第 8 次） |
| `0x1E08` | idx（u32） | `count & 7` |
| `0x1E40+idx*8` | x0（u64） | desc 指针（=sp+0x358） |
| `0x1E80+idx*8` | x1（u64） | ctx 指针（=x19） |
| `0x1EC0+idx*4` | u32[x0] | **byte0..3 = desc[0..3]**（8 组 ring） |
| `0x1EE0/0x1EE4/0x1EE8/0x1EEC` | u32 | desc[8]/desc[0x10]/desc[0x18]/desc[0x20]（**最新一组** 4 个数值门） |
| `0x1F00+idx*4` | u32 | **ctx+0x3C** pas 标志（8 组 ring） |
| `0x1F20..0x2000` | — | 不写（Unicorn 断言零） |

⚠ **布局与任务字的对齐说明（诚实标注）**：任务字把 desc 字节写成 `0x1EC0+idx*4` 及 `0x1EC4/8/C`、
数值门写成 `0x1EE0+idx*4` 及 `0x1EE4/8/C`。若四字段各自成 8 槽 ring 会互相覆盖（0x1EC0+idx*4 的
8 槽占满 0x1EC0..0x1EE0），且 cave 区只有 0x100B。本包实现：**desc[0..3] 用 u32[x0] 一次装载、8 组
ring 存 `0x1EC0+idx*4`**（lane0=desc[0] 落在任务字首地址；lane1..3 即该 4B 记录内偏移 +1..+3）；
**数值门 4 个 u32 存任务字的 `0x1EE0/0x1EE4/0x1EE8/0x1EEC`（最新一组）**；ctx 标志 8 组 ring 存
`0x1F00+idx*4`（与任务字完全一致）。8 组完整采样 = desc/x0/x1/ctx；数值门因 0x100B cave 上限只保留
最新一组（如需 8 组 ring 需 cave 扩到 `0x2100..0x2300` 并重做本包）。

---

## 三、上机顺序（必须按此顺序）

```
1) 装桩 PASS：服务模式 04DA:2370，EL3 写桩 PASS（先跑 harness/自检，见 SOP）
2) stage + ARM：
   默认：.venv-mac/bin/python work/s9port/probe/v65/stage_v65.py
     门禁：cave live ∈ {stock 全零, 本包}；hook_H live ∈ {stock 06fbff97, 本包 b}；
          EXP=live；回读 NEW/EXP/DESC 一致 → ARM
   USB 不稳：加 --min（cave EXP=全零、只读 hook 现场；仅首次安装/新电源周期可用）
3) 同一 boot 内正常模式录 60p ≥30s（与 h1v3 现场相同的操作序列）
4) 电源周期 → 回服务模式 → read_v65.py（判 DESC_ZERO / DESC_NUM_GATE / DESC_OK / CTX_FLAGS）
   （可选：先加 --raw；长时间录制后可再读一次看 count 增量/分布）
```

⚠ **回滚**：全部是易失 DRAM 补丁，**电源周期即回滚**；不改 UPD/NAND/EEPROM。
⚠ 若洞已有本包 magic（同 boot 二次 stage）⇒ stage 会提示；先电源周期。
⚠ `--min` 的 cave EXP=全零：若同 boot 已 stage 过（cave 已是本包）请用默认模式，否则 EXP 门禁失败。

---

## 四、判读器（`read_v65.py`）

- **live 门禁（全只读）**：cave==本包；hook ∈ {stock, 本包 b}；上下文打印
  `0x89C430/0x89C434/0x89B050` 三个镜像常量现场字（便于确认镜像/站点未变）。
- 打印 **8 组样本**（槽 k：desc 4 字节、x0、x1、ctx+0x3C）+ **数值门最新一组** + **分布**
  （desc ring 分布、ctx 标志 zero/nonzero/top）。
- `--label 60p` 落 `read_v65_60p.json`（含 raw/decoded/judge）；`--raw` 打印洞原始字节；
  `--self-test` 离线 22 断言（解码/ring 语义/4 状态判读/结论句/常量/门禁集合）。

---

## 五、构建 / 离线验收（`SELFTEST.log` 有原始输出）

```bash
.venv-mac/bin/python work/s9port/probe/v65/build_v65.py        # 重建 cave/desc/json（断言镜像原字）
.venv-mac/bin/python work/s9port/probe/v65/unicorn_test.py     # 行为验收 PASS 57 / FAIL 0
.venv-mac/bin/python work/s9port/probe/v65/read_v65.py --self-test    # 判读器自测 PASS 22 / FAIL 0
.venv-mac/bin/python work/s9port/probe/v65/stage_v65.py --plan-only   # staging 计划（零写入）
```

本包离线验收：

- `build_v65.py`：**PASS 36 / FAIL 0**（镜像 sha/站点原字+5 条上下文/G2 首条/bl 解码目标=G2/
  stock 零区断言/cave 64 条=256B/反汇编复核：无 adrp、dc×6+dsb×2、NZCV 成对、栈帧成对、
  范围检查两条、x30 两次构造/bl+b 收尾/2 desc/NEW/窗/PA 关系）；
- `unicorn_test.py`：**PASS 57 / FAIL 0**（包级 16 + 静态 7 + 主路径 13 + 返回路径 7 + 范围检查 5 +
  ring 绕环 6 + 洞写面 3；含 PC 停 G2、x30、x0/x1/SP/NZCV、x9-x13 恢复、8 组采样值、4 个数值门、
  G2 ret 返回→next、x0/x1 越界不 fault 不 deref、9 次绕环、洞外零、历史洞零）；
- `read_v65.py --self-test`：**PASS 22 / FAIL 0**（解码 + ring + DESC_ZERO/DESC_NUM_GATE/DESC_OK/
  CTX_FLAGS + 结论句 + 常量/live 集合）；
- `stage_v65.py --plan-only`：PASS（2 desc / NEW=260B / DESC hex / 窗/FLAGS=1）。

构建用 clang（`-target aarch64-none-elf -c`）汇编 cave，Python 回填 2 个远跳（`bl G2`/`b next`），
Unicorn 2.1.4 逐条执行验收。**全程离线，不连相机/不碰 USB。**

---

## 六、边界与风险

- **本包只做采样/判别，不做修复**：不改变任何业务路径（只读 desc/ctx + 重放 bl G2）；
  洞/magic 在 DRAM，掉电即清（电源周期后读不到 = 正常）。
- 洞 ring 只保留最近 8/16 次 ⇒ `desc_hist`/`ctx_hist` 是**最近样本分布**，count 是全程计数。
- deref 范围检查 `(x>>28)==0x11`：真实 desc(栈)/ctx(0x1_1x…) 均通过；越界只落 x0/x1 指针、不 deref、
  不引入新 fault 面（Unicorn 已验 x0=0 / x1=0 / 0x2_00000000；0x1_1FFFFFF8 前缀合法会 deref —— 
  与 stock 同址读，stock 也会 fault）。
- 数值门只保留最新一组（见 §二布局说明）；若需逐次分布需 cave 扩区重做。
- 本包**不装 E1**：ctx+0x3C 的样本反映"该现场"真实值（E1 未装 ⇒ 全 0 属预期，判读器会区分
  "G2 前已 0"与"G2 清"）；如需 E1 对照，另按 `work/test-ledger/gate-plan-20261210-E1-pas.md` 装。
- 未闭环（○）：`desc[0..3]` 的源头（`[ctx+0x1B0]` drive 描述符 +0x8E / T0[46]/id10 运行时选择）
  不在本包采样范围（静态结论见 `work/s9port/open/deep_g2_desc_source.md`）；本包只回答
  "G2 入口现场是什么/谁在 G2 处清"。
