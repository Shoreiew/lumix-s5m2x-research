# v6.0 · StatPas 入口 + CE 配置写点 双计数探针（只读计数包）

> 子代理 `build-v60-stascount`，2026-12-10（时间盒 40 min，**纯离线**：只读
> `work/compress_pr_app.bin`（S5M2X V2.7 / MC8223X，36,160,000 B，sha256 `75a4946f…`），
> 未连相机、未碰 USB、未写任何固件字节、未跑 gate）。
> 换算：**file = VA − `0x1_1CA36000`；PA = VA + `0x3_00000000`**。
> 等级：**◆ 指令/字节直读可复核｜◇ 强推断｜○ 未闭环**。

---

## 〇、本包回答什么

**当前最大未知：60p 视频录制时 `Isp_common_StatPas`（file `0xCEEE80`，函数体 `0xCEEE80–0xCF3C1F`）
是否被调用？** 若被调用，顺带看 **CE 配置写点（per-strip `AD1ED0`/`AD2660` 配置块）是否执行**。

做法：2 个 4B hook + 1 个合并 cave（file `0x2600`），cave 只往洞 PA `0x4_1A000000 + 0x1000..0x1200`
写 magic/count/idx/寄存器采样；**不 deref 任何外部指针、不写 NAND、不改任何数据路径**。掉电即失效。

| # | 站点（file / VA） | 原指令（镜像原字 LE） | 语义 |
|---|---|---|---|
| H1 | `0xCEEE80` / `0x1_1D724E80` | `ff0318d1`（`0xD11803FF`） | `sub sp,sp,#0x600`：`Isp_common_StatPas` **函数入口第一条** |
| H2 | `0xCF0380` / `0x1_1D726380` | `e003192a`（`0x2A1903E0`） | `mov w0,w25`：per-strip 循环两分支**汇合后、`bl AD2660`（CE 配置写）前一条** |

两 hook 新字：H1 `e04dcc17`（`b 0x1_1CA38600` = cave1）、H2 `c448cc17`（`b 0x1_1CA38690` = cave2）。

### ★ H2 站点为何从任务参考点 `0xCF035C` 移到 `0xCF0380`（◆ 依据）

任务给的参考点是 `0xCF035C`（deep_desc_format 的 `pas_info[].address_lsi` 读点）。先反汇编
`0xCF0200..0xCF045C` 逐指令确认（原文见 `build_v60.json` → `hooks.ce_write.spec_site`）：

```
0xCF034C  stp x2,x8,[sp,#0xa0]        ; AD1ED0 前保存 pair 索引 x2 / strip 组号 x8
0xCF0350  bl  AD1ED0                  ; CE STAT PAS 每路配置（v=1/v=3 都执行）
0xCF0354  ldp x2,x8,[sp,#0xa0]
0xCF0358  cbz w28, 0xCF03E8           ; ★ w28 = [sp,#0xd8] = (desc+0xC == 1)
                                      ;   0xCEF160 `cmp w22,#1` / 0xCEF17C `cset w26,eq` /
                                      ;   0xCEF184 `str w26,[sp,#0xd8]`（w22=[desc+0xC]=senStripNum）
0xCF035C  add x0,x20,x2,lsl #5        ; ← 任务参考点：**仅 v==1 分支执行**
0xCF0360  ldr x0,[x0,#0x90]           ;   address_lsi（v==1）
...
0xCF03E8  ...                          ; v!=1 分支（h1v3 的 v=3 走这里；0xCF03F4 读 address_lsi）
0xCF037C  add x1,sp,#0x340            ; ★ 两分支汇合
0xCF0380  mov w0,w25                  ; ★ 本包 H2：汇合后、CE 配置写 BL 前一条
0xCF0384  bl  AD2660                  ; ★ CE 配置写调用
```

⇒ 若按参考点 `0xCF035C` 埋桩，**h1v3 的 60p（senStripNum=3）即使 CE 配置执行也永远采样不到**
（假阴性 `CE_WRITE_NOT_RUN`）。故 H2 改埋**两分支共同前导** `0xCF0380`：
`v=1`（30p/单 strip 族）与 `v>1`（h1v3 60p）都执行，紧跟 CE 配置写 `bl AD2660`。
原参考点的原字/上下文仍完整记录在 json 中；若领导坚持参考点，可用同法改常数重建变体
（`H2_FILE/H2_STOCK/H2_NEXT_FILE` + 上下文表，1 分钟）。

> 附带结论（◆）：`0xCF0358` 的 `w28` 不是 2nd-out 使能，而是 **(desc+0xC==1)**；
> 它同时控制 `0xCF02D8`/`0xCF031C` 的 `csel`（v==1 时线偏移/宽度取半）。

---

## 一、包结构（3 desc / NEW=296B ≤ 0x400 / MB_FLAGS=1）

| # | desc | dst PA | len | src_off | 说明 |
|---|---|---|---|---|---|
| 0 | `cave_merged` | `0x4_1CA38600` | 288 | 0 | file `0x2600`（stock 全零区 `0x2600..0x2800`，镜像断言全 0；避开 v5.9 cave `0x2400..0x254C`） |
| 1 | `hook_statpas` | `0x4_1D724E80` | 4 | 288 | file `0xCEEE80` → `b cave1` |
| 2 | `hook_ce_write` | `0x4_1D726380` | 4 | 292 | file `0xCF0380` → `b cave2` |

- 窗0 `0x4_10000000..0x4_30000000`；窗1（洞）`0x4_1A000000..0x4_1A002000`；`MB_FLAGS=1`（代码补丁 → IC IALLUIS）。
- DESC（16B×3，`<QII`）：`0086a31c040000002001000000000000 804e721d040000000400000020010000 8063721d040000000400000024010000`。
- `payload_new.bin` sha256 `c390b10639194a62…`（296B）。

### cave 合并体（288B）

```
cave1 @file 0x2600 / VA 0x1_1CA38600（140B）— H1 StatPas 入口
  adrp x16, 洞页
  mov w11,#0xD1D1 ; str w11,[x16,#0x1000]      ; magic 最先落盘
  ldr/add/str count(0x1004)++ ; and idx=count&7 ; str idx(0x1008)
  0x1040+idx*8 = x0（ctx）；0x1080+idx*8 = x1；0x10C0+idx*8 = x30（LR=调用者）
  dc civac ×4（0x1000..0x10FF）；dsb ish
  sub sp,sp,#0x600                              ; ← 重放站点原指令
  b 0x1_1D724E84                                ; ← 原 next
cave2 @file +0x90 / VA 0x1_1CA38690（144B）— H2 CE 配置写点
  同样式：magic 0xD2D2(0x1100)/count(0x1104)/idx(0x1108)
  0x1140+idx*8 = x30（LR）；0x1180+idx*8 = x8（strip 组号 w25>>2）；
  0x11C0+idx*8 = x20（PAS 描述符 = record+0x1C68）
  dc civac ×4（0x1100..0x11FF）；dsb ish
  mov w0,w25                                    ; ← 重放站点原指令
  b 0x1_1D726384                                ; ← 原 next（bl AD2660）
```

约束落实（构建期静态审计 + Unicorn 验收）：
- **scratch 仅 x11/x12/x13/x16**（∈ x10-x17）；经全函数 3092 条指令扫描，`x11/x12/x13/x16/x17`
  在 `Isp_common_StatPas` 内 **0 次出现** ⇒ cave2 对 H2 现场无破坏面；H1 为函数入口，属 caller-saved。
- **无栈帧**：cave 不写 SP（`sub sp` 是 H1 站点原指令重放，不是 cave 帧）；无 `[sp]` 访问（审计断言）。
- **magic/count 先落盘**，随后 `dc civac` + `dsb ish`（审计断言顺序）。
- **deref 前范围检查**：cave 不用 x0/x1/x20 做任何 deref；全部 ldr/str 基址 ∈ {x16(洞页 adrp), x13(=x16+常量)}，
  且 idx 已 `&7` ⇒ 偏移恒在洞窗 `0x1000..0x11FF`（构建期断言，无外部指针可越界）。
- 尾 `b` 目标由构建期 capstone 审计复核（H1→`0x1_1D724E84`，H2→`0x1_1D726384`）。

---

## 二、洞布局（PA `0x4_1A000000`，读窗 `0x1000..0x1200`）

| 区 | 偏移 | 宽度 | 写入者 | 含义 |
|---|---|---|---|---|
| H1 | `0x1000` | u32 | cave1 | **magic=`0xD1D1`** |
| H1 | `0x1004` | u32 | cave1 | **count++**（StatPas 被调用次数） |
| H1 | `0x1008` | u32 | cave1 | idx = count & 7 |
| H1 | `0x1040+idx*8` | 8×u64 | cave1 | x0[8]（ctx） |
| H1 | `0x1080+idx*8` | 8×u64 | cave1 | x1[8] |
| H1 | `0x10C0+idx*8` | 8×u64 | cave1 | x30[8]（LR = 调用者返回地址；期望 `0x1_1DD0110`） |
| H2 | `0x1100` | u32 | cave2 | **magic=`0xD2D2`** |
| H2 | `0x1104` | u32 | cave2 | **count++**（CE 配置写点执行次数，逐 strip） |
| H2 | `0x1108` | u32 | cave2 | idx = count & 7 |
| H2 | `0x1140+idx*8` | 8×u64 | cave2 | x30[8]（LR） |
| H2 | `0x1180+idx*8` | 8×u64 | cave2 | x8[8]（strip 组号 = w25>>2） |
| H2 | `0x11C0+idx*8` | 8×u64 | cave2 | x20[8]（PAS 描述符指针 = record+0x1C68） |

计数语义：第 k 次执行写槽 `k&7`（**先 ++ 再取 idx**，首次写槽 1；9 次覆盖 8 槽）。
洞 `0x1000..0x1200` 之外本包不写（Unicorn 逐字节验收）。

---

## 三、判读（read_v60.py）

四个标签（同时输出 `statpas_called` / `ce_write_ran` / `h1_count` / `h2_count`）：

| verdict | 条件 | 结论 |
|---|---|---|
| **STATPAS_NOT_CALLED** | H1 magic≠`0xD1D1` 或 count=0 | 60p 录制全程 **`Isp_common_StatPas` 未被调用**（H1 在函数入口，早于所有门）⇒ "CE 没配"是"根本没触发"，不是"配了没生效" |
| **STATPAS_CALLED + CE_WRITE_NOT_RUN** | H1 count>0 且 H2 count=0 | 被调用但**未进 per-strip CE 配置块** ⇒ 入口 4 使能门（`begin_in+0xC98/CA4`）/desc busy（`desc+0x114`）/NULL 门之一早退；CE 一个寄存器都没配 |
| **STATPAS_CALLED + CE_WRITE_RAN** | H1 count>0 且 H2 count>0 | 过门并执行 CE 配置写（AD1ED0/AD2660）；此后"PD 环仍空"的根因在更下游（`address_lsi`/CE 硬件/DMA），不是"没配" |
| 异常 | H2 count>0 但 H1 count=0 | H1 hook 未装/未生效（同一 cave 包不应发生）⇒ 先查 stage/DONE |

辅助判据：
- H1 `x30` 采样应**全等于 `0x1_1DD0110`**（`0xDD010C bl 0xCEEE80` 的返回地址）⇒ 确认调用来自
  提交/分派链（`0xD3B080→…→0xFFD8C0→0xDC9F00→0xDD010C`）；若不同，read 会打印"另有调用者"。
- H1 `x0` = ctx（模拟器实测量级 `0x1_17CDA6F8`，多实例轮换）。
- H2 `x20` = PAS 描述符指针（`record+0x1C68`，应为 `0x1_…` app 区 VA；0/NULL 才异常——本 cave 不 deref）。
- H2 `x8` = strip 组号、`x30` = `AD1ED0` 返回后的现场（采样用，非权威）。

---

## 四、上机顺序（必须按此顺序）

```
1) 装桩 PASS：服务模式 04DA:2370，EL3 写桩 PASS（先跑 harness/自检，见 SOP）
2) stage + ARM：
     .venv-mac/bin/python work/s9port/probe/v60/stage_v60.py
   门禁：cave ∈ {stock 全零, 本包}；hook_statpas ∈ {stock 08d183d2, 本包 b}；
         hook_ce_write ∈ {stock e003192a, 本包 b}；洞预检干净（无本包旧 magic）；
         EXP=live；回读 NEW/EXP/DESC 全 OK → MB_REQ=0xA5A55A5A（ARMED）
3) 同一 boot 内触发一次：按一次快门 / 录 10s 落卡（SMC → 写桩执行补丁）
4) 读 DONE：DONE=0x5A5AA5A5 且 STATUS=0、APPLIED=3、SKIPPED=0
     （stage_v60.py --wait-done 120 可代劳；STATUS≠0/APPLIED≠3 ⇒ 先排错，勿进下一步）
5) 电源周期（正常关机→开）→ 正常模式录 60p 30s（本包只读计数，不影响录制）
6) 电源周期 → 服务模式 → 读洞：
     .venv-mac/bin/python work/s9port/probe/v60/read_v60.py
     （可选 --raw --label 60p1；结果落 read_v60_60p1.json）
```

⚠ 本包计数是 **DRAM 洞**：与 v5.4–v5.9 同一惯例，**电源周期（不拔电池）后仍可读**；
拔电池会清 DRAM（历史结论，本包不改变）。
⚠ 若 stage 前发现洞已有本包 magic（同一 boot 二次 stage），脚本默认 abort，请先电源周期。

回滚：本包全部是易失 DRAM 补丁，**电源周期即回滚**；不改 UPD/NAND/EEPROM。若触发后异常黑屏/挂死，
按项目红线（拔电池前先读 DONE、不要 PLAY+半快门）处置。

---

## 五、构建 / 离线验证

```bash
.venv-mac/bin/python work/s9port/probe/v60/build_v60.py        # 重建 cave/desc/json（断言镜像原字）
.venv-mac/bin/python work/s9port/probe/v60/unicorn_test.py     # 离线行为验收（PASS 48 / FAIL 0）
.venv-mac/bin/python work/s9port/probe/v60/stage_v60.py --plan-only   # staging 计划（零写入）
.venv-mac/bin/python work/s9port/probe/v60/read_v60.py --self-test    # 判读器自测（PASS 11 / FAIL 0）
```

本次离线验收结果：
- `build_v60.py`：PASS（站点 19 条镜像原字断言 + stock 零区断言 + 16 项 capstone 审计）。
- `unicorn_test.py`：**PASS 48 / FAIL 0**（包级 23 + H1 11 + H2 10 + 集成 4；含 9 次轮转、坏指针不 fault、两 cave 互不污染）。
- `stage_v60.py --plan-only`：PASS（3 desc / NEW=296B / DESC 回读 hex 一致）。
- `read_v60.py --self-test`：**PASS 11 / FAIL 0**（4 标签全覆盖 + 异常/inconsistent + LR 交叉核对）。

文件 sha256：

| 文件 | sha256 |
|---|---|
| `build_v60.py` | `030b542fe6d9508c…` |
| `build_v60.json` | `922c286714a6faf1…` |
| `cave_merged.bin` | `68de7f9ae94fea5a…` |
| `unicorn_test.py` | `d445378b5368acae…` |
| `stage_v60.py` | `26a281492447a243…` |
| `read_v60.py` | `dd0350c4b6ff79e0…` |
| `payload_new.bin` | `c390b10639194a62…` |
| `payload_desc.bin` | `1b25e71d711677bf…` |

---

## 六、边界与下一步

- **本包只计数，不带任何写数据/配置动作**；H1/H2 都是 4B hook + 合并 cave，3 desc、NEW=296B，远低于引擎上限。
- **H2 站点是"CE 配置写块执行"的计数**，不等于 CE 硬件真的产数；若 `CE_WRITE_RAN` 仍无 PD 数据，
  下一包应采样 `[stats_ctx+0x368]`（=record+0x1C68）的 `+0x0C`（senStripNum）/`+0x90`（address_lsi）
  以及 `begin_in+0xC98/CA4` 实际值（本包未覆盖，避免把站点做成写动作）。
- **若 H1=0**：最大未知直接落地为"60p 不调用 StatPas"；下一问转向调用者（`0xDD010C` 所在统计线程
  是否收到 60p 请求 / `0xFFD350` 投递链）。本包 H1 的 x30=0 也可反过来验证 hook 生效面（stage 回读）。
- **若 STATPAS_CALLED + CE_WRITE_NOT_RUN**：本包无法区分 4 个入口门哪一个失败 ⇒ v6.1 建议在
  `0xCEEFE8/0xCEEFF4` 后、`0xCEF004` 前各加 1 个只读 cave（desc 数预算仍够：8-3=5）。
- 时间盒内未做：真机（禁）、模拟器（本任务纯离线）、S9 对照（格式同构已有 deep_desc_format ◆）。
