# v6.2 · 三时序记录对照探针（fill-post / begin-pre / v6.1 End）

> 子代理 `build-v62-triptych`，2026-12-10（**纯离线**：只读 `work/compress_pr_app.bin`
> （S5M2X V2.7 / MC8223X，36,160,000 B，sha256 `75a4946f…`）；未连相机、未碰 USB/写桩、
> 未写任何固件字节）。换算：**file = VA − `0x1_1CA36000`；PA = VA + `0x3_00000000`**。
> 等级：**◆ 指令/字节直读可复核｜◇ 强推断｜○ 未闭环**。

---

## 〇、本包回答什么

同一轮录制里，`record+0x1C68/+0x1C6C`（PAS 描述符 + 门）在三时刻的关系：

| 时刻 | hook | 站点 | 采什么 |
|---|---|---|---|
| **① fill 描述符 memcpy 完成后** | H8 | file `0xD4BCD0` | `x22`=目标记录；`u32[+0x1C68]`、`u32[+0x1C6C]`（门）、`u32[+0xC98]` |
| **② Begin memset 之前** | H9 | file `0xD3B514` | `x23`=Begin record；`u32[+0x1C6C]`、`u32[+0xC98]` |
| **③ End 时刻**（复用已安装 v6.1 H6） | H6 | file `0xD40758` | `x24`=End record；`u32[+0x1C68]`、`u32[+0x1C6C]`、`u32[+0xC98]` |

`read_v62.py` 自动裁决：`WIPE_CONFIRMED` / `DIFFERENT_RECORDS` / `FILL_NOT_RUN` /
`END_NOT_SEEN` / `BEGIN_NOT_RUN` / `FILL_GATE_NOT_OPEN` / `BEGIN_GATE_CLOSED` /
`WIPE_NOT_CONFIRMED`（判据见 §四）。

---

## 一、两个新站点（原字节全部从镜像断言 ◆）

| hook | 站点（file / VA / PA） | 原指令（镜像原字 LE） | 语义 / 依据 |
|---|---|---|---|
| **H8** fill-post | `0xD4BCD0` / `0x1_1D776CD0` / `0x4_1D776CD0` | `014084d2`（`0xD2844001`） | `mov x1,#0x2200`：写者 `0xD4BB90` 内 **`bl memcpy(record+0x1C68, msg, 0x120)`（`0xD4BCCC`）返回后第一条**；上游 `0xD4BCAC mov w0,#0x22B8` / `0xD4BCB4 ldr x22,[x2,#0xF8]` / `0xD4BCB8 umaddl x22,w1,w0,x22`（S9 同构：`0xD6B740`，`deep_s9_descriptor` ◆） |
| **H9** begin-pre | `0xD3B514` / `0x1_1D771514` / `0x4_1D771514` | `e00317aa`（`0xAA1703E0`） | `mov x0,x23`：`0xD3B080` BeginCapturingFrame 内 **`0xD3B518 bl memset(record,0,0x22B8)` 之前一条**；`x23`=record；随后 `0xD3B528 memcpy(record,plan,0xD20)` 只覆盖 `+0..+0xD1F`，**`+0x1C68/+0x1C6C` 在其外**（`deep_record_fill` ◆） |

站点上下文（构建期逐字断言，json `sites_ctx`）：
- H8：`0xD4BCAC–0xD4BCD8` 共 12 字（记录大小 `0x22B8`/池全局指针 `u64[0x1_1D7820F8]`/`umaddl`/
  `memcpy` 参数/重放后 `add x1,x22,x1`/`str x21,[x22,#0x2178]`）。
- H9：`0xD3B4EC–0xD3B528` 共 9 字（`mov x2,#0x22b8`/`mov w1,#0`/`mov x0,x23`/
  `bl memset(veneer 0x1CA3625C)`/Begin `memcpy 0xD20` 参数）。

两站点均为**非 PC 相对指令** ⇒ cave 末尾逐字重放原指令后 `b` 原 next（无需重编码）。

---

## 二、包结构（3 desc / NEW=264B ≤ 0x400 / FLAGS=1 / 1 个合并 cave desc）

| # | desc | dst PA | len | src_off | 说明 |
|---|---|---|---|---|---|
| 0 | `cave_v62` | `0x4_1CA38E00` | 256 | 0 | file `0x2E00`（**stock 全零** 0x2E00..0x2FF0 断言）；H8@0（132B）+ H9@132（124B） |
| 1 | `hook_h8` | `0x4_1D776CD0` | 4 | 256 | `0xD4BCD0`：`014084d2` → `4cdcca17`（`b 0x1_1CA38E00`） |
| 2 | `hook_h9` | `0x4_1D771514` | 4 | 260 | `0xD3B514`：`e00317aa` → `5c1ecb17`（`b 0x1_1CA38E84`） |

- 窗0 `0x4_10000000..0x4_30000000`；窗1（洞）`0x4_1A000000..0x4_1A002000`；`MB_FLAGS=1`。
- `DESC`（`<QII`×3）=`008ea31c04000000 00010000 00000000 d01c781d04000000 04000000 00010000 1415771d04000000 04000000 04010000`。
- `cave_v62.bin` sha256 = `5a70ce6ae5d9cd3e…`；`payload_new.bin` sha256 = `dbcaccbe4689ea4f…`。

### 合并 cave 两段（256B，capstone 静态审计）

```
H8 @0x1_1CA38E00（132B，33 insn）— fill memcpy 之后
  adrp x16,洞页 / x14=洞+0x1800 / magic 0xD8D8 / count++ / idx=count&7
  dc civac(x14) + dsb ish                       ← magic/count 先落盘
  0x1840+idx*8 = x22（目标记录，先落盘、非 deref）
  守卫：(x22>>32)&0xF == 1（app VA 0x1_xxxxxxxx 模式）后 b.ne 跳过 deref
  0x1880+idx*4 = u32[x22+0x1C68] / 0x18A0 = u32[x22+0x1C6C] / 0x18C0 = u32[x22+0xC98]
  flush 0x1800/0x1840/0x1880/0x18C0 四行（dc×4 循环）+ dsb
  重放 mov x1,#0x2200 → b 0x1_1D776CD4
H9 @0x1_1CA38E84（124B，31 insn）— Begin memset 之前
  adrp x16,洞页 / x14=洞+0x1900 / magic 0xD9D9 / count++ / idx
  dc civac + dsb
  0x1940+idx*8 = x23（Begin record，先落盘、非 deref）
  守卫：(x23>>32)&0xF == 1 后跳过 deref
  0x1980+idx*4 = u32[x23+0x1C6C] / 0x19A0 = u32[x23+0xC98]
  flush 0x1900/0x1940/0x1980 三行 + dsb
  重放 mov x0,x23 → b 0x1_1D771518
```

约束落实：scratch 仅 x10-x17；**无栈帧、无 `[sp]` 访问**（静态审计断言）；magic/count 先落盘
（首个 `dc civac` 在首个采样 `str` 之前）；deref 全部在守卫之后；写面只在本 hook 的 0x100 区；
寄存器写面白名单（重放语义 `x1`/`x0` 除外）。json `audit.H8/H9` 有逐项记录。

---

## 三、洞布局（PA `0x4_1A000000`；读窗 0x1500..0x1A00）

### 本包写（H8 0x1800 / H9 0x1900，各 8 深，槽 = count & 7）

| 区 | 字段 | 宽度 | 写入者 | 含义 |
|---|---|---|---|---|
| `0x1800` | magic=`0xD8D8` / count / idx | u32×3 | H8 | fill-post 命中次数；`0x1840+idx*8`=x22 |
| `0x1880` | `u32[x22+0x1C68]` | u32×8 | H8 | fill memcpy 后的描述符首字 |
| `0x18A0` | `u32[x22+0x1C6C]` | u32×8 | H8 | **fill 写的门**（=msg+4，实测如 `0x204502xx`） |
| `0x18C0` | `u32[x22+0xC98]` | u32×8 | H8 | pas[0].output_enable 交叉核对 |
| `0x1900` | magic=`0xD9D9` / count / idx | u32×3 | H9 | begin-pre 命中次数；`0x1940+idx*8`=x23 |
| `0x1980` | `u32[x23+0x1C6C]` | u32×8 | H9 | **memset 前门值**（非 0 ⇒ fill 先写过） |
| `0x19A0` | `u32[x23+0xC98]` | u32×8 | H9 | pas[0] 交叉核对 |

### 复用已安装 v6.1 H6（End，只读；本包不重装 H6 hook）

| 区 | 字段 | 宽度 | 含义 |
|---|---|---|---|
| `0x1500` | magic=`0xD6D6` / count / idx | u32×3 | End 采样次数（v6.1 写） |
| `0x1510` | `x24` = End record | u64×8 | **End 消费的记录** |
| `0x1550` | `u32[x24+0x1C68]` | u32×8 | End 看到的描述符首字 |
| `0x1570` | `u32[x24+0x1C6C]` | u32×8 | **End 门**（0 ⇒ `param+0x90=NULL`） |
| `0x1590` | `u32[x24+0xC98]` | u32×8 | pas[0] 交叉核对 |

计数语义：**先 ++ 再取槽**（第 k 次写槽 `k&7`，首次写槽 1；>8 次只留最近 8 次）。
⚠ 洞在 DRAM：**电源周期（不拔电池）后仍可读**，拔电池会清。H6 是 v6.1 安装的旧洞，
若本次未重装 v6.1/H6 且洞无数据 ⇒ 判 `END_NOT_SEEN`（read 打印 live 门禁可区分"没装"与"没触发"）。

---

## 四、判读（read_v62.py）

门定义：**gate = u32[record+0x1C6C]；gate_open ⇔ gate != 0**（fill 写 `msg+4`，实测非字面 1）。

| verdict | 条件（互斥，按序） |
|---|---|
| `FILL_NOT_RUN` | H8 magic/count 无效 ⇒ fill 写者 memcpy 后站点未执行 |
| `END_NOT_SEEN` | H8 有数据但 H6 End 无数据 ⇒ 无 End 对照（v6.1 H6 未装/未触发） |
| `BEGIN_NOT_RUN` | H9 未命中 ⇒ 无法判 WIPE（仍打印 fill/End 记录交集） |
| `DIFFERENT_RECORDS` | `(H8 rec 集 ∪ H9 rec 集) ∩ H6 End rec 集 == ∅` ⇒ **fill/begin 写到别的记录** |
| `WIPE_CONFIRMED` | ∃R：H8 门 !=0、H9 同记录门 !=0、H6 同记录门 ==0 ⇒ **同记录、memset 前仍在、随后被 memset 清掉** |
| `FILL_GATE_NOT_OPEN` | 记录有交集但 H8 门全 0（memcpy 内容/门异常） |
| `BEGIN_GATE_CLOSED` | H8 门开、同记录 H9 门全 0（fill 在 Begin 之后/时序错开） |
| `WIPE_NOT_CONFIRMED` | 其余（典型 End 门仍非 0 ⇒ 本轮描述符存活到 End） |

输出：三段**全部原始样本**（槽号/record/u32 三数组）、magic/count/覆盖槽、记录集合与交集、
每记录 fill/begin/End 三门值、裁决 + 下一步；`--raw` 打印三段原始 hex；`--label X` 落
`read_v62_X.json`（fields + raw + gate + judge）。
live 门禁：cave_v62 256B == 本包；H8/H9 hook ∈ {stock, 本包 b}；H6 hook ∈ {stock, v6.1 b}
（v6.1 json 存在时）；v6.2 hook 未装返回码 2。

---

## 五、上机顺序（必须按此顺序）

```
1) 装桩 PASS：服务模式 04DA:2370，EL3 写桩 PASS（先跑 harness/自检，见 SOP）
2) 默认：.venv-mac/bin/python work/s9port/probe/v62/stage_v62.py --wait-done 120
   门禁：cave_v62 ∈ {stock 全零, 本包}；H8/H9 hook ∈ {stock, 本包 b}；
         洞 0x1800/0x1900 无本包旧 magic；EXP=live；回读 NEW/EXP/DESC 一致 → ARM
   USB 不稳：加 --min（cave EXP=全零、只读 2 个 hook 现场即 ARM，不回读）
3) 同一 boot 内触发一次拍照 / 录 10s 落卡（SMC 写桩执行；DONE=0x5A5AA5A5，APPLIED=3）
4) 读 DONE/STATUS/APPLIED/SKIPPED
5) 电源周期 → 正常模式录 60p ≥30s（普通视频路径；本包只读采样）
6) 电源周期 → 回服务模式 → read_v62.py（可 --label 60p --raw）
```

⚠ 回滚：全部是易失 DRAM 补丁，**电源周期即回滚**；不改 UPD/NAND/EEPROM。
⚠ 若 v6.1 H6 未在本 boot 装过，read 会判 `END_NOT_SEEN`：需先按 v6.1 流程装 H6
（本包 cave 区 0x2E00 与 v6.1 cave 0x2600..0x2E00 不重叠，可共存；但 H6 hook 需在
同 boot 内与 v6.2 一起 stage）。

---

## 六、构建 / 离线验证（`SELFTEST.log` 有原始输出）

```bash
.venv-mac/bin/python work/s9port/probe/v62/build_v62.py        # 重建 cave/desc/json（断言镜像原字）
.venv-mac/bin/python work/s9port/probe/v62/unicorn_test.py     # 离线行为验收 PASS 58 / FAIL 0
.venv-mac/bin/python work/s9port/probe/v62/stage_v62.py --plan-only   # staging 计划（零写入）
.venv-mac/bin/python work/s9port/probe/v62/read_v62.py --self-test    # 判读器自测 PASS 13 / FAIL 0
```

- `build_v62.py`：PASS（2 站点原字 + 21 条站点上下文 + 两 hook next 字断言 + stock 全零区
  0x2E00..0x2FF0 断言 + v6.1 H6 洞 json 交叉核对 + 2 cave capstone 静态审计）。
- `unicorn_test.py`：**PASS 58 / FAIL 0**（包级 24 + H8 正常/守卫 + H9 正常/守卫 +
  9 次槽轮转 + 集成；含寄存器保持、只读指针、写面隔离、坏指针不 fault、H6 区不被写）。
- `stage_v62.py --plan-only`：PASS（3 desc / NEW=264B / DESC hex / 两窗 / FLAGS=1）。
- `read_v62.py --self-test`：**PASS 13 / FAIL 0**（8 种 verdict + 交集/统计/槽/字段/json 布局）。

本轮离线产物 sha256（前 16 位）：

| 文件 | sha256 |
|---|---|
| `build_v62.py` | `efcd7952c5c14256…` |
| `build_v62.json` | `f8dee1477e7c1f14…` |
| `cave_v62.bin` | `5a70ce6ae5d9cd3e…`（256B） |
| `payload_new.bin` | `dbcaccbe4689ea4f…`（264B） |
| `payload_desc.bin` | `f930efd0d9945dd9…`（48B） |
| `unicorn_test.py` | `cdfcffa7dda40439…` |
| `stage_v62.py` | `c7ffb59d106e95a6…` |
| `read_v62.py` | `6a6926142f183258…` |
| `SELFTEST.log` | `c1b9cc056c09d3e1…` |

---

## 七、边界与下一步

- 本包**只读采样，不带任何写数据/配置动作**；3 desc + 合并 cave，NEW=264B，远低于引擎上限。
- 裁决依赖 v6.1 H6 End 洞：**H6 必须与 v6.2 同 boot 安装/触发**，否则 `END_NOT_SEEN`；
  v6.1 H6 cave 在 file 0x2800，本包 cave 在 0x2E00，两者不冲突、可同 boot 共存。
- `WIPE_CONFIRMED` 后的解法方向（不属本包执行范围）：在 Begin `0xD3B51C memcpy(record,plan,0xD20)`
  之后重填 `record+0x1C68/+0x1C6C`（v5.9 曾用 End 前重填；本轮若确认 wipe 则同理改 Begin 后），
  或让 fill 针对 Begin 之后的新记录；**上真机前仍须过六道门（观测/单变量/回滚）**。
- `DIFFERENT_RECORDS` 后的方向：用 H8 的 x22 与池全局指针反推 w1 槽号，与 End 的 cmd2 池
  5 槽身份对比，查 fill 请求为何路由到别的池/槽。
- 时间盒内未做：真机（禁）、模拟器（本任务纯离线）、S9 实测（同构静态结论已有）。
