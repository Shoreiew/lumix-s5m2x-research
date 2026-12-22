# deep-30p-pd-source · 30p 的 CE 真实入口、desc=NULL 的旁路解释、PD 生产者条件与 v7.14 探针

> 子代理 `deep-30p-pd-source`，2026-12-11 01:1x–01:5x（时间盒 45 min，**纯离线**：只读
> `work/compress_pr_app.bin`（S5M2X V2.7 / MC8223X，36,160,000 B）、`work/s9port/open/**`、`analysis/542–544`；
> **未连相机/USB、未跑模拟器、未写任何固件字节**）。
> 换算：**file = VA − `0x1_1CA36000`**；PA = VA + `0x3_00000000`；capstone 5.0.7 镜像直读。
> 等级：**◆ 指令/字节直读可复核｜◇ 强推断｜○ 未闭环（须运行期）**。

---

## 〇、一页结论（给 lead，4 条）

1. **30p 的 CE 配置入口唯一**：`0xCF0380/0xCF0384`（`bl 0x1D508660` = AD2660）与 `0xCF0350`（AD1ED0）、
   `0xCF0570`（AD0D30）三个 CE 访问器在**全镜像各只有本函数内 1 个调用点**；`Isp_common_StatPas`
   （file `0xCEEE80–0xCF1ED0`）的**唯一入口**是 `0xCEEE80`，只有 2 个 BL 调用者（`0xDD010C`、`0xDDF8F0`）。
   ⇒ **30p 的 CE 数据面 = `Isp_common_StatPas` 的正常（desc 有效、几何双门通过）路径**，不存在第二个
   CE 配置函数。◆
2. **desc=NULL 无"旁路"可配置 CE——图论上不可能**：4 路主路（`0xCEF080/88`）和 2 路简化路（`0xCEF108/124`）
   **都汇到 `0xCEF134 ldr x20,[x25,#0x368]` + `0xCEF138 cbz x20 → ret 0x1B`**；而 `0xCF0188/0xCF0258/0xCF0380`
   只从 0xCEF134 之后可达。⇒ **任何 desc=NULL 的调用都不可能执行 AD1ED0/AD2660/AD0D30**。
   因此 30p CE 写点 +16290 证明：**产生 CE 的那些 StatPas 调用里 `ctx+0x368 ≠ NULL`**。
   v7.12 在 helper 入口 8/8 采到 `x3=0x30`（desc=0）只能是**别的 StatPas 实例/别的 ctx 调用**（或探针伪影），
   不是 30p 的 CE 路径。◆（逻辑）/◇（归属）
3. **PD 生产者**：CE PAS DMA（由 StatPas 下装）→ 共享 DRAM `ctx+0xAEAC`（app 内无写者）→ PAS 完成事件 →
   回调 `0x379738/0x379764`（v2：快照+发布）→ `0x37DC50` → `0x38A620` → `0x37DCD0` 入环。
   app 侧回调链 **0 处 h/模式判据**（o4 §2.5/§3.4 ◆）。60p 缺的是**上游 CE 未配置**（CE 写点 ≈0），
   "事件没来"是后果；但 v7.9 T6 与 v7.6b P2 计数互相矛盾（见 §四），v7.14 必须先重新锚定 CE 写点计数。
4. **v7.14 建议 3 个站点（按 ctx 标签分层）**，一次同 boot 30p/60p 即可判定：
   `0xCEF134`（双几何门通过 + desc 实值 + ctx/route 标签）、`0xCEF084`（helper2 返回值 + ctx 标签）、
   `0xCF0380`（CE 写点计数）。原字节与判读见 §五。

---

## 一、CE 写点的唯一来源（任务 1：全镜像 BL/B/条件分支 + 字面量扫描）

### 1.1 CE 访问器调用点（全镜像扫描，◆）

| CE 访问器 | 全镜像调用点 | 说明 |
|---|---|---|
| `AD1ED0`（file `0xAD1ED0`） | **仅** `0xCF0350` | per-strip Start/area |
| `AD2660`（file `0xAD2660`，=VA `0x1D508660`） | **仅** `0xCF0384` | per-strip 下装（v7.6b "CE 写点"） |
| `AD0D30`（=VA `0x1D506D30`，CE_STAT_PAS_TOP_Ctrl） | **仅** `0xCF0570` | 另一条 P-top 支路 |
| `AD09C0/AD0BE0/AD2A10/AD1A60` | 除 StatPas 外的 `0xDC1950–0xDC1A84` 一族 | 那是**模式级 enable/disable 包装**（计数 +8/+12 量级），不含 AD2660/AD1ED0/AD0D30 |

### 1.2 StatPas 的入口唯一性（◆）

- 全镜像解码 BL/B：**进入 `[0xCEEE80,0xCF1ED0)` 的转移只有入口 `0xCEEE80` 本身**，2 个调用者
  = `0xDD010C`、`0xDDF8F0`（两个 ISP 统计分派函数，均在 `w0` switch 0x2A..0x34 后组日志再调用）。
- 反查"外部跳进函数中部"：**校正后的 B.cond/CBZ/TBZ 全镜像扫描 = 0 条**（旧脚本位域错位的 534 条是假象）；
  **函数 VA 区间的 u64 字面量 = 0 条**（无函数指针表引用内部块）。
  ⇒ `0xCF0380` **只可能**由 `Isp_common_StatPas` 的正常控制流到达。◆
- 调用者现场（◆）：`x20`=ctx、`x19`=param/request；调用后把返回值写回
  `[base + idx*0xA18 + 0x4B4]`（`base=[x25+0xDA0]`，`0xDA0` 对象数组，stride 0xA18，`idx` 由事件决定）
  ⇒ **同一个 StatPas 会被多个"统计单元 ctx"实例调用**（这就是"另一条实例"的具体形态）。
- 写 desc 的链（◆，本轮补全）：
  `End 0xD3F920` 组请求：`0xD40758 mov x9,#0x1c68` → `0xD4075C add x0,x24,x9` →
  `0xD40760 ldr w2,[x24,#0x1c6c]` → `0xD40764 cmp w2,#0` → **`csel x0,x0,xzr,ne`** → `0xD4076C str x0,[x1,#0x90]`
  ⇒ `param+0x90 = record+0x1C68` **当且仅当 `u32[record+0x1C6C] != 0`，否则 = NULL**。
  统计线程 `0xDC9F00`：`0xDCA48C ldr x1,[x19,#0x90]; 0xDCA490 str x1,[x20,#0x368]`（**原值直拷，无变换**）。
  ⇒ **`ctx+0x368` 的 NULL 是"合法值"**：由 `record+0x1C6C==0` 决定，不是垃圾/竞态。◆

### 1.3 30p 的 CE 配置链（◆，全是正常路径）

```
ctx+0x368(desc=record+0x1C68, 非NULL)
 → 0xCEF004 ldr x3,[x25,#0x368]; 0xCEF008 w22=[desc+0xC] strip 数
 → 0xCEF054 helper1(sel0, desc+0x30/34/48/4C) → 0xCEF058 cbnz → ret 3（30p 实测 w0=0）
 → 0xCEF080 helper2(sel1, desc+0x60/64/78/7C) → 0xCEF088 cbz w0 → 0xCEF134（30p 实测 w0=0；60p=3）
 → 0xCEF134/138 desc 非NULL 门；0xCEF13C/144/14C ctx+0x3E8/0x468/0x900；0xCEF15C desc+0x114 busy
 → 0xCEE6C0 CheckInterval ×2（A2/A4 vs B0/B2）
 → 统计段 → 0xCF0064 b.lo → 0xCF0188（P-loop）→ 0xCF0258 循环体：
     0xCF0350 AD1ED0(w25,&sp+0x510)；0xCF0380/84 AD2660(w25,&sp+0x340)；每次 strip 一次
 → 另支路 0xCF04C0 → 0xCF0570 AD0D30(TOP_Ctrl: pd_pixel=1/mode=1/...)
```
数量自洽（◆）：30p `0xCEEE80 +7253` vs `0xCF0380 +16290` ⇒ 每调 ~2.25 次 strip 写（strip 循环 + 部分调用早退），
与"desc 有效 + w22 路数"一致；60p 同调用量（+7351）而 CE 写点 0（P2 轮）⇒ 断点在函数内部而非调用量。

---

## 二、desc=NULL 为什么"看起来还能配 CE"（任务 2）

### 2.1 图论结论：NULL ⇒ 永远到不了 CE（◆）

- 4 路主路与 2 路简化路（`0xCEF108`，在 `rec+0xCB0`/`rec+0xCBC` 任一为 0 时进入）**都**汇入
  `0xCEF134 ldr x20,[x25,#0x368]`；`0xCEF138 cbz x20 → 0xCEF984 ret 0x1B`。
- `0xCF0188/0xCF0258/0xCF0380/0xCF0570` 的**全部**前驱都在 0xCEF134 之后（CFG 反向可达 286 块，见
  `deep_statpas_cepath` §2.1；本轮 BL/B/条件分支/字面量三重扫描再次确认无外部入口）。
- ⇒ **desc=NULL 时 0xCF0380/0xCF0570 指令不可能被执行**。30p CE 写点 +16290 与 60p 的 0，
  只能由"**该次调用的 desc 是否有效**"解释，不可能由"NULL 走了另一条旁路"解释。

### 2.2 那么 NULL 调用的真实去向（◇，可证伪）

NULL-desc 调用在 `0xCEF008` 只有两种物理结局：
- **低页不可读** ⇒ 在 0xCEF008 崩（真机从未崩）；
- **低页可读**（`deep_helper_semantics2` H-A）⇒ 读低地址垃圾 → helper1 读 0x30/34/48/4C、helper2 读 0x60/64/78/7C；
  若垃圾使 helper 返回 3 → ret 3；若返回 0 → 到 0xCEF138 因 x20==0 **ret 0x1B**。
  **两种结局都不配置 CE**，所以 NULL 调用是"安静的失败"，与 30p 的 CE 数据面无关。
- v7.12 的 8/8 `x3=0x30` 因此**不是 30p 的 CE 路径**：真正的 30p CE 调用必然 desc≠NULL。两种解释（待 v7.14 用
  ctx 标签区分）：**(a) 采样偏向**——StatPas 被多个 `0xA18` 单元 ctx 调用，NULL-desc 的非视频单元调用占多数，
  v7.12 只看到它们；**(b) 探针伪影**——v7.11 曾有 cave 槽跨 cache line 半行未回写的缺陷（543 §七 H-B）。
  注：v7.12 的 "A=B=C=D=0 且 helper2 w0=3" 也说明低页至少不是全零（否则 helper2 应 ret 0），侧面支持 H-A。

### 2.3 30p 与 60p 在该路径上的**可采样差异字段**（◇，按嫌疑排序）

| # | 字段 | 地址/来源 | 30p | 60p | 判读 |
|---|---|---|---|---|---|
| D1 | helper1/helper2 返回值 | `0xCEF058` / `0xCEF084` w0 | 0/0（v7.9 8/8） | 0/**3**（v7.9 8/8） | 60p 断在几何门（H2）；P1 未生效时仍 3 |
| D2 | 几何 8 字 | `desc+0x30/34/48/4C/60/64/78/7C` | 应满足 A30==A48、A34==A4C、A60==A78、A64==A7C | 60p 原厂 h1v3 SDM10=8/4/13/8（P1 目标 8/4/8/4） | 直接验证 P1 是否真的落到被消费的 desc |
| D3 | 路数门 | `record+0xCB0` / `record+0xCBC` | 任一=0 ⇒ 2 路（**跳过 helper2 门**） | 若两者=1 ⇒ 4 路（过 helper2 门） | 若 30p 走 2 路，则 30p 天然绕过 helper2 ⇒ 关键分支差异 |
| D4 | desc 有效门 | `record+0x1C6C`（→ param+0x90→ctx+0x368） | 非0 | 若为 0 ⇒ ctx+0x368=NULL | 区分"desc 交付"与"几何不自洽"两类断点 |
| D5 | 单元/模式字节 | `ctx+0xB`（`0xCEF02C/030 cmp #2`） | ≤2 | 若 >2 → 0xCEF9F0 ret 3 | H1 候选（未采） |
| D6 | 对象门 | `ctx+0x3E8/0x468/0x900`、`desc+0x114` | 非0/0 | 若 0 → ret 0x1B/5；busy→ret 3 | H3 候选（未采） |
| D7 | strip 数 | `desc+0xC`（w22） | 决定循环次数 | 同 | 只改次数不阻断（◆ 反证） |

---

## 三、PD 数据的真实生产者与触发条件（任务 3）

**生产者 = CE PAS DMA（硬件），配置由 StatPas 下装；app 只消费完成事件与共享缓冲。**（◆/◇）

```
[StatPas 正常路径] desc 有效 + 几何双门过
  → 0xCF0350 AD1ED0 / 0xCF0380-84 AD2660（per-strip CE_STAT_PAS 下装）
  → CE 硬件按 PAS DMA 描述符产出 PD 统计 → 写入共享 DRAM ctx+0xAEAC(0x30D8)/ctx+0xDF86(0x30B)
     （app 内 0 写者，o4 §3.3 编码级穷尽负证明）
  → PAS/PD 完成事件（生产侧 RTOS/CE 调度，app 无触发条件）
  → 回调 0x379738/0x379764（v2：0x37DC50 快照 → ctrl.publish → 0x38A620 → 0x37DCD0 入 16 槽环 → 0x38A020 AF）
     或 0x3796E4（v1：只快照不发布）
```
- **回调链 0 处 h/SDM/帧率判据**（o4 §2.5 逐指令 ◆）⇒ 只要事件来，30p/60p 走同一套拷贝入环。
- **30p**：StatPas 正常 → CE 配置 → PAS 完成事件 → `0x37DC50 +2033`、PD 环有数据。
- **60p**：同一入口调用量（+7351）但 **CE 写点 ≈0（v7.6b P2 轮 +0；round1 +60）** ⇒ **"CE 未配置"是主因**，
  "事件没来"是结果；不是"配置成功但事件丢"。
- ⚠不一致（必须 v7.14 复测）：v7.9 T6（`0xCF037C`，CE 写基本块前一指令，**与 0xCF0380 同基本块、必然同执行**）
  在 60p 记 +13326，而 v7.6b `0xCF0380` 在 60p 记 +0；且 v7.9 自身 T4/T6、T2/T3/T5 计数成对相同（探针槽混样已知边界，
  542 §七.5）。⇒ 60p 的 CE 写点"严格 0"目前只有 v7.6b P2 一轮支撑，v7.14 需用**单站点、带 ctx 标签**的计数重新锚定。
  若 60p 实际"CE 有写但极少"，则问题转向 CE 参数/DMA 描述符（desc 内容/D2），而不是"完全没配"。

---

## 四、对 v7.12 结论的复核意见（供 lead 决策）

1. **"30p/60p 都 desc=NULL"与 30p CE +16290 不能同时成立**（§二.1 图论）。二者必有一个是观测问题。
   由于 30p CE 写点有独立计数（v7.6b）且 30p PD 快照有独立计数（v7.5），**优先采信运行计数器**；
   v7.12 的寄存器采样需按 ctx 标签重采。
2. **"helper 几何这条线已冻结"不成立**：v7.9 T1 的 30p=0/60p=3 是干净 A/B（8/8），且 60p 是 0xCEF088 提前返回的
   直接证据。P1 后仍 3 ≠ 几何无关，只说明 **P1 没落到被消费的 desc**（D2 需实测）。
3. **desc=NULL 的"旁路"不存在**（§二.1）；但"多实例 ctx 混样"是 v7.12 采到 NULL 的最合理解释（§2.2a）。

---

## 五、v7.14 探针建议（3 站点，单 cave，原字节+判读）

| # | 站点 file | 原字节（LE） | 原指令 | 采样内容 | 30p 判读 | 60p 判读 |
|---|---|---|---|---|---|---|
| S1 | `0xCEF134` | `34 b7 41 f9` | `ldr x20,[x25,#0x368]` | 执行原指令后：`x25`(ctx 标签)、`x20`(desc)、`u32[ctx+0x318]`(record)、`u16[u32[ctx+0x318]+0xCB0]`、`+0xCBC`、`u32[record+0x1C6C]`、`u32[record+0xC98]`、`u32[record+0xCA4]`；`x20>0x10000` 时另采 `u32[desc+0x60/+0x78/+0x30/+0x48]`；计数 | 计数>0 且 desc 合理（`0x1_15xxxxxx` 型）⇒ 30p CE 路径 = 有效 desc | 计数=0 ⇒ 双几何门未过（与 S2=3 互证）；计数>0 但 desc=0 ⇒ 与 0xCEF138 ret 0x1B 矛盾，需查低页/采样 |
| S2 | `0xCEF084` | `f7 03 00 2a` | `mov w23,w0` | 执行原指令后：`w0`(helper2 返回)、`x25`(ctx 标签)、`u32[ctx+0xB]`；计数 | 期望 w0=0 占绝对多数 | 期望 w0=3（确认 v7.9 T1）；若 w0=0 而 CE 仍 0 ⇒ 断点后移到 0xCEF138/15C（转 S1 读对象门） |
| S3 | `0xCF0380` | `e0 03 19 2a` | `mov w0,w25` | 计数（+ 可采 `w25`=strip idx） | >0（30p 锚点） | 重新锚定"严格 0 还是少量"；与 v7.9 T6 矛盾以此为准 |

- **判读矩阵**：S2 30p=0/60p=3 且 S1 30p>0/60p=0 ⇒ **几何门差异确认**，根因在 D2（P1 未落位）→
  下一枪改为在 End/builder（`0x7F26F0` 两组门）采写入值，而不是继续改 payload。
- S2 60p 也有 w0=0 且 S1 60p>0 ⇒ 几何门不是断点，转 `0xCEF138/0xCEF15C`（对象门/busy）与 `0xCF0064`
  分支（D3/D5/D6），并在 S1 同时采 `w22=[desc+0xC]`。
- S3 60p 若 >0 ⇒ 推翻"CE 完全未配置"，问题在 CE 参数/描述符（D2/AD2660 参数块 sp+0x340），
  PD 生产者侧查 PAS 完成事件（回调计数 0x379738）。
- 采样约束（继承 v7.12 教训）：① 每槽必须**完整 64B cache line**并记录 `x25` 标签；② `x20<0x10000` 记 `SMALL_PTR`、
  **不解引用**；③ 读洞分块后按"最后写入序号"校验，避免 v7.11 半槽伪影。
- 30p/60p 同 boot、同补丁状态、各 60 s；判据全部是**计数/直读**，不用事后 DRAM（已被证伪）。

---

## 六、边界与未闭环（○）

1. 30p 的"有效 desc"来自哪个 ctx 实例（`0xA18` 数组的哪个 idx）、是否 30p/60p 不同实例——静态不可定，须 S1 的 ctx 标签。
2. `record+0xCB0/0xCBC` 在 30p 是否=0（2 路简化路）——若成立，则是 30p 绕过 helper2 门的**合法分支差异**（D3）。
3. 60p CE 写点"0 vs +60 vs +13326"三组历史计数矛盾未解（§三），依赖 S3 复测。
4. 低页（VA 0x0–0x1000）是否映射：静态不可判（`deep_helper_semantics2` H-A ◇）；S1 的 `SMALL_PTR` 计数可侧证。
5. 本报告未复核 End/`0xD4BB90` 之外的 desc 生产者（跨组件 RTOS 侧），也未追踪 PD 回调的注册点
   （`0x379738/0x379764` 在镜像内无 u64/u32 字面量引用，注册为 adrp+add 运行期指针，○）。

## 七、可复跑（纯离线）

```bash
cd <workspace> && source work/mac/env.sh
python - <<'PY'
from capstone import *; import struct
d=open('work/compress_pr_app.bin','rb').read(); OFF=0x1_1CA36000
md=Cs(CS_ARCH_ARM64,CS_MODE_ARM)
for f0,n in [(0xCEEFC0,0x180),(0xCEF120,0x50),(0xCF0240,0x180),(0xD40640,0x170),(0xDCA47C,0x20)]:
    for i in md.disasm(d[f0:f0+n],OFF+f0): print("%08X %s %s"%(i.address-OFF,i.mnemonic,i.op_str))
PY
# 唯一性证据：BL/B 全镜像扫描、B.cond/CBZ/TBZ 校正位域扫描、函数区间 u64 字面量扫描
# （本轮脚本逻辑见报告正文；关键判据：BL 入 StatPas=2、外部条件分支=0、字面量=0）
```
