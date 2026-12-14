# v6.4 · fill 未触发层级判别只读探针（L2 monitor/request[8] vs L3 门 B）

> 子代理 `build-v64-l2gate`，2026-12-10（**纯离线**：只读 `work/compress_pr_app.bin`
> （S5M2X V2.7 / MC8223X，36,160,000 B，sha256 `75a4946f…`）；**未连相机、未碰 USB/写桩、
> 未写任何固件/NAND/DRAM**）。
> 换算：**file = VA − `0x1_1CA36000`；PA = VA + `0x3_00000000`**。
> 等级：**◆ 指令/字节直读可复核｜◇ 强推断｜○ 未闭环**。

---

## 〇、本包回答什么

本轮录制 **fill 未触发**，要判层级（依据 `work/s9port/open/deep_fill_trigger.md`）：

- **L2**：monitor（`0x89C0E0`）本轮**是否被调用**、`request[8]`（`u32[x28+8]`）是什么值
  （只有 `0x64/0x66/0x67/0x68` 才是 monitor 分派阶段，`0x65/0x69` 走别的路径）；
- **L3**：monitor **内部门 B `0x89D458 cbnz w1`** 是否通过（`w1 = OR(ctx+0x3C..0x3F)`，非零 ⇒ 进 fill 块 `0x89E8BC`）。

本包 = **4 个只读采样 hook + 1 段 cave**，每个 hook 只做「计数/采样 → 重放原指令 → 跳回 `site+4`」，
**不改任何业务语义**，电源周期即回滚。

```
M  0x89C0E0  monitor 入口（mov x16,#0x1650）  计数 + x0(ctx) + ctx+0x30/0x3C + ring → 洞 0x1A00  magic 0xDADA
R1 0x89F9CC  ldr w0,[x28,#8]（request[8]）    计数 + x28 + u32[x28+8] + ring_16    → 洞 0x1B00  magic 0xDBDB
R2 0x89FD8C  cmp w0,#0x64（<0x66 路径）       计数 + w0 + ring_16                 → 洞 0x1C00  magic 0xDCDC
B  0x89D458  cbnz w1（门 B）                  计数 + w1 + 通过次数 + x19/x20 +
                                              ctx+0x30/0x3C + ring_8              → 洞 0x1D00  magic 0xDDDD
```

---

## 一、包结构（5 desc = 1 cave + 4 hook / NEW=480B ≤ 0x400 / FLAGS=1 / 窗1 洞 `0x4_1A000000..0x4_1A002000`）

| # | desc | dst PA | len | src_off | 站点/file | 说明 |
|---|---|---|---|---|---|---|
| 0 | `cave_v64` | `0x4_1CA38200` | 464 | 0 | file `0x2200` | 4 段 stub（stock 零区 `0x2200..0x2400`） |
| 1 | `hook_M` | `0x4_1D2D20E0` | 4 | 464 | file `0x89C0E0` | `10ca82d2`(mov x16,#0x1650) → `4898dd17`(b cave+0x000) |
| 2 | `hook_R1` | `0x4_1D2D59CC` | 4 | 468 | file `0x89F9CC` | `800b40b9`(ldr w0,[x28,#8]) → `298add17`(b cave+0x070) |
| 3 | `hook_R2` | `0x4_1D2D5D8C` | 4 | 472 | file `0x89FD8C` | `1f900171`(cmp w0,#0x64) → `5389dd17`(b cave+0x0D8) |
| 4 | `hook_B` | `0x4_1D2D3458` | 4 | 476 | file `0x89D458` | `21a30035`(cbnz w1) → `b793dd17`(b cave+0x134) |

- 窗0 `0x4_10000000..0x4_30000000`；窗1（洞）`0x4_1A000000..0x4_1A002000`；MB_FLAGS=1；≤6 desc。
- `DESC` = `0082a31c04000000d001000000000000 e0202d1d0400000004000000d0010000
  cc592d1d0400000004000000d4010000 8c5d2d1d0400000004000000d8010000
  58342d1d0400000004000000dc010000`
- `payload_new.bin` sha256 = `b2311a7e74517d60…`；`cave_v64.bin` sha256 = `953f14597e360886…`。

**cave 选址（◆ 镜像 stock 零断言）**：file `0x2200..0x2400` 全零（大零区 `0x1B78..0x3168` 之内）；
避开 v6.3 cave `0x1B80`/`0x2400`、v6.1 `0x2600`、v6.2 `0x2E00`。⚠ 历史 v5.8 曾在 `0x2100..0x2300`
放 cave（非本轮链）；若同 boot 残留旧包，`stage_v64.py` 的 live 门禁会 abort（零写入），不会覆盖。

---

## 二、cave 行为（每段 stub，◆ 汇编 + Unicorn 断言）

统一骨架（每段独立，共享同一 cave desc）：

```
stp x9,x10,[sp,#-0x20]! ; stp x11,x12,[sp,#0x10]   ; 保存 scratch（x9-x12）
movz/movk ×3 → x9 = 洞首地址（0x1_1A001A00 / 1B00 / 1C00 / 1D00）
洞采样：magic 常量 + count++（stp 一次写 magic/count）+ 现场字段
（可选 ring：idx = count & mask，写 ring[slot]，slot = k & mask）
dc civac ×2 + dsb ish                      ; 清洞所在 2 条 cache line → EL3 只读可见
ldp/ldp 恢复 x9-x12                        ; 寄存器完全透明
重放原指令 + b 回 site+4                    ; 语义等价
```

各段细节：

- **M**：`str x0,[洞+8]`；`cbz x0` 保护后读 `ctx+0x30`（request[0]）与 `ctx+0x3C..0x3F`
  （E1/G2 后 pas 标志）→ `+0x10/+0x14`，并写 `ctx3C_ring[8]`（`+0x40`，count&7）。
  重放 `mov x16,#0x1650` 后跳 `0x89C0E4`。x0 不被破坏（monitor 函数参数）。
- **R1**：`str x28,[洞+8]`；`cbz x28` 保护后读 `u32[x28+8]` → `+0x10` 与 `req8_ring[16]`（`+0x40`）。
  重放 `ldr w0,[x28,#8]` 后跳 `0x89F9D0`。
- **R2**：`str w0,[洞+8]` + `w0_ring[16]`；**最后一条重放 `cmp w0,#0x64`**（跳回不碰 NZCV，
  保证 `site+4` 的 `b.lo` 看到正确标志）。跳 `0x89FD90`。
- **B**：`str w1`、`pass_count++`（`w1 != 0`）、`str x19/x20`；**范围检查** `lsr x19,#32; cmp #1`
  后可选读 `u32[x19+0x30]`、`u32[x19+0x3C]` → `+0x20/+0x24`；
  `ring[8]`（`+0x40`）存 `u64 = (ctx3C<<32) | w1`。
  重放原 `cbnz w1` 语义：`cbz w1,Lb_fall; b 0x89E8BC(fill 块); Lb_fall: b 0x89D45C`。

> 洞 ring 语义：**count 先 ++ 再 idx = count & mask** ⇒ 第 k 次写槽 `k & mask`（首次写槽 1，槽 0 要等第 mask+1 次）。
> `read_v64.py` 用 count 反推已写槽，不把未写槽当 0 值统计。

---

## 三、洞布局（PA `0x4_1A000000` = VA `0x1_1A000000`）

| 洞 | 地址 | 字段 |
|---|---|---|
| M | `0x1A00` | magic `0xDADA`@0 / count@4 / **x0(ctx)**@8 / ctx+0x30@0x10 / ctx+0x3C@0x14 / `ctx3C_ring[8]`@0x40（u32） |
| R1 | `0x1B00` | magic `0xDBDB`@0 / count@4 / x28@8 / **req8**@0x10 / `req8_ring[16]`@0x40（u32） |
| R2 | `0x1C00` | magic `0xDCDC`@0 / count@4 / **w0**@8 / `w0_ring[16]`@0x40（u32） |
| B | `0x1D00` | magic `0xDDDD`@0 / count@4 / w1@8 / pass_count@0xC / x19@0x10 / x20@0x18 / ctx+0x30@0x20 / ctx+0x3C@0x24 / `ring[8]`@0x40（u64=(ctx3C<<32)\|w1） |

⚠ 洞在 DRAM：电源周期（不拔电池）后仍可读；拔电池会清。
⚠ 本包只写 `0x1A00..0x1D80`；v6.x 历史洞（`0x1000/0x1100/0x1400/0x1500`）不写，Unicorn 断言保持零。

---

## 四、`read_v64.py` 输出与判读

### live 门禁（全部只读）
`cave_v64` == 本包 cave；4 个 hook ∈ {stock 原字, 本包 b}；E1（`0x89F834` ∈ {stock `60260034`, NOP `1f2003d5`}，上下文）。

### 洞口打印
M count / ctx / ctx+0x30/0x3C；R1 count / x28 / req8；R2 count / w0；
B count / w1 / pass_count / x19 / x20 / ctx30 / ctx3C / ring 分布。

### 判读码（互斥主判 + 组合 flag）

| 码 | 条件 | 含义 |
|---|---|---|
| **MONITOR_NOT_CALLED** | M 洞 magic 有效且 count==0 | monitor 本轮 **0 次**调用（fill 未触发在 L2 上游） |
| **MONITOR_CALLED** | M count>0 | monitor 被调用 |
| **REQ8_VALUES** | R1/R2 ring 的 request[8] top 值分布 | 是否出现 monitor 分派阶段 `0x64/0x66/0x67/0x68` |
| **GATE_B_PASS_RATIO** | `pass_count / count`（w1!=0 比例） | 门 B 通过率；`count=0` ⇒ 链未到门 B |

### 结论句（`★ fill 未触发最可能层级 = …`）

| 观测 | 层级 | 后续 |
|---|---|---|
| cave/hook 门禁失败 | `PROBE_NOT_INSTALLED` | 先确认 stage/ARM/DONE、同 boot 未二次 stage |
| M count=0 且 request[8] 无 0x64/66/67/68 | **L2（上游）** | VdOut 请求阶段未到 monitor 分派 |
| M count=0 但出现过 0x64/66/67/68 | **L2（存疑）** | 查 3 个 monitor 调用点 `0x89FDE0/0x8A0298/0x8A02E4` 与更上游 |
| M>0、B count=0 | **L2→L3 之间（monitor 内早退）** | monitor 内更早状态门/分支提前离开 |
| B count>0、通过率=0 | **L3（门 B 未通过，w1=0）** | 结合 ctx+0x3C 采样：E1 未装 ⇒ L0/L3；E1 已装而 ctx 采样 0 ⇒ G2（`0x89B050`）/h1v3 SDM `+0x8E` 清 pas（L1→L3） |
| B 通过率>0 | **门 B 已过 ⇒ 下游（非 L2/L3 门）** | 看 `0xD4BB90` 的 5 道数据门 / msg+4 / 全局 bit0x1000 / memcpy 计数 |

链路：`MONITOR_CALLED → 门 B 到达 → GATE_B_PASS_RATIO`；`--label 60p` 落 `read_v64_60p.json`（含 raw hex/decoded/judge）；`--raw` 打印 4 洞原始字节；`--self-test` 离线 21 断言。

---

## 五、上机顺序（必须按此顺序）

```
1) 装桩 PASS：服务模式 04DA:2370，EL3 写桩 PASS（先跑 harness/自检，见 SOP）
2) stage + ARM：
   默认：.venv-mac/bin/python work/s9port/probe/v64/stage_v64.py
     门禁：cave live ∈ {stock 全零, 本包}；4 hook live ∈ {stock 原字, 本包 b}；
          EXP=live；回读 NEW/EXP/DESC 一致 → ARM
   USB 不稳：加 --min（cave EXP=全零、只读 4 个 hook 现场；仅首次安装/新电源周期可用）
3) 同一 boot 内正常模式录 60p ≥30s（本轮 fill 未触发的同一操作序列；不需要装 E1 以外的新补丁）
4) 电源周期 → 回服务模式 → read_v64.py（判 L2/L3 层级）
   （可选：先加 --raw；长时间录制后可再读一次看 count 增量）
```

⚠ **回滚**：全部是易失 DRAM 补丁，**电源周期即回滚**；不改 UPD/NAND/EEPROM。
⚠ 若 4 洞已有本包 magic（同 boot 二次 stage）⇒ stage 会提示；先电源周期。
⚠ `--min` 的 cave EXP=全零：若同 boot 已 stage 过（cave 已是本包）请用默认模式，否则 EXP 门禁失败。

---

## 六、构建 / 离线验证（`SELFTEST.log` 有原始输出）

```bash
.venv-mac/bin/python work/s9port/probe/v64/build_v64.py        # 重建 cave/desc/json（断言镜像原字）
.venv-mac/bin/python work/s9port/probe/v64/unicorn_test.py     # 行为验收 PASS 65 / FAIL 0
.venv-mac/bin/python work/s9port/probe/v64/stage_v64.py --plan-only   # staging 计划（零写入）
.venv-mac/bin/python work/s9port/probe/v64/read_v64.py --self-test    # 判读器自测 PASS 21 / FAIL 0
```

本包离线验收（`SELFTEST.log`）：

- `build_v64.py`：**PASS 68 / FAIL 0**（镜像 sha/站点原字+上下文/stock 零区断言/4 段汇编与远跳回填/
  反汇编复核：无 adrp、dc×2+dsb、栈帧成对、尾 b 目标/5 desc/NEW/窗/PA 关系）；
- `unicorn_test.py`：**PASS 65 / FAIL 0**（包级 17 + M 11 + R1 9 + R2 8 + B 12 + 集成 6 + 其余；
  含 4 hook 重放语义（M x16/ R1 ldr / R2 cmp 的 NZCV / B 双分支）、x9-x12 保持、SP 保持、
  ctx/x28 无效不 fault、ring 绕环、4 洞互不覆盖）；
- `read_v64.py --self-test`：**PASS 21 / FAIL 0**（解码 + 4 状态判层级 + 结论句 + 常量/live 集合）；
- `stage_v64.py --plan-only`：PASS（5 desc / NEW=480B / DESC hex / 窗/FLAGS=1）。

构建用 clang（`-target aarch64-none-elf -c`）汇编 stub，Python 回填 6 个远跳 `b`（§二），
Unicorn 2.1.4 逐条执行验收。**全程离线，不连相机/不碰 USB。**

---

## 七、边界与风险

- **本包只做判别，不做修复**：采样不改变任何业务路径；填 `+0x1C68`/PAS/环等下游不在本包范围。
- **B 的“门通过”语义 = `w1 != 0` = `OR(ctx+0x3C..0x3F) != 0`**（`deep_fill_trigger` §一/§二 ◆）；
  `ctx+0x3C` 是 E1 站写、G2（`0x89B050`）可能清 ⇒ 读 `ctx3C` 样本可区分 L0/L1。
- `x19/x20` 只做指针落盘；`ctx+0x30/+0x3C` 读取有 `x19>>32==1` 范围检查（越界只落指针、不 deref）。
- R1/R2/M 的 replay 指令可能再次读同一地址（如 `u32[x28+8]`）：与 stock 同一地址、无副作用；
  若 x28 本身非法，stock 原指令同样会 fault，本包不引入新风险（Unicorn 已验 x28=0 不新增 fault 面）。
- 洞 ring 只保留最近 8/16 次 ⇒ `top` 分布是**最近样本分布**，不是全程直方；count 是全程计数。
- 未闭环（○）：本轮 fill 未触发若最终判为「门 B 已过 ⇒ 下游」，`0xD4BB90` 五道数据门需另包
  （msg+4 / `[x20+8]` / 全局 bit0x1000 / `msg+0xC/0x28/0x40` / memcpy 计数）。
- 洞地址若与其它在用 boot 的洞冲突：本包只用 `0x1A00..0x1D80`，与 v6.x 的 `0x1000/0x1100/0x1400/0x1500`、
  v6.3 的 `0xF00` 不重叠。
