# v6.6 · 60p 录制 drive 描述符指针现场采样只读探针（SDM10 判定 + G2 门输入字节）

> 子代理 `build-v66-drivedesc`，2026-12-10（**纯离线**：只读 `work/compress_pr_app.bin`
> （S5M2X V2.7 / MC8223X，36,160,000 B，sha256 `75a4946f…`）与 `work/mode7/m7_payload.bin`；
> **未连相机、未碰 USB/写桩、未写任何固件/NAND/DRAM**）。
> 换算：**file = VA − `0x1_1CA36000`；PA = VA + `0x3_00000000`**。
> 等级：**◆ 指令/字节直读可复核｜◇ 强推断｜○ 未闭环（须运行期）**。

---

## 〇、本包回答什么（承接 `work/s9port/open/deep_g2_desc_source.md`）

60p 录制时 `desc[0..3]` 被 G2 清 0 ⇒ 两条候选根因：**①+0x8E 未生效；②几何门（+0xA2/+0xB0 除 0）**。
静态链已解到 `[ctx+0x1B0] → 0x89B744 bl 0x9782C0`（存根 `b 0x983630`：把 **drive 描述符
`+0x8A..+0x8E`** 拷到 `sp+0x7C..0x80`）。**但静态无法知道运行期 `[ctx+0x1B0]` 到底指向哪张描述符**：
`T0[46]` 是否已改成 10？SMC staging 是否在录制前同 boot 生效？是否落到 id7 或回退描述符？

本包在 **`0x9782C0` 入口（拷贝发生之前）** 现场采样：

- **x0 = drive 描述符指针**（8 组 ring）⇒ 判它是不是 **SDM10：VA `0x1_1EAF9F60` / PA `0x4_1EAF9F60`**
  （我们修改的目标，file `0x20C3F60`）；
- **x30(LR)**（8 组）⇒ 该存根有 **6 个 bl 调用点**（镜像 xref）：
  `0x34D88C / 0x7F1BB0 / 0x896E4C / 0x89B744 / 0x8AF4C8 / 0x981524`；
  **LR == `0x1_1D2D1748`（= 0x89B744+4）的样本就是 G2 desc 构建链**，其余 caller 可区分；
- **G2 两道门的全部输入字节**（对 0x1_ 指针才 deref）：
  `u8[x0+0x8E]`、`u8[x0+0xA2]`、`u8[x0+0xB0]`、`u8[x0+0x8A..0x8D]`；
  **额外 1B `u8[x0+0xA0]`**（超出 lead 清单，见 §三）：h1v3 canonical `+0xA0=0x0F`、stock=0x00
  ⇒ 区分「只打 5B 最小补丁」vs「192B canonical 整块」；
- class：`1 = x0==SDM10`，`2 = x0 落 SDM 描述符页 0x1_1EAF0000..0x1_EB0000`，`0 = 其它`。

**⇒ 判读：`DRIVE_DESC_IS_SDM10` / `OTHER_SDM_SLOT` / `GEOM_FIELDS`，并直接输出「缺哪些字节」
（file 偏移 + 当前值→h1v3 期望值）。**

为什么这比 v6.5 更直接（v6.5 测的是 G2 入口 `desc[]` 结果）：本包测的是 **desc 构建的输入**，
若 `IS_SDM10` 且字段=h1v3 ⇒ 数据层已生效（G2 仍清就查几何值/其它）；若字段=stock ⇒
**60p 确实消费我们改的 SDM10，但 5B 数据补丁未生效**；若 `OTHER_SDM_SLOT` ⇒ 指针根本没指向
SDM10（`T0[46]` 未=10 / 回退描述符）——三种情况一次区分。

---

## 一、包结构（**2 desc = 1 cave + 1 hook** / NEW=312B ≤ 0x400 / FLAGS=1 / 窗1 洞）

| # | desc | dst PA | len | src_off | 站点/file | 说明 |
|---|---|---|---|---|---|---|
| 0 | `cave_v66` | `0x4_1CA38080` | 308 | 0 | file `0x2080` | 77 条 cave（stock 零区 `0x2080..0x2200` 内，结束 `0x21B4`） |
| 1 | `hook_H` | `0x4_1D3AE2C0` | 4 | 308 | file `0x9782C0` | `dc2c0014`（`b 0x983630`）→ `7027da17`（`b cave`） |

- 窗0 `0x4_10000000..0x4_30000000`；窗1（洞）`0x4_1A000000..0x4_1A002000`；MB_FLAGS=1；2 desc。
- `DESC` = `8080a31c040000003401000000000000 c0e23a1d040000000400000034010000`
- `payload_new.bin`（312B）sha256 前 16 = `99ee38068a0860b3`；`cave_v66.bin`（308B）sha256 前 16 = `79e92d3e07aa1669`；`payload_desc.bin`（32B）sha256 前 16 = `c2b0acce0ea54a05`。
- **站点原字 ◆ 镜像断言**：`file 0x9782C0 = dc2c0014`（= `b #0x1d3b9630`，VA `0x1_1D3B9630`）；
  其后 `0x9782C4/0x9782C8/0x9782CC = 00000000`（3 条 udf ⇒ 存根是 `b` + 3×udf，
  **无 fall-through**）；被尾调用函数 `0x983630` 首条 `={F100001F}`（`cmp x0,#0`），
  其体内 `0x98363C..0x98365C` 五个 `ldrb [x0,#0x8A..+0x8E]` + `strb` 即拷贝源（◆ 逐指令）。
- **cave 选址 ◆**：file `0x2080..0x2200` stock 全零（镜像断言；在 stock 大零区 `0x1B78..0x3168` 内）。
  lead 建议 `0x2080..0x2100`（0x80B=32 条）**放不下**本采样（77 条/308B），故仍**从 0x2080 起**、
  上限 `0x180B`（结束 `0x21B4 < 0x2200`，不碰 v6.4 cave `0x2200..`）；
  与 v6.5 cave `0x2100..0x2200` 部分重叠——仅「同 boot 残留旧包」时冲突，
  `stage_v66.py` 门禁会 abort（零写入），已注明。
- **hook 语义 ◆**：站点头是 `b`（尾调用），cave 尾部**重放 `b 0x983630`** 即恢复控制流
  （不存在"原指令后 b next"——原指令本身就是分支，`0x9782C4` 是 udf）。
  x30 是调用者 `bl` 设的返回地址（G2 链 = `0x89B748`），cave **不写 x30** ⇒ `0x983630` 的 `ret`
  正常回 `0x89B748`；x0/x1 原样；NZCV 保存/恢复；只碰 x9-x14（caller-saved）并在重放前恢复。

---

## 二、cave 行为（77 条，◆ 汇编 + Unicorn 逐条验收 49/49）

```
保存 x9-x14 + NZCV → x9 = 0x1_1A001E80
magic=0xDFDF + count++（stp 一次落盘）→ idx=count&7 → dc civac+dsb（先落盘再 deref）
x0 ring / x1 ring / x30 ring（各 8 槽）
范围检查：(x0>>28)==0x11，否则 geom=0/class=0（不 deref）
geom 打包（仅 0x1_ 指针）：lo=+8E|+8A<<8|+8B<<16|+8C<<24；hi=+8D|+A2<<8|+B0<<16|+A0<<24
class：1=SDM10 / 2=SDM 描述符页 / 0=其它
终 flush 5 条 cache line（0x1E80/0x1EC0/0x1F00/0x1F40/0x1F80）+ 恢复 + 重放 b 0x983630
```

---

## 三、洞布局（PA `0x4_1A000000` + `0x1E80`；写面 `0x1E80..0x1FB0`，全在窗1 内）

| 洞 PA 偏移 | size | 字段 | 说明 |
|---|---|---|---|
| `0x1E80` | 4 | magic | `0xDFDF` |
| `0x1E84` | 4 | count | 0x9782C0 入口执行次数（先 ++ 再取 idx） |
| `0x1E88` | 4 | idx | `count & 7` |
| `0x1E90+idx*8` | 8 | x0 | **drive 描述符指针**（G2 链 = `[ctx+0x1B0]`） |
| `0x1ED0+idx*8` | 8 | x1 | 输出缓冲（G2 链 = `sp+0x7C`） |
| `0x1F10+idx*8` | 8 | x30(LR) | `0x1_1D2D1748` = G2 desc 构建链；其余 = 另 5 个 caller |
| `0x1F50+idx*8` | 4 | geom_lo | `+8E \| +8A<<8 \| +8B<<16 \| +8C<<24` |
| `0x1F54+idx*8` | 4 | geom_hi | `+8D \| +A2<<8 \| +B0<<16 \| +A0<<24`（A2/B0 取 u16 低字节） |
| `0x1F90+idx*4` | 4 | class | `1=x0==SDM10`；`2=x0 落 SDM 描述符页`；`0=其它` |

> **布局与 lead 建议的差异（已注明）**：建议的 `0x1F80(x0)/0x1FC0(x1)` 区只有 `0x80B`（16 qword），
> 放不下 8 组 ×(x0,x1,LR)+几何+分类（本布局需 `0x130B`）⇒ 前推到 `0x1E80`；
> 全在洞窗 `0x4_1A000000..0x4_1A002000` 内（写面 `0x1E80..0x1FB0`）。

---

## 四、判读码（`read_v66.py`）

| 码 | 条件 | 含义 |
|---|---|---|
| **DRIVE_DESC_IS_SDM10** | G2 链（LR=`0x89B748`）样本里 x0 == `0x1_1EAF9F60` | 60p desc 构建消费的就是 SDM10；再看 `GEOM_FIELDS` 判字节是否 h1v3 |
| **OTHER_SDM_SLOT** | G2 链样本命中 SDM 表其它 23 项之一（报 slot/id/file）或落 SDM 描述符页 | `[ctx+0x1B0]` 未指向 SDM10（`T0[46]`≠10 / 回退描述符 id4/slot5 / h1v3 未同 boot 生效） |
| **GEOM_FIELDS** | 每样本 +8E/+A2/+B0/+8A..+8D/+A0 + G2 门结论 + 缺字节表 | `CLEAR_ALL`（+8E=0）/ `CLEAR_ALL_GATE`（A2 或 B0=0 除 0）/ `PASS_DATA` |
| PROBE_NOT_INSTALLED / PROBE_NOT_TRIGGERED | live 门禁 / count=0 | 探针未装或 0x9782C0 本轮 0 次 |

**缺字节表**：以 SDM10 file `0x20C3F60` 为基准，列出与 h1v3 canonical 不同的字段及 file 偏移
（+8A/+8B/+8C/+8D/+8E → `0x20C3FEA..0x20C3FEE`；+A2 → `0x20C4002`；+B0 → `0x20C4010`；
+A0 → `0x20C4000`）。最小 5B 补丁（`deep_g2_desc_source §六 P2`）=
`0x20C3FEE 00→01`、`0x20C4002 00 00→08 00`、`0x20C4010 00 00→0D 00`。

---

## 五、用法

```bash
# 离线（本包已全部跑过）：
.venv-mac/bin/python work/s9port/probe/v66/build_v66.py        # 42 断言 PASS
.venv-mac/bin/python work/s9port/probe/v66/unicorn_test.py     # 49 断言 PASS
.venv-mac/bin/python work/s9port/probe/v66/read_v66.py --self-test   # 30 断言 PASS
.venv-mac/bin/python work/s9port/probe/v66/stage_v66.py --plan-only  # 仅打印计划，零写入

# 上机（服务模式 2370 + EL3 写桩 PASS 后）：
.venv-mac/bin/python work/s9port/probe/v66/stage_v66.py --min --wait-done 120
#  → 装桩 PASS → stage+ARM → 同 boot 正常模式录 60p（FF 1920x1080 59.94p，≥30s）→ 电源周期
.venv-mac/bin/python work/s9port/probe/v66/read_v66.py --label 60p
```

`--min`：cave EXP 假设全零（仅新电源周期首次安装有效），只读 hook 现场填 EXP；不回读 cave。
若 cave 非全零（同 boot 二次 stage / 残留旧包）⇒ abort（零写入）。

---

## 六、离线验收（本包产物）

- `build_v66.py`：**PASS 42 / FAIL 0**（见 `SELFTEST.log`）——
  镜像 sha/站点原字/存根 udf/0x983630 首条+五条 ldrb/G2 链调用点 bl 编码/xref 6 处/
  SDM 表 24 项全落页/SDM10 slot10 id10/stock 字段/h1v3 字段/cave 零区零/77 条 308B ≤0x180/
  尾重放解码/无 x30 写/无 x0x1 写/dc×6 dsb×2/NZCV/栈帧/范围检查/desc 组包/NEW=312 ≤0x400/窗。
- `unicorn_test.py`：**PASS 49 / FAIL 0** —— 主路径（SDM10 stock）、h1v3 字段、id7 槽 class=2、
  非 SDM class=0、非法指针不 deref、ret 回 x30=G2 链、9 次绕环、洞写面、寄存器/SP/NZCV/x30 保持。
- `read_v66.py --self-test`：**PASS 30 / FAIL 0** —— 解码/ring 语义/三种主判/缺字节表/
  只补 +8E 的 `CLEAR_ALL_GATE`/常量/区间分类。

---

## 七、边界（诚实标注）

1. 本包**只读**：不改业务寄存器语义（x0/x1/x30/NZCV/栈均恢复；洞在 DRAM 空洞，staging 不写洞）。
2. 采样是**抽点**：8 组 ring + count 总次数；若 desc 构建每帧多次调用，ring 会被最新 8 次覆盖
   （count 保留总数，可判"有/无"与"最近形态"；不能统计每次调用）。
3. 若 `HAS_G2_SAMPLES=0`（无 LR=0x89B748 样本）⇒ 只能用全部样本旁证，结论会降级并提示。
4. `+0xA0` 是超出 lead 清单的 **1B 额外采样**（用于区分 5B vs 192B 补丁），其余字段严格按 lead 清单。
5. 洞 magic 用 **`0xDFDF`**（lead 指定；与 v6.5 的 `0xDEDE` 区分，避免同 boot 误读旧数据）。
6. 写面只覆盖 `0x1E80..0x1FB0`；读脚本按 `0x130B` 读（`0x1E80..0x1FB0`），洞其余不读。
7. 运行期结论仍须真机只读（本包为离线构建；未连相机，未验证上机）。

---

## 八、文件清单

```
build_v66.py        构建 + 42 条离线断言（镜像直读）
cave_v66.bin        308B / 77 条 cave
payload_new.bin     312B（cave + 4B hook）
payload_desc.bin    2 desc（32B）
build_v66.json      全部常量/布局/对照表/判据（read 与 unicorn 的输入）
stage_v66.py        staging（门禁 + --min + ARM；--plan-only 离线）
read_v66.py         上机判读 + 离线自测
unicorn_test.py     离线行为验收（49 断言）
SELFTEST.log        三套离线验收原始输出
README_v66.md       本文件
```
