# v5.9 · End 前重填 PAS 描述符（route B）

> 子代理 `build-v59-refill`，2026-12-10 16:47–17:4x（时间盒 55 min），**纯离线**：
> 只读 `work/compress_pr_app.bin`（S5M2X V2.7 / MC8223X，36,160,000B，sha256 `75a4946f…`，
> VA 基址 `0x1_1CA36000` / PA 基址 `0x4_1CA36000`）与 v5.4–v5.8 上游包；**未连相机、未碰 USB、未跑 gate**。
> 换算：**file = VA − `0x1_1CA36000`**；PA = VA + `0x3_00000000`。
> 等级：**◆ 指令/字节直读可复核｜◇ 多源自洽推断｜○ 未闭环**。

## 〇、目标与实测依据（◆ 537 §17）

v5.7/v5.5 同轮实测：fill 函数（thunk file `0x8CB1B0` → 写者 `0xD4BB90`）在 60p 录制中执行 119 次，
`memcpy(x22+0x1C68, msg, 0x120)` 确实写进 **cmd2 池记录**（x22 ∈ 池 `0x1_17B74xxx`，池全局 `0x1_17B67338`），
写后 `u32[+0x1C68]=11..14`、`u32[+0x1C6C]=msg+4`（非 0）；但 End 侧（file `0xD40758`：
`mov x9,#0x1c68; add x0,x24,x9; ldr w2,[x24,#0x1c6c]; cmp; csel; str x0,[x1,#0x90]`）
采样 `+0x1C6C` 恒 0 ⇒ 描述符在 fill 之后、End 之前被 **Begin `memset(record,0,0x22B8)`**
（file `0xD3B518`）清掉。

**本包（v5.9，route B）**：fill 时把 msg 指针存全局槽；End 读取描述符前，若门 `+0x1C6C==0`
且 msg 有效，则 `memcpy(record+0x1C68, msg, 0x120)` 重填 ⇒ End 的 `csel` 输出非 NULL
⇒ `param+0x90` 有描述符 ⇒ StatPas/CE 配置链有输入。

```
fill thunk 0x8CB1B0 ──b──▶ cave_fill(file 0x1B80) ──存 x0(msg)──▶ 写者 0xD4BB90(原样)
                                                    全局槽 VA 0x1_1A000F00
End  0xD40758 ──b──▶ cave_end(file 0x2400) ──读槽/守卫/memcpy(0x120B)──▶ 0xD4075C(原 next)
```

## 一、3 个 desc（fill hook 不动，只换 cave 内容）

| # | 段 | file | dst PA | 长度 | src_off | EXP 门禁（EXP=live） |
|---|---|---|---|---|---|---|
| 0 | cave_fill | `0x1B80` | `0x4_1CA37B80` | **36B / 9 insn** | 0 | live ∈ {stock 全零, v5.6 cave_fill 首段, 本包} |
| 1 | cave_end | `0x2400` | `0x4_1CA38400` | **332B / 83 insn** | 36 | live ∈ {stock 全零, 本包} |
| 2 | hook_end | `0xD40758` | `0x4_1D776758` | 4B | 368 | live ∈ {stock `098d83d2`, v5.5 b `ce05cb17`, 本包 `2a07cb17`} |

- **NEW = 372B ≤ 0x400**；NDESC = 3 ≤ 8；`MB_FLAGS=1`；窗0 `0x4_10000000..0x4_30000000`；
  窗1 = 洞 `0x4_1A000000..0x4_1A001000`；回读 NEW/EXP/DESC 一致后才 ARM。
- **fill hook（file `0x8CB1B0`，v5.6 b → `0x1_1CA37B80`）不在本包内**：stage 脚本把它当
  **依赖门**（live 必须 == v5.6 b `74dadc17`，否则 abort 并提示先补 v5.6）。
- cave_fill 换掉 v5.6 fill cave 的首 36B 内容（旧 cave 180B 的尾部字节保留但不可达）。

### 1.1 地址表（全部由 file 偏移计算）

| 对象 | file | VA | PA |
|---|---|---|---|
| cave_fill（v5.6 原位） | `0x1B80` | `0x1_1CA37B80` | `0x4_1CA37B80` |
| cave_end（stock 零区） | `0x2400` | `0x1_1CA38400` | `0x4_1CA38400` |
| hook_end（End 站点） | `0xD40758` | `0x1_1D776758` | `0x4_1D776758` |
| fill hook（依赖，不动） | `0x8CB1B0` | `0x1_1D3011B0` | `0x4_1D3011B0` |
| 写者入口（cave_fill 尾 b） | `0xD4BB90` | `0x1_1D781B90` | — |
| memcpy veneer（写者 `0xD4BCCC` 同一目标） | `0x10A4` | `0x1_1CA370A4` | — |
| 洞 / msg 全局槽 | — | `0x1_1A000000` / `+0xF00` | `0x4_1A000000` / `+0xF00` |

## 二、cave 设计与约束（◆ capstone 逐指令审计）

### 2.1 cave_fill（36B，file `0x1B80`；入口 = fill thunk）

```
adrp x10, 洞页
str  x0, [x10, #0xF00]      ; msg 全局槽（无条件）
ldr  w11,[x10, #0xF14]
add  w11,w11,#1
str  w11,[x10, #0xF14]      ; fill_count++（辅助判读 fill 本 boot 是否跑过）
add  x11,x10,#0xF00
dc   civac, x11
dsb  ish                    ; 槽落 PoC（电源周期后 host 仍可读）
b    0x1_1D781B90           ; 尾 b 原写者（x0/x1/x2/x30 原样）
```

- 只动 `x10/x11`（caller-saved scratch）；**不动 SP、不碰 x0-x9/x12-x30**；
- 原 thunk 是 `b #0xD4BB90` 尾调用，cave 尾 b 保持同一语义（`0x8CB1B4` 是 `udf`，无 next 可重放）；
- 预置条件（stage 依赖门）：fill hook 已是 v5.6 `b 0x1_1CA37B80`。

### 2.2 cave_end（332B，file `0x2400`）

| 阶段 | 内容 |
|---|---|
| 0 | `stp x0,x1,[sp,#-0xA0]!` 等 9 对保存 **x0-x8 / x10-x18** + `str x30,[sp,#0x90]` + `mrs x9,nzcv; str x9,[sp,#0x98]`（帧 0xA0，SP 16B 对齐） |
| 1 | magic=`0xC9C9`(0xF08)、count++(0xF0C)、idx=count&7(0xF10) **最先落盘** + `dc civac`+`dsb ish` |
| 2 | 无条件样本：`x24`(0xF40+idx*8)、flag=0(0xF20+idx*4)、msg_used(0xFC0+idx*8) |
| 3 | 守卫① `(msg>>28)==0x11`；守卫② `(x24>>28)==0x11`；守卫③ `u32[msg+4]!=0` —— **全部 deref 在守卫后** |
| 4 | 门：`u32[x24+0x1C6C]` → gate_before(0xF80+idx*4)；`cbnz` 非 0 则跳过重填（描述符已在） |
| 5 | `x0=x24+0x1C68; x1=msg; x2=0x120; bl 0x1_1CA370A4`（与 stock 写者 `0xD4BCCC` 同一 memcpy veneer） |
| 6 | bl 后 scratch 全变 ⇒ 重新 `adrp` + 重载 idx；flag=1(0xF20)、gate_after(0xFA0)=`u32[x24+0x1C6C]` |
| 7 | flush 洞 0xF00..0xFFF 4 行 ×`dc civac` + `dsb ish` |
| 8 | 恢复 19 寄存器 + NZCV（`msr nzcv,x9`）→ `mov x9,#0x1c68`（原指令语义）→ `b 0x1_1D77675C`（原 next） |

- 保存面 = memcpy 会破坏的全部（x0-x18/x30/NZCV）；**x19-x29 由 ABI 保证 memcpy 不破坏，不保存**；
- `x24` 只读不写（memcpy callee-saved，不保存）；`x9` 入口值不需要（stock 在站点就写 x9），
  故 `x9` 仅作 NZCV 中转，末尾按原语义置 `0x1C68`；
- 尾 b 不动 `x30`；返回点 `0xD4075C add`/`0xD40760 ldr` 不读标志，`0xD40764 cmp` 重设后才 `csel`，
  恢复 NZCV 属保守正确性；
- 边界（○）：守卫只判 `>>28==0x11`（与任务规格一致），若 msg/x24 落在 0x11xx 但未映射页仍会 fault；
  运行期 msg=`0x1_16EA62D8`、x24=池记录（`0x1_17B74xxx`）均实测有效。

## 三、洞字段布局（VA `0x1_1A000000` / PA `0x4_1A000000`；本包只写 `0xF00..0xFFF`）

```
0xF00  u64  msg              ← cave_fill（全局槽）
0xF08  u32  magic=0xC9C9     ← cave_end
0xF0C  u32  count            ← cave_end（idx=count&7，先 ++ 再取 ⇒ 首次写组 1）
0xF10  u32  idx              ← cave_end
0xF14  u32  fill_count       ← cave_fill
0xF20+idx*4 u32 flags[8]     ← cave_end（bit0 = 本样本执行了 memcpy）
0xF40+idx*8 u64 rec[8]       ← cave_end（x24）
0xF80+idx*4 u32 gate_before[8] = u32[x24+0x1C6C]（重填前）
0xFA0+idx*4 u32 gate_after[8]  = u32[x24+0x1C6C]（重填后）
0xFC0+idx*8 u64 msg_used[8]  ← cave_end
```

- 与历史洞不重叠：v5.4 `0x100..0x260`、v5.5 `0x300..0x440`、v5.6 `0x500..0x83F`、
  v5.7 `0x900..`、v5.8 `0xA00..0xE7F`；本包 `0xF00..0xFFF` 首次使用。
- **不清洞**：stage 只读打印 `0xF00` 现状；read 以 magic=`0xC9C9` 认包、槽按 `count&7` 覆盖
  （count≥8 时 8 组全被本 cave 重写）。

## 四、Unicorn 离线验证（**PASS 67 / FAIL 0**）

`.venv-mac/bin/python work/s9port/probe/v59/unicorn_test.py` → **PASS 67 / FAIL 0**
（包级 25 + cave_fill 11 + cave_end 有效现场 18 + 各门/异常 6 + 集成/隔离 7）：
- 包级：3 desc ≤8 / NEW=372B ≤0x400 / FLAGS=1 / 两窗口 / desc 顺序与 src_off /
  PA=VA+0x3_00000000 / cave_fill 落 v5.6 原位 / cave_end 落 stock 零区 / 镜像 sha 与站点原字 /
  hook 新 b 目标 / fill hook 依赖 / 两 cave 尾 b / cave_end 尾两条语义重放 / adrp·栈帧·dc·dsb 审计；
- cave_fill：PC→写者、msg 槽、fill_count、x0/x1/x2/x30/SP 保持、只写 0xF00+0xF14、
  无效 msg 不 fault、连跑 9 次计数；
- cave_end 有效：**PC→原 next、memcpy 恰 1 次且参数=(rec+0x1C68,msg,0x120)、
  record+0x1C68 逐字节=msg[0:0x120]、+0x1C6C=msg+4 非 0**、其余 record 字节不变、
  x0-x8/x10-x18/x30 全保持、x19-x23/x25-x29 不动、NZCV 5 组抽样保持、x9=0x1C68、SP 复原、
  洞 9 字段全部正确；
- 各门：门已非 0 不重填 / msg+4==0 不重填 / msg 无效 3 例不 deref 不 fault /
  record 无效 2 例不 deref / 9 次轮转每轮 memcpy 1 次；
- 集成：fill→End 同内存接力重填成功；两 cave 只写各自字段互不污染；fill 未跑场景可判读；
- 洞 0x000..0xF00 与页尾全程不写。

另：`read_v59.py --self-test` → **PASS 10 / FAIL 0**（6 种判读态 + 槽覆盖 + v5.5 洞解码）。

## 五、staging（`stage_v59.py`；3 desc / NEW=372B / MB_FLAGS=1）

| desc | 目标 PA | 长度 | src_off | EXP 门禁 |
|---|---|---|---|---|
| 0 cave_fill | `0x4_1CA37B80` | 36 | 0 | live ∈ {stock 全零, v5.6 cave_fill 首段, 本包} |
| 1 cave_end | `0x4_1CA38400` | 332 | 36 | live ∈ {stock 全零, 本包} |
| 2 hook_end | `0x4_1D776758` | 4 | 368 | live ∈ {stock, v5.5 b, 本包 b} |

- EXP = 现场 live（逐 desc 读回）；门禁通过后写 MB/DESC/NEW/EXP → 回读 NEW/EXP/DESC 一致 → ARM；
- **依赖门**：fill hook `0x4_1D3011B0` live 必须 == v5.6 b `74dadc17`（stock 或其它值 ⇒ abort）；
- 支持 `--plan-only`（离线打印）/ `--wait-done N`（ARM 后轮询 DONE）；
- **上机顺序（SOP §4.1）**：装桩 PASS → stage+ARM → **同 boot** 拍照/录 10s 落卡触发 SMC →
  先读 `DONE=0x5A5AA5A5/STATUS=0` → 电源周期 → 正常模式录 60p ≥30s（fill 跑 + End 重填）→
  电源周期 → 服务模式 `read_v59.py`。禁止 ARM 后先电源周期；禁止触发后不读 DONE 就关机。
- ⚠ SOP §3.2 小包规则为「1–2 desc / ≤512B」，本包 3 desc/372B 是任务规格（≤8 desc / NEW≤0x400）；
  失败可拆两轮（先 cave 后 hook，但 cave_end 的杆杆在 hook 生效前不会执行，拆包需按 0→1→2 顺序）。

## 六、read_v59.py 判读

**live 门禁（只读）**：`cave_fill==cave_fill.bin` / `cave_end==cave_end.bin` /
`hook_end∈{stock,v5.5 b,本包 b}` / `fill hook∈{stock,v5.6 b}`（依赖）/
`h1v3`（SDM10 192B + map/TG/VdOut/T0 四段）/ `E1∈{stock,NOP}` / `E2∈{stock,mov w2,#1}`。

**三洞**：
1. v5.9 `0xF00` 区：msg / magic / count / idx / fill_count / 8 组
   {flags、x24、gate_before、gate_after、msg_used}；
2. v5.5 `0x300` 区历史 End 洞（本 boot 已不执行，DRAM 掉电保留）：`1C6C×8 @0x3A0`、
   `C98×8 @0x3C0`、`event×8 @0x420`；
3. v5.4 `0x100` 区 Begin 洞：magic=`0xB8B8`/count/LR@0x140/plan@0x180/C98/CA4/plan+0x10/+0/
   **event A6658 @0x240+idx*4**（bit1=J1）+ live A6658。
另：live 回读样本 `u32[record+0x1C68/+0x1C6C]` 与 `u32[msg+4]`（辅助；录制结束后 record 可能
被下一次 Begin memset，仅作诊断）。

**自动判读（主判 + EVENT_ON）**：
| 码 | 含义 |
|---|---|
| `HOOK_NOT_RUN` | v5.9 magic/count 无效 ⇒ End cave 未执行（hook 未装/End 未调用/未录制） |
| `FILL_NOT_RUN` | End cave 跑过，但 msg 槽全 0 / fill_count=0 ⇒ fill cave 未跑（v5.6 hook 缺失?） |
| `REFILL_RAN` | 任一有效样本 gate_after≠0，或 gate_before≠0（描述符已在）⇒ **End 侧 1C6C 非 0** ★ |
| `REFILL_NOT_RUN` | End cave 跑过、msg 有效，但无任何重填（子因：MSG4_ZERO / REC_INVALID） |
| `REFILL_ANOMALY` | flags bit0=1 但 gate_after=0（memcpy 执行但门仍 0，异常） |
| `EVENT_ON` | v5.4 Begin 洞 event A6658 bit1=1（无样本退 live A6658） |

## 七、静态依据（◆ 镜像逐字复核）

- 写者 `0xD4BB90`：`0xD4BBA8 bl 0x11D829A40; tst w0,#0xff; b.eq ret`；`0xD4BBE4 ldr w5,[x19,#4]; cbz`；
  `0xD4BC7C ldr w0,[x19,#4]` 类型分派；**memcpy 块 `0xD4BCCC bl 0x11CA370A4`**：
  `x0=[0x11D7820F8]+idx*0x22B8+0x1C68`、`x1=x19(msg)`、`x2=0x120`
  （`mov x2,#0x120; mov x1,x19; mov x0,#0x1c68; add x0,x22,x0; bl`）。
- 写者 post-memcpy：`str x21,[x22,#0x2178]`、`str w0=u32[msg+4]` 到 `[x21+4]`、`str w0=u32[msg]` 到 `[x21]`。
- End `0xD40758` 上下文：`0xD40754 str x0,[x1,#0x88]` / `0xD40758 mov x9,#0x1c68` /
  `0xD4075C add x0,x24,x9` / `0xD40760 ldr w2,[x24,#0x1c6c]` / `0xD40764 cmp w2,#0` /
  `0xD40768 csel x0,x0,xzr,ne` / `0xD4076C str x0,[x1,#0x90]`。
- `memcpy` veneer = file `0x10A4`：`adrp x16,#0x10f98f000; add x16,x16,#0x780; br x16`（跨组件导入桩）。

## 八、与任务行文的差异（如实说明 / 处理决定）

1. **cave_fill 选址**：任务行文 `①…放 file 0x2360`，但同一行又要求「**替换 v5.6 cave 内容，
   hook 保持 `0x8CB1B0`**」，desc 表 ① dst = `0x4_1CA37B80`（= file `0x1B80`，就是 v5.6 原位），
   且明确「**共 3 desc（fill hook 不动，只换 cave 内容）**」。
   ⇒ 若放 `0x2360` 必须改 fill hook（+1 desc，共 4 desc，且违背“hook 不动”）。
   **本包按自洽解执行：cave_fill 放 file `0x1B80`（v5.6 原位换内容），fill hook 不动，3 desc。**
   `0x2360..0x23FF` 保持 stock 全零（未使用）；cave_end 仍按规格放 `0x2400`。
2. **cave_end dst**：任务写 `0x4_1CA382400`；按其 VA/PA 换算 file = `0x22400`（不在零区），
   与「放 file 0x2400」矛盾。按 file `0x2400` 计算正确 PA = **`0x4_1CA38400`**（本包采用）。
3. **hook_end dst**：任务写 `0x4_1D781758?`（换算到 file `0xD4B758`，不是 End 站点）。
   按 file `0xD40758` 计算正确 PA = **`0x4_1D776758`**（本包采用，已用 v5.5 旧 b `ce05cb17` 交叉校验）。
4. **read 的 v5.4 Begin 洞“event 0x140 区”**：v5.4 cave 实际布局是 LR@`0x140+idx*8`、
   event A6658@`0x240+idx*4`。read_v59 读整个 `0x100..0x260` 并明确打印两处（见 §六）。

## 九、风险 / 边界（○）

- **msg 时点有效性**：End 时 `u32[msg+4]` 非 0 是唯一内容门；若 msg 缓冲在 End 前被改写，
  重填的是「最后一条 fill 消息」而非「本记录对应的消息」（设计如此，任务规格）。
  全局槽在**电源周期后仍保留**（DRAM 保留），下一 boot 的 End cave 可能读到**上一 boot 残留的 msg 指针**；
  缓解：msg 指针在 app 数据段是**运行期恒定**（v5.6/v5.7 实测 `0x1_16EA62D8`），且 msg+4 门会挡掉空消息。
- **守卫强度**：`(msg>>28)==0x11`、`(x24>>28)==0x11` 只判高 4 bit（任务规格）；运行期 msg/x24 实测有效，
  若异常指针落在 0x11xx 未映射页仍会 fault（Unicorn 已覆盖 0/0xDEADBEEF 等守卫拒绝路径）。
- **栈帧 0xA0**：End 现场 SP 必须可写 160B（RTOS 任务栈，正常可写；Unicorn 验证恢复正确）。
- **跨核可见性**：fill 与 End 为同一 app（RTOS 用户态）任务；槽写入 `dc civac`+`dsb ish` 已在
  v5.4–v5.8 洞探针上验证（host 侧读得到）；若实测 fill_count 有效但 End 侧 msg=0，
  下一轮在 cave_end 读槽前加 `dc ivac`（本包先按任务规格不加）。
- **线路风险等级：中**（本包首次在 End 路径**写 record+0x1C68**，语义与 stock 写者相同；
  若 msg 内容不合法，可能导致 StatPas/CE 配置异常 → 相机异常时拔电池/电源周期即恢复，仅 DRAM 改动）。
- 回滚：电源周期/拔电池（DRAM 补丁与洞失效）；勿写 NAND/启动区。

## 十、自测命令（全部离线）

```
.venv-mac/bin/python work/s9port/probe/v59/build_v59.py          # 构建 + 镜像/零区断言 + capstone 审计
.venv-mac/bin/python work/s9port/probe/v59/unicorn_test.py       # 67 断言
.venv-mac/bin/python work/s9port/probe/v59/read_v59.py --self-test   # 判读自测 10/10
.venv-mac/bin/python work/s9port/probe/v59/stage_v59.py --plan-only # 3 desc 计划（零写入）
```

## 十一、产物清单

| 文件 | 说明 |
|---|---|
| `build_v59.py` / `build_v59.json` | 构建脚本 / 元数据（地址、cave bin sha、审计、stage 计划、洞布局） |
| `cave_fill.bin`（36B）/ `cave_end.bin`（332B） | 两 cave 机器码 |
| `payload_new.bin` / `payload_desc.bin` | NEW 缓冲与 DESC（3×16B），可直接核对 |
| `stage_v59.py` | staging（live 门禁 + EXP=live + 回读 + ARM + 依赖门） |
| `read_v59.py` | 判读（live 门禁 + 三洞 + 自动判读 + 自测） |
| `unicorn_test.py` | 离线 Unicorn 验证（67 PASS / 0 FAIL） |
| `README_v59.md` | 本文件 |
