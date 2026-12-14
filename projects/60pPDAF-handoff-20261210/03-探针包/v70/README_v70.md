# v7.0 · stock 30p 正对照 + h1v3 60p 只读对照探针（双模式同探针）

> 构建代理 `build-v70-dualcontrol`，2026-12-10 19:2x–19:5x，**纯离线**：只读
> `work/compress_pr_app.bin`（S5M2X V2.7 / MC8223X，36,160,000 B，sha256 `75a4946f…b333`）；
> **未连相机 / 未碰 USB / 未跑模拟器 / 未写任何既有产物**。
> 依据：`analysis/540-为什么越弄越多-复盘审计-20261210.md` §四.4（30p 正对照从未做过）、
> §五.2（唯一实验：路径限定 + 双模式 + 下游真相）、§六.3（所有计数必须带 LR/ctx 身份）、§六.7（强制正对照）。
> 换算：**file = VA − `0x1_1CA36000`；PA = VA + `0x3_00000000`**。

---

## 〇 一句话

**同一套只读探针**（3 个 hook + 1 个合并 cave，4 desc）分别测 **stock 30p（正对照，PDAF 工作）**
与 **h1v3 60p（不工作）**；所有计数都带 **LR/ctx 身份标签**，并在**同轮、同一洞**直采终局判据
`u32[ctx+8]`（PD 帧号）、`u32[ctx+0xAEAC]`（PD 主数据哨兵）、事件 `A6658`（`VA 0x1_160B6658`）
与 H3 的 ctx pas 标志 `u8[ctx+0x3C]`。用两份 read 结果 `--compare` 得出
`CONTROL_CHAIN_ALIVE / TARGET_CE_ONLY / TARGET_DEAD` 判读。**本包不改任何数据/状态（只读计数）**。

---

## 一 包形态（4 desc / NEW=416B ≤ 0x400 / MB_FLAGS=1）

| # | 名称 | dst PA | file | 长度 | 说明 |
|---|---|---|---|---|---|
| 0 | cave_merged | `0x4_1CA37C00` | `0x1C00` | 404B | stock 全零区；H1 156B @+0 + H2 112B @+0xA0 + H3 132B @+0x110（16B 对齐，pad 4/0） |
| 1 | hook_statpas | `0x4_1D724E80` | `0xCEEE80` | 4B | `sub sp,sp,#0x600` → `b cave1` |
| 2 | hook_fill_thunk | `0x4_1D3021B0` | `0x8CB1B0` | 4B | `b #0xD4BB90` → `b cave2` |
| 3 | hook_g2_entry | `0x4_1D2D1050` | `0x89B050` | 4B | `mov x2,#0` → `b cave3` |

- 窗0 = `0x4_10000000..0x4_30000000`（4 desc 全在此）；**窗1(洞) = `0x4_1A000000..0x4_1A004000`**（洞扩到 0x2400+，写面 0x2000..0x2310）。
- cave 选址 `file 0x1C00..0x1DC0`：镜像断言**全零**，且避开 v6.3 `0x1B80` 区与 v5.2 cave B `0x1EDC`（`build_v70.py` 运行时断言）。
- 三段 cave 同属 **1 个 cave desc**；NEW = cave + 3×b，sha256 `b40dd94f1e61a53f…668bc5`；
  cave sha256 `6f494fd1340e9b84…277c0a`；DESC = `007ca31c 04000000 94010000 00000000 804e721d 04000000 04000000 94010000 b011301d 04000000 04000000 98010000 50102d1d 04000000 04000000 9c010000`。

### cave 约束（构建期静态审计 + Unicorn 验收）

- **scratch 仅 x10-x17**（w11/x11/x12/x13/x14/x15/x16/x17）；不写 x19-x29/x30；
- **无栈帧**（H1 末尾 `sub sp,sp,#0x600` 是站点原指令重放，不是 cave 帧）；
- **deref 前范围检查**：H1 读 `ctx+8/+0xAEAC/+0x318` 前 `lsr x15,x0,#32; cmp #1; b.ne`；
  H3 读 `[x1+0x3C]` 前同样检查 x1 ⇒ 只有 VA `0x1_xxxxxxxx` 段才 deref；
  ⚠ 边界（如实）：这是**段级**检查，`0x1` 段内非法指针仍会 deref 故障（与原函数自己 deref ctx 同风险，Unicorn B16/D11 已把该边界写成断言）；
- **magic/count 先落盘 → 采样 → `dc civac`（覆盖全部 64B 行）+ `dsb ish`**；
- H1 有 **2 个 adrp**（洞页 `x16` + 事件页 `x17`），H2/H3 各 1 个（洞页 `x16`）。

---

## 二 站点语义（原字节全部取自镜像，`build_v70.py` 断言）

### H1 file `0xCEEE80` — `Isp_common_StatPas` 入口（首条 `sub sp,sp,#0x600`，原字 `d11803ff`）

- 入口 **x0 = ctx**（`0xCEEE9C mov x25,x0` 前）、**x30 = 调用者 LR**（函数入口保存 x30 到 `[sp+0x80]`）。
- 采样：`magic 0xE1E1 / count / x0 / LR(x30) / u32[x0+8] / u32[x0+0xAEAC] / u32[x0+0x318] /
  u32[VA 0x1_160B6658]（事件 A6658，H1 内绝对地址直采，不 hook）`。
- 期望 LR（file）：调用者 A `0xDD0110`（`0xDD010C bl`）、调用者 B `0xDDF8F4`（`0xDDF8F0 bl`）。
- 洞 8 槽，**每槽 0x20B**：`+0x00 x0(8B) / +0x08 LR(8B) / +0x10 ctx+8(u32) / +0x14 ctx+0xAEAC(u32) /
  +0x18 ctx+0x318(u32) / +0x1C 事件 A6658(u32)`；槽 = `0x2010 + (count&7)*0x20`。

### H2 file `0x8CB1B0` — fill thunk（单指令 `b #0xD4BB90`，原字 `14120278`）

- 站点是**尾分支 thunk**：x30 仍是 fill 的调用者 LR；cave 采完样本后**直接 `b 0xD4BB90`**（无指令重放）。
- 采样：`magic 0xE2E2 / count / LR ring[8] / LR 直方图 16 桶 bin=(LR>>4)&0xF`。
- 期望 LR（file）：**视频 `0x89E930`**（call-site `0x89E92C`，capture monitor）vs
  **静照 `0x8B4984`**（call-site `0x8B4980`）；两类的 `(LR>>4)&0xF` 分别为 **3 / 8**，直方图桶可直接区分。
- 洞 0x2100 区：`magic 0x2120 / count 0x2124 / idx 0x2128`（H1 槽区需 0x110B ⇒ H2 头从 0x2120 起）、
  ring `0x2130+idx*8`、hist `0x2170+bin*4`。

### H3 file `0x89B050` — G2 入口（首条 `mov x2,#0`，原字 `d2800002`）

- **寄存器语义（json 已写明）**：call-site（file `0x89C430 mov x1,x19` + `0x89C434 add x0,sp,#0x358`
  + `0x89C438 bl 0x89B050`）⇒ 入口 **x0 = desc（monitor 的 `sp+0x358`）、x1 = ctx（monitor 的 x19）**；
  函数体 `0x89B054 add x3,x1,x2`、`0x89B058 ldrb w4,[x3,#0x3c]` ⇒ **ctx pas 标志在 `u8[x1+0x3C]`**，
  故取 **x1** 而非 x0；cave 重放 `mov x2,#0` 后 `b 0x89B054`。
- 采样：`magic 0xE3E3 / count / LR(x30) / x0 / x1 / u32[[x1+0x3C]..+0x3F]`（4 字节 ctx pas 标志打包，
  低字节 = `u8[ctx+0x3C]`，读取侧另出 `flag_u8` 分布）。
- 期望 LR（file）：**视频 `0x89C43C`**（call-site `0x89C438`）vs **其它 `0x8ABECC`**（call-site `0x8ABEC8`）。
- 洞 0x2200 区：`magic 0x2200 / count 0x2204 / idx 0x2208`；槽 `0x2210+idx*0x20`：
  `+0x00 LR(8B) / +0x08 x0(8B) / +0x10 x1(8B) / +0x18 4B 标志(u32)`。

### 洞布局总表（读窗 PA `0x4_1A000000 + 0x2000..0x2320`，0x320 B）

| 区 | 偏移 | 字段 |
|---|---|---|
| H1 | `0x2000/0x2004/0x2008` | magic `0xE1E1` / count / idx |
| H1 | `0x2010+(idx&7)*0x20 +0x00/0x08/0x10/0x14/0x18/0x1C` | x0 / LR / ctx+8 / ctx+0xAEAC / ctx+0x318 / 事件 A6658 |
| H2 | `0x2120/0x2124/0x2128` | magic `0xE2E2` / count / idx |
| H2 | `0x2130+idx*8` / `0x2170+bin*4` | LR ring[8] / LR 直方图 16 桶 |
| H3 | `0x2200/0x2204/0x2208` | magic `0xE3E3` / count / idx |
| H3 | `0x2210+(idx&7)*0x20 +0x00/0x08/0x10/0x18` | LR / x0(desc) / x1(ctx) / ctx 标志 4B |

---

## 三 文件

```
build_v70.py      # 离线构建：镜像原字节断言 + stock 零区断言 + 汇编/编码/合并 + 指令级审计 + json/洞描述符
cave_merged.bin   # 404B 合并 cave（三段；反汇编见 disasm.txt）
payload_new.bin   # 416B：cave + 3 hook 新字（desc 顺序 = cave/H1/H2/H3）
payload_desc.bin  # 4 desc × 16B（PA/len/src_off）
build_v70.json    # 全量元数据（站点/上下文/洞布局/审计/判读码/对比说明）
stage_v70.py      # 上机 staging：默认/--min；live 门禁 → 4 desc → 回读 NEW/EXP/DESC → ARM
read_v70.py       # 读洞与判读：H1/H2/H3 分布 + 3 判读码 + --compare 双模式对比 + --self-test
unicorn_test.py   # 离线验收：70 断言（包级 26 + H1 16 + H2 11 + H3 11 + 集成 6）
disasm.txt        # cave 三段反汇编（地址/编码/反汇编三列）
SELFTEST.log      # build + unicorn(70 PASS) + read self-test(16 PASS) + stage plan 全日志
```

离线验收：`build_v70.py` → **OK**；`unicorn_test.py` → **PASS 70 / FAIL 0**；
`read_v70.py --self-test` → **PASS 16 / FAIL 0**；`stage_v70.py --plan-only` → OK（零写入）。
复跑：`.venv-mac/bin/python work/s9port/probe/v70/{build_v70,unicorn_test}.py`。

---

## 四 上机流程（服务模式 04DA:2370 + 写桩 PASS；540 §五.2）

1. **装桩 PASS**（服务模式；本包只用 EL3 写桩装代码补丁，不碰 NAND/loader）。
2. `.venv-mac/bin/python work/s9port/probe/v70/stage_v70.py --wait-done 120`
   - 门禁：cave live ∈ {stock 全零, 本包}；hook live ∈ {stock, 本包 b}；洞预检无本包 magic；
   - 回读 NEW/EXP/DESC 一致后才 ARM；`--min` 为 USB 不稳时最小读（cave 假设全零，仅首次/新电源周期有效）。
3. 同一 boot 触发一次写桩（拍照/录 10s 落卡）→ DONE=`0x5A5AA5A5`。
4. **电源周期**（清洞：本包不清洞，洞是 DRAM 持久值）→ 正常模式 **stock 30p** 录 ≥30s
   → 电源周期 → 服务模式 `read_v70.py --label stock30`。
5. **再一轮**（电源周期 → 重装 / 或换 h1v3 包 → 60p 录 ≥30s → 电源周期 → 服务模式
   `read_v70.py --label target60`）。两轮必须**同一套 v7.0 探针**、**同一 boot 只触发一种模式**、
   **不做服务模式快门/静照混入**（540 §五.2：避免 M1/M7 路径污染）。
6. `.venv-mac/bin/python work/s9port/probe/v70/read_v70.py --compare \
     work/s9port/probe/v70/read_v70_stock30.json work/s9port/probe/v70/read_v70_target60.json`

read 输出：H1（count / ctx 不同值 / LR 不同值 / **ctx+8**、**ctx+0xAEAC**、ctx+0x318、事件 值分布）、
H2（count / LR 分布两类 / 直方图）、H3（count / LR 分布两类 / x0/x1 分布 / ctx 标志分布），
并把 raw 结果按 `--label` 落盘 `read_v70_<label>.json`（可回溯；540 §三 M3 要求）。

---

## 五 判读码（互斥；单份只作半判，**必须两份对比**）

| 码 | 条件 | 含义 / 下一步 |
|---|---|---|
| `CONTROL_CHAIN_ALIVE` | H1/H2/H3 计数>0 **且** H1 采到 `ctx+8` 出现非 0 | PD 数据面在产数；**30p 正对照期望**（观测链有效）。若 60p 也如此 ⇒ 与前提矛盾，复核 LR/模式 |
| `TARGET_CE_ONLY` | H1/H2/H3 计数>0 **但** `ctx+8` 全 0 | CE/StatPas 已配置但 PD 数据面不产数 ⇒ **B4 定案候选**（查 senStripNum/area 与 address_lsi 写者） |
| `TARGET_DEAD` | H1/H2/H3 计数全 0 | 60p 视频路径没走到任一站点 ⇒ 回请求/描述符层（备选路线 A） |
| 辅助 `PROBE_BLIND` | magic 与 count 不一致 / live 门禁 FAIL | 探针失明/未装/被覆盖 ⇒ **本份不得判读**，本轮作废 |
| 辅助 `TARGET_PARTIAL` | 部分站点>0、链不完整 | 按 540 §五 判据 3/4 分流（H1=0 ⇒ 请求层；H1/H2>0 但 H3=0 ⇒ 站点时序） |

`--compare` 的最终码：`B4_CE_WRITES_NO_PD_DATA`（30p 活 + 60p CE_ONLY）/ `TARGET_UPSTREAM_DEAD`
（30p 活 + 60p DEAD）/ `PROBE_BLIND_CONTROL_BROKEN`（30p 不活 ⇒ 本轮作废，540 §五 停止条件①）/
`TARGET_CE_AND_PD_ALIVE_REVIEW` / `INCONCLUSIVE`。

**停止条件（写进判读输出）**：①未拿到 raw + live 门禁全过 ⇒ 本轮作废，不得据此开下一层；
②连续 2 轮同一判据无新字节 ⇒ 停该路线；③自 540 §五.2 起，任何方向向上游回退 >1 层即触发复盘。

---

## 六 边界（如实）

- **纯离线**：本包只做构建/静态审计/Unicorn 验收；没有真机读数，因此"h1v3 60p 是否生效"仍 ○，
  判读必须等上机两份 read。
- 未连相机/USB、未跑模拟器、未修改任何既有产物；**只读探针**：3 个 hook 均为 `b`，
  cave 只写 DRAM 洞 `0x1_1A000000+0x2000..0x2310`，掉电失效；不碰 NAND/loader/启动区。
- H2 站点是**多路径共享** thunk（视频/静照两个调用点），本包用 **LR 分布**区分（540 §六.3），
  不再有"计数无法归因"问题；H3 同理（x0/x1+LR）。
- H1 直采 `ctx+0xAEAC` 依赖 ctx 对象有效；段级范围检查不是完整指针校验（见 §一 边界）。
- 洞为 DRAM 持久值：**每次上机（模式切换）前必须电源周期**，否则计数/采样跨轮累计（540 §三 M2）。
- 事件 A6658（`VA 0x1_160B6658`）由 H1 cave 直接读：它是 H1 执行时的值，不是逐帧值（H1 调用频率即采样频率）。

---

*（v7.0 完 · 构建代理 `build-v70-dualcontrol` · 2026-12-10）*
