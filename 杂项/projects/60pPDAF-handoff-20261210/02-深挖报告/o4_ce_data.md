# o4-ce-data · CE→PD 帧环数据来源、`ctx+0xAEAC` 写者闭环、CE 配置点与 O4 验证探针

> 子代理 `o4-ce-data`，2026-12-10 02:40–03:0x，**纯离线**（未连相机/USB、未碰固件/NAND、未改 `analysis/` 与 `HANDOVER/`）。
> 只读：`work/compress_pr_app.bin`（S5M2X V2.7 / MC8223X，36,160,000 B，图像基址 **VA `0x1_1CA36000` / PA `0x4_1CA36000`**）、
> `work/s9unpack/compress_pr.app.bin`（S9 对照）、`work/rtos_from_program.bin`、`work/s5_program.bin`。
> 反汇编：capstone 5.0.7（`.venv-mac`）。换算约定：**file = VA − `0x1_1CA36000`；PA = VA + `0x3_00000000`**。
> 等级：**◆ 指令/字节直读可复核**｜**◇ 强推断（多源自洽）**｜**○ 未闭环**。

---

## §0 历史扫描（TASK-PREFLIGHT §0，必读清单）

已跑命令（留档）：

```bash
grep -rn "AEAC\|AEA4\|0x37DC50\|0x38A620\|0x37DCD0\|0x37DE40" analysis/*.md work/s9port --include=*.md
grep -rn "pd_pixel\|CE_STAT_PAS_TOP\|address_lsi\|sdc_pdaf_enable" analysis/138* analysis/351* analysis/443* work/s9port --include=*.md
grep -rn "FF800000\|0x37D310" analysis/*.md
ls work/s9port/probe/  # v2..v323 全部历史探针（v3.23=最新录制中采样包，hook 0x33C444）
python capstone: 逐指令反汇编 0x37DC50 / 0x37DCD0 / 0x37DE40 / 0x37D310 / 0x38A620 / 0x38A020 / 0x37C400 / 0x3796E4 / 0x379738 / 0x379AE0
python: 全镜像 MOVZ/MOVN 立即数扫描（0xAEAC/0xAEA4/0xDF86/…）+ 64-bit 字面量扫描（ctx/PDbuf/ring/index/status/dedupe/begin_in）
python: BL/ADRP 交叉引用扫描
```

### 0.1 历史结论清单

| 症状/地址 | 历史结论 | 已证伪? | 与本任务异同 |
|---|---|---|---|
| `file 0x37DC50` | 快照：`status+0xB0 ← ctx+0xAEAC` 拷 `0x30D8`；`+0x3188 ← ctx+0xDF86` 拷 `0x30B`；头在 `ctx+0xAEA4`（帧号/W/H） | 未证伪（351 §4/443 §4098/330 §461） | 本任务**补全 0x37DC50 逐指令**：另发现 `dst+0xA8 ← u16[ctx+0xC1F84]`、`dst+0xAC ← u32[ctx+8]`（**去重键**） |
| `ctx+0xAEAC` 的写者 | "由 ISP/CE DMA 写入的 DRAM 缓冲，不是 app `str`；写者 ○"（ce_pas §五） | ○ 未闭环 | **本任务闭环**：全镜像编码级负证明（见 §3.3）⇒ 写者∉本 app，归属生产侧事件源 |
| `ctx+0xAEA4/AEA7/AEA8` 头语义 | 351/443：帧号/W≤41/H≤19 | 未证伪 | 本任务发现：`0x379AE0` 的同类偏移属于**另一张聚合表 `0x1_15C22500`（stride 0xE2B8）**，不能与 ctx 混用（§3.1 边界） |
| `0x38A620` 入环 | "入 16 槽帧环"（ce_pas §五/351） | 未证伪 | 本任务**逐指令**：它是**双缓冲发布**（`[ctrl]=[ctrl+8]`）后尾调用 `0x37DCD0`，锁号 `0xB` |
| `0x37DCD0` 只更新不分配 | pdring_probe §1.5（◇ 逐指令） | 未证伪 | 本任务确认◆并提供**可观测后果**：key 不匹配 → 静默返回、不推索引、不更新 dedupe |
| `0x37DE40` ring 查找 | pdring_probe §1.1（◆ 199 B 逐指令） | 未证伪 | 采信；补：入口 `cbz x0` / `[slot+0]` 有效位才返回 |
| ring base `0x1_0FD61E18`、idx `0x1_15C8898C`、slot `0x96B8` | pdring_probe §1.2（◆ 静态常量槽） | 未证伪 | 采信；**v3.18 教训**：AF 任务上下文读取 ring 地址疑未映射（529 §37.1）⇒ 探针分段（§5） |
| `pdobj+0x98` 60p 录制期=1（需 6） | 529 §38.2（◆ 真机） | 未证伪 | 采信为 O4 现状基线 |
| 录制中采样必须 hook `0x33C444`、cave `0x1DC0` | 529 §32/§38（◆ 方法与实测） | 未证伪 | 复用；v3.23 包已在本机留档（`work/s9port/probe/v323`） |
| 事后读 DRAM 判运行期字段 | 已证伪（v3.16/529 §31.2） | ◆ 证伪 | 本探针全部"录制中采样" |
| `sdc_pdaf_enable`=`begin_in+0xB64`；S5 只清零写者、S9 传播写者缺失 | 138 §B1 / ce_pas §3.2（◆） | 未证伪 | 采信，作为 CE 配置缺失项之一 |
| `pas[i].output_enable` = `begin_in+0xC98+i*0xC`；唯一填充点 `0x7AD010`（一次性门、无 h/模式判据） | 138 §B2 / ce_pas §2–§4（◆/◇） | 未证伪 | 采信；本任务补 CE 层配置点（§4） |
| `pastop_ctrl->pd_pixel`、`CE_STAT_PAS_TOP_Ctrl`（file `0xAD0D90–0xAD0FBC`） | 138 §B4（◆ 代码/串） | 未证伪 | 本任务补：**调用链** `Isp_common_StatPas`（file `0xCF04xx`）→ `0xAD0xxx`（◆）；h1v3 未配置判定（◇） |
| 41×19 网格 / 强制 `0x389ACC` / 全量移植 PAS 状态机 | 已证伪/无效（529 §30/§31、531） | ◆ 证伪 | 不重做 |
| `0x37D310` | "PD 结果表初始化，2×779×16B，0xFF800000 哨兵"（330 §8） | ◇ 未完全证 | 本任务复核：目标 `[0x1_1CDB34C0]=0x1_0FD61E18`（=ring base）+ `[0x1_1CDB34C8]=0x1_1DF36C00`，写 `[ring+0]=0,[+1]=0,[+4]=−1` 后循环 41 次；称"环 slot0/结果表初始化"◇ |
| `0x379AE0` PD 头解析/打包 | 351 §4.3/443 | 未证伪 | 本任务：**不是 ctx**，是聚合表 `0x1_15C22500` 条目（§3.1 边界，避免误读） |
| S9 app `ctx/AEAC` 对照 | 未查过 | — | 本任务：S9 app 同样无 PDbuf 字面量（§3.3） |

**结论：无同题完整产物**；本文件新增 `ctx+0xAEAC` 写者负证明、`0x38A620` 语义、CE 配置点表与 O4 分段探针/判据矩阵。

---

## §1 一句话结论

**CE→PD 帧环的"数据源"是共享 DRAM 里的 ctx 对象 `0x1_15C0C1E0`，其 `+0xAEAC`（`0x30D8` B PD 主数据）与 `+0xDF86`（`0x30B`=779 B 覆盖图）由 app 之外的生产侧（ISP/CE + 回调调度方）按 PAS 完成事件写；app 侧只有读（`0x37DC50`），全镜像无任何写者**。
因此 60p 环空的断点必然在 **"PAS 完成回调是否被触发"**；只要回调触发，`0x37DC50`→`0x38A620`→`0x37DCD0` 这条链**无 h/SDM/帧率判据**，会把数据送进 16 槽环。
CE 侧配置点 = `sdc_pdaf_enable`（`begin_in+0xB64`）、`pas[i].output_enable`（`begin_in+0xC98..` / `calc_in+0xE64..`）、`CE_STAT_PAS_TOP_Ctrl.pd_pixel`（file `0xAD0D90–0xAD0FBC`，由 `Isp_common_StatPas` 调用）、PAS DMA 描述符 `pas_info[].address_lsi`；**h1v3 只改了传感器 SDM/TG/VdOut，未改这些 CE 配置 ⇒ CE 不产 PD 与 138 的"pd_pixel 由读出模式给出"结论一致**。

---

## §2 链路反汇编（◆，逐指令）

### 2.1 `0x37DC50` 快照头（file `0x37DC50` / VA `0x1_1CDB3C50` / PA `0x4_1CDB3C50`）

```
37DC50: stp  x19,x20,[sp,#-0x20]! ; stp x21,x30,[sp,#0x10]
37DC58: mov  x19,x0            ; x19 = ctx  (0x1_15C0C1E0)
37DC5C: mov  x20,x1            ; x20 = dst  (frame/status 快照对象, ≥0x3498 B)
37DC60: mov  x2,#0x30d8        ; ★ 0x30D8 = 2×0x186C (12496 B) PD 主数据
37DC64: mov  x0,#0xaeac        ; ★ 唯一一处 movz #0xAEAC
37DC68: add  x1,x19,x0         ; src = ctx + 0xAEAC
37DC6C: add  x0,x20,#0xb0      ; dst+0xB0
37DC70: bl   memcpy(0x1CA370A4)
37DC74: mov  x2,#0x30b         ; ★ 0x30B = 779 = 41×19 覆盖图
37DC78: mov  x1,#0xdf86
37DC7C: add  x1,x19,x1         ; src = ctx + 0xDF86
37DC80: mov  x3,#0x3188
37DC84: add  x0,x20,x3         ; dst+0x3188
37DC88: bl   memcpy
37DC8C: add  x0,x19,#0xc,lsl#12 ; x0 = ctx+0xC000
37DC90: ldrh w0,[x0,#0x1f84]   ; u16 @ ctx+0xC1F84
37DC94: strh w0,[x20,#0xa8]    ; dst+0xA8
37DC9C: ldr  w0,[x19,#8]       ; u32 @ ctx+8  ← ★ 帧序号/计数器
37DCA0: str  w0,[x20,#0xac]    ; dst+0xAC  ← 0x37DCD0 用它做去重键
```

- **无任何 h/SDM/模式/帧率判据**（◆ 全部 13 条直通）⇒ 60p 与 30p 走同一套拷贝。
- `dst` 结构尺寸正好 ≥ `0x3188+0x30B = 0x3493`，与 `0x37DCD0` 的 `frame` 整块拷贝 `0x3498` 吻合（◆ 数量级自洽）。

### 2.2 `0x38A620` 双缓冲发布（file `0x38A620` / VA `0x1_1CDC0620` / PA `0x4_1CDC0620`）

```
38A620: stp  x19,x30,[sp,#-0x10]!
38A624: mov  w0,#0xb ; bl lock(0x1CA37A4C)
38A62C: adrp x1,#0x1CDC0000 ; ldr x19,[x1,#0x660]  ; x19 = *[0x1_1CDC0660] = 0x1_15C21A70 (双缓冲控制对象)
38A634: ldr  x1,[x19,#8]        ; x1 = ctrl->next
38A638: str  x1,[x19]           ; ctrl->cur = ctrl->next  ← ★ 发布刚生产的 frame
38A63C: mov  w1,w0 ; mov w0,#0xb ; bl unlock(0x1CA36C9C)
38A648: adrp x0,#0x1CDC0000 ; ldr x0,[x0,#0x668]  ; x0 = *[0x1_1CDC0668] = 0x1_172BC3E0
38A650: ldr  w1,[x0,#0xb94]     ; w1 = [0x1_172BC3E0+0xB94]（传给下者，0x37DCD0 未使用）
38A654: ldr  x0,[x19]           ; x0 = ctrl->cur（新 frame）
38A658: ldp  x19,x30,[sp],#0x10
38A65C: b    0x37DCD0           ; ★ 尾调用写环
```

⇒ **入环的唯一入口**：`ctrl(0x1_15C21A70).cur` → `0x37DCD0`。`ctrl+8` 由 PD 回调（§2.5）写入；`ctrl+0` 由本函数交换。

### 2.3 `0x37DCD0` 环槽更新（file `0x37DCD0` / VA `0x1_1CDB3CD0`；◆ 与 pdring_probe §1.4/1.5 交叉一致）

```
37DCD0: cbz  x0, ret                        ; frame==NULL
37DCD4: adrp x7,#0x1CDB3000
37DCD8: ldr  x1,[x7,#0xe18]                 ; *[0x1_1CDB3E18] = 0x1_0FA3B424 (dedupe 对象)
37DCDC: ldr  w6,[x0,#0xac]                  ; w6 = frame->seq (来自 ctx+8)
37DCE0: ldr  w1,[x1]
37DCE4: cmp  w6,w1 ; b.eq ret               ; ★ 与上次已入环 seq 相同 ⇒ 直接返回
37DCF0: ldr  x1,[x1,#0xe20]  (=0x1_15C8898C) ; index 对象首字节 = 写索引
37DD04: ldrb w2,[x1]                        ; w2 = idx
37DD14: ldr  x22,[x4,#0xe28] (=0x1_0FD61E18) ; ring base
37DD18..: 回退最多 16 槽: slot = ring + ((idx−k)&0xF)*0x96B8
37DD54: ldr  w4,[x20,#4] ; cmp w5,w4 ; b.ne 回退   ; ★ 按 key=[frame+0x6C] 找“既存”槽
   ---- 找到（唯一进入更新路径）----
37DD60: smull x19,w2,#0x96B8
37DD70: ldr  x0,[x7,#0xe18] ; str w6,[x0]    ; ★ dedupe = frame->seq
37DD74: add  x23,x20,#6,lsl#12               ; x23 = slot+0x6000
37DD7C..37DDA0: slot+0x6168..0x616B ← frame+0x191C+5..8 (PD 几何 x0,y0,w,h)
37DDA4..0x37DDB4: slot+0x61CC ← [*[0x1CDB3E30]+0x38] (ctx+0x38)
37DDB8..0x37DDC0: bl 0x37C400(frame, &slot)，内部填 slot+0xC..（2×779×16B 表+覆盖转换，含 0xFF800000 哨兵）
37DDC4..0x37DDD8: str w0=[frame+0x6C] → slot+4（key）；memcpy(slot+0x61D0 ← frame, 0x3498)
37DDDC..: memset(slot+0x9668,0,0x4C)
37DDF4: mov w0,#1 ; strb w0,[x20]            ; ★ slot+0 = 有效位（唯一写 1 处）
37DE10: ret
   ---- 16 槽均无 key 匹配 ----
37DD24: ret                                  ; ★ 不分配新槽、不推进写索引、不改 dedupe
```

### 2.4 `0x37DE40` 环查找（pdring_probe §1.1 已逐指令；复核一致）

`idx=u8[*[0x1_1CDB3EC0]=0x1_15C8898C]` → 从 idx 起回退 16 槽 → `[slot+4]==key([ctx+0x6C])` 且 `[slot+0]≠0` 才返回 slot，否则 0。

### 2.5 PD 回调（把 ctx 生产成 frame 并发布入环）——本任务新解（◆）

| 函数 | file/VA | 行为 |
|---|---|---|
| 回调 v1 | `0x3796E4` / `0x1_1CDAF6E4` | `x19=arg1(frame)`；`x1=arg1`、`x0=arg3`(**ctx**) → `0x37DC50`；lock(0xB)；`[*0x1_1CDAF720+8]=frame`（=`0x1_15C21A70+8`）；unlock；ret。**不发布不入环**（只有快照） |
| 回调 v2 | `0x379738`（路径 `0x379764`）/ `0x1_1CDAF738` | 同上快照 → `[*0x1_1CDAF7F0+8]=frame`（同一 ctrl 对象）→ **`bl 0x38A620`（发布+入环）** → 读 `ctrl->cur` → `[frame+0x92]≠0` → `0x38A020(5)`（PD wrapper path B，写 `status+0xC0=0x37DE40(ctx)`）→ 若返回 0 则 `F+0x706 |= 0x10`（"PD 已尝试"下游标志） |
| 入环前还有一路 | `0x3797D8` | `mov w0,#5; bl 0x389390`（AF 主帧函数）+ `bl 0x38A670`；属 v2 的另一分支 |

⇒ 时序：**PAS 完成中断/事件 → 回调 v2 → 0x37DC50（读 ctx+0xAEAC）→ ctrl.publish → 0x38A620 → 0x37DCD0（写槽）→ 0x38A020 → AF**。
**ctx+0xAEAC 的"写者"在回调之前**：回调第三个参数 ctx 由调度方（PAS 生产者）传入，数据在触发回调前已落 ctx。

---

## §3 `ctx+0xAEAC` 语义与写者闭环（核心交付）

### 3.1 ctx 对象布局（~`0x1_15C0C1E0`，共享 DRAM，BSS 外；◆ 读取点直读）

| 偏移 | 宽 | 内容 | 证据 |
|---|---|---|---|
| `+0x08` | u32 | **PD 帧序号/计数器**（每 PD 帧推进；→ `frame+0xAC`；`0x37DCD0` 去重键） | `0x37DC9C–A0`；`0x37DCDC–E4`；`0x37DD70–78` |
| `+0x38` | u32 | 快照到 `slot+0x61CC` | `0x37DDA4–B4` |
| `+0x318` | u64 | 活跃实例指针（ce_pas S8；与 `begin_in` A/B 实例对照） | 间接（R355/§33.4） |
| `+0x6C` | u32 | ring 查找 key（帧号） | `0x37DCE4`/`0x37DE48` |
| **`+0xAEAC`** | **0x30D8** | **PD 主数据块 = 2×0x186C**（每块 = 20 B 头 + 779 格×8 B；779=41×19） | `0x37DC60–70`；尺寸分解 ◆ |
| `+0xDF86` | 0x30B | PD 覆盖/有效图（每格 1 B，779 B） | `0x37DC74–88`；`0x37DE40` 后续消费者读 |
| `+0xC1F84` | u16 | 帧/几何辅助（→ `frame+0xA8`） | `0x37DC8C–94` |

> **边界纠正**：`0x379AE0`（file，VA `0x1_1CDAFAE0`）及其调用者 `0x37AFC0` 区操作的"`x2+0xAEA4/0xAE90/0xADE0`"是**聚合表** `*[0x1_1CDB1200]=0x1_15C22500` 的条目（stride `0xE2B8`），**不是 ctx**（`0x1_15C22500 ≠ 0x1_15C0C1E0`，差 `0x16320`）。因此 351/443 "头在 ctx+0xAEA4" 的**偏移用法只可作参考**，不可把该函数的目标当 ctx。本任务探针不采样 `0x1_15C22500` 条目。

### 3.2 读者（app 内，◆）

`ctx+0xAEAC` 在 app 内**只有一个读者**：`0x37DC50`（`0x37DC64` 的 `mov x0,#0xaeac`）。其后 `frame`（快照对象）被 `0x37DCD0` 整块 `memcpy 0x3498` 进 ring slot+0x61D0，从而 PD 数据进入 16 槽环。⇒ **数据来源 = ctx+0xAEAC，UI 侧无第二来源**。

### 3.3 写者负证明（◆，"app 内无写者"是编码级穷尽结论）

1. **MOVZ/MOVN 全镜像扫描**（36,160,000 B，逐 4 B 词解码 = 穷尽）：
   - `#0xAEAC` 命中 **仅 1 处** = `file 0x37DC64`（上文读者）；
   - `#0xAEA4` 命中 4 处（`0x2BDBC4`、`0x379B00`、`0x8A1100` 等，全是聚合表/头读取，非 ctx 写）；
   - `#0xDF86` 命中 1 处 = `file 0x37DC78`（读者）。
2. **偏移可行性**：`0xAEAC > 0xFFF`，AArch64 `STR/STUR` 立即数无法直接编码该偏移；任何 app 写者必须先用 `movz/movk` 构造地址（同 1 的穷尽扫描）⇒ **app 内不存在任何写 `ctx+0xAEAC` 的指令序列** ◆。
3. **64-bit 字面量扫描**：`0x1_15C1708C`（PDbuf VA）与 `0x4_15C1708C`（PA）在
   - S5 app（36 MB）：**0 命中**；
   - S9 app `work/s9unpack/compress_pr.app.bin`：**0 命中**；
   - `work/rtos_from_program.bin`（1.73 MB）、`work/s5_program.bin`（16.67 MB）：**0 命中**；
   ⇒ **没有任何结构/表把该缓冲地址写进 DMA 编程面**（若有 app 侧 DMA 描述符，必以字面量出现）。
4. **ctx 基址引用面**：`0x1_15C0C1E0` 在 image 内出现 200+ 次，全部是 `.text` 内只读指针池（file `0x31AF98` 起，被 `adrp+ldr` 读取），**无 STR 写者**（全镜像扫描）⇒ ctx 本体也是外部构造/共享的。
5. **S9 对照**：S9 app 同样 0 命中 PDbuf 字面量 ⇒ 这不是 S5 特有缺失，而是**该缓冲本来就由 app 之外的组件管理**（与 ce_pas "S9 有传播写者、S5 缺失"结论不冲突：S9 写的是 `begin_in+0xC98` 配置，不是 PDbuf 地址）。

### 3.4 写者归属（◇，强推断）

**写者 = PAS/PD 生产侧（ISP/CE 统计输出链 + 事件调度方），非 compress_pr app。**

依据：
- ctx 对象位于 app 图像之外的共享 DRAM 区（`0x1_15C0C1E0`；app 图像范围仅 `0x1_1CA36000..0x1_1ECB2200`）；
- PD 回调 `0x3796E4/0x379738` 是**注册函数指针**（非直接 BL 调用；回调签名 `(frame, ?, ctx)`，ctx 由调用方传入）⇒ ctx 的数据在进入回调前已由生产侧写好；
- 该缓冲地址不出现在 app/RTOS 可执行镜像的字面量中 ⇒ 编程方（内核驱动/RTOS/CE 固件）用别的地址表达（如 `address_lsi` 物理地址描述符，见 §4.1-5）。

**写入频率/条件（◇）：**
- 频率 = **每个 PAS/PD 统计帧一次**（PAS 完成事件驱动；60p 时理论 60 Hz；`ctx+8` 随每次递增，故可当“生产侧是否仍在写”的计数器）；
- 硬条件 = ①`begin_in+0xB64 (sdc_pdaf_enable)` 使能、②`begin_in+0xC98.. pas[i].output_enable` 至少一路使能、③CE `pastop_ctrl->pd_pixel` 非 0（本模式有 PD 像素）、④PAS 设置函数 `Isp_common_StatPas` 判定 `enable_pas` 且未进 `TOUT_E_NOPASCB`（等不到 PAS 回调）状态；
- **app 侧链路（0x37DC50/0x38A620/0x37DCD0/0x37DE40）0 处 h/SDM/帧率判据**（◆ 逐指令）⇒ 60p 的断点只能在上述 ①–④。

### 3.5 谁分配 ring 新槽 / 推进写索引（○ 未闭环）

`0x37DCD0` 只更新 key 匹配的既存槽；`[0x1_15C8898C]` 首字节（写索引）在 app 内**未找到写者**（全镜像字面量槽 `0x1_1CDB3EC0/0x37DCF4/0x37DE50` 只有 LDR）。⇒ 两种可能：
(a) 槽分配/索引推进由**生产侧**（同 ctx 写者）完成 —— 则环里会预置 key，`0x37DCD0` 只做“刷新”；
(b) 位于尚未定位的 app 间接写路径（如从别的对象复制指针）。
本任务不展开；**O4 探针用“回调计数 + dedupe 变化”绕开该未闭环**（§5.2）。

---

## §4 CE PAS DMA / `pd_pixel` 配置点（回答任务 2）

### 4.1 配置点表（◆ 代码/串直读；实例活跃性 ◇/○）

| # | 配置面 | 字段/语义 | 代码/数据（file） | VA | PA | 等级 |
|---|---|---|---|---|---|---|
| 1 | 传感器读出使能 | `begin_in->macro_config.sro.sdc_pdaf_enable`（SRO SDC-PDAF 通路） | 偏移在 `0xD1DEA8–D1DED8` diff-dump 印证（138 §B1）；setter `0x5CC650` | `begin_in+0xB64`：`0x1_0F820B64` | `0x4_0F820B64` | ◆偏移/◇实例 |
| 2 | PAS 输出使能 | `output_data/stream_destination.pas[i].output_enable`（i=0..3，stride 0xC） | **唯一填充点** `0x7AD010`（一次性门 `[0x1_16D2F290+0x198]`，写 `+0xE60..+0xEA7` 含 `+0xE64/65`）；无 h/模式判据 | `begin_in` 视角 `+0xC98/CA4/CB0/CBC` → `0x1_0F820C98…`；`calc_in` 视角 `+0xE64…` 容器 `0x1_15D5FEF0+0xE64` | `0x4_0F820C98…`；`0x4_15D60D54…` | ◆偏移/◇h1v3 未配置 |
| 3 | CE PAS 顶层控制 | `CE_STAT_PAS_TOP_Ctrl`：`pastop_ctrl->pd_pixel`、`mode`、`pgain_mode`；串 `pastop_ctrl->pd_pixel = %d` | **file `0xAD0D90–0xAD0FBC`**；串 file `0x21713E6`；被 `Isp_common_StatPas`（file `0xCF04xx`，其中 `CF04D0→0xAD09C0`、`CF04E8→0xAD0BE0`、`CF0570→0xAD0D30`、`CF057C→0xAD2A10`）调用 | `0x1_1D506D90` | `0x4_1D506D90` | ◆代码/◇值 |
| 4 | SRO/SDC PD 像素几何 | `ce_imgpipe_sro_sdc_pdaf_iq_set_area`；`IntervalH/V` 与 `ldiv/hmix` 耦合；h/h2 在 `0xA13C94` 读 | file `0xA13800–0xA140xx`（138 §A3/§4.1 #5） | `0x1_1D449800…` | `0x4_1D449800…` | ◆代码（138） |
| 5 | **PAS DMA 描述符** | `write_pas_in->pas_info[pas_idx].{format, address_lsi, lineoffset_byte, size_pix}`；`address_lsi`=LSI/物理地址 → 这就是 CE PAS DMA 的目标/源描述符 | 串 file `0x1D20058`（138）/ `0x1D1B68A/0x1D0676D…`（本次扫描）；**写者 ○ 未定位** | 例：`0x1_1E8713E0` 型串区（`file+0x1CA36000`） | — | ◆串存在/○写者 |
| 6 | PAS 设置/回调状态机 | `Isp_common_StatPas`/`isp_common_SetPasSpt`；状态枚举含 **`TOUT_E_NOPASCB`（等不到 PAS 回调）**；串 `"PAS setting_enable %d"`、`"enable_pas_2nd_out: true, senStripNum: %d"` | file `0xCF04xx–0xCF16xx`；串 file `0x2193E7F/0x2184E58`（138 §B3） | `0x1_1D726400…` | `0x4_1D726400…` | ◆代码（138） |

> 换算脚注：ce_pas §2.1 中“`file 0x4D7020` ↔ VA `0x1_1D1E3020`”与本线性基址不一致（按本节约定应为 VA `0x1_1CF0D020`；同报告 `0x7AD010 ↔ 0x1_1D1E3010` 反而一致）。**本文全部地址按 `file + 0x1_1CA36000` 重算**；做 hook 描述符时以本表 PA 为准，不要混用旧报告 VA。

### 4.2 h1v3 / SDM10 下是否被配置（静态判定，◇）

- h1v3 七件套（`work/mode7/build_mode7.py`：SDM10、`map[10]`、TG(10,5994)、VdOut[10]、T0[46]…）**只改传感器/时序层**；本任务复核：它不触及 §4.1 的 1–6 任何一项（无相关字面量/门控改动）⇒ **CE 配置面保持出厂 60p 值**。
- 138 的结论（◆）：`pd_pixel` 是“本模式 PD 像素个数/格式”，**由上游读出模式给出；为 0 时 PAS 无输入**。h1v3 把传感器换成 SDM10/h=1 读出，但 **CE `pastop_ctrl` 没有随新的读出模式重填** ⇒ 传感器几何与 CE 期望不一致 ⇒ CE 不产（或产错）PD 数据。**与现状（`pdobj+0x98=1`、环空）一致，无冲突**。
- 138 的“CE 面积/PD 像素”结论**仍然成立且更具体**：不是“CE 硬件没能力”，而是 **`pd_pixel`/PAS 描述符没有被 h1v3 路径配置**（缺的是配置写入者，不是能力）。本任务将其从“静态推断”推进到**可验证探针**（§5）。
- 唯一新增分歧点（◇）：`begin_in+0xB64` 60p 录制期实测 = **2**（529 §32/§38），而 S9 传播写者写的是 **1**。故即便 O3 强制写 1，也要先确认“读到的 2 是否活跃实例 / 是否枚举值”（529 §35 未闭环，本任务不重复）。

---

## §5 O4 验证探针（回答任务 3）

### 5.1 前置与站点（全部沿用已实证模式，◆）

| 项 | 值 | 来源/验证 |
|---|---|---|
| hook 站点 | **file `0x33C444`**（`bl 0x1_1CDBF390` = AF 帧函数 `0x389390` 调用点），stock 字节 `d3 33 01 94` | v3.17/v3.23 实测 60p 录制中 seq=13881/288；字节复核 ✓ |
| hook VA/PA | VA `0x1_1CD72444` / PA `0x4_1CD72444` | 本节换算 |
| cave | **file `0x1DC0..0x2000`**（576 B，v3.23 已用 188 B；原始全零复核 ✓）VA `0x1_1CA37DC0` / PA `0x4_1CA37DC0` | 与 pdring 设计（0x1EA0）冲突时以本包为先，同一时间只装一个包 |
| 洞 | **VA `0x1_1A000000`**，样本区 `+0x100`：`+0x100` magic（v3.23=`0xE8E8`/`0xE8E9` 区分新包）、`+0x104` seq 自增 | v3.17/v3.23 既有约定 |
| 尾部 | 重放 `b 0x1_1CDBF390`（x30=0x1CD72448 等价原 `bl`） | v3.23 已验证 |
| 应用 | SMC 电源周期或快门（按 `TASK-PREFLIGHT` §2/§5）；**magic 最先写**；live 门禁读回 | 529 §37.3 |

### 5.2 两个包（单变量，分开发）

#### O4-A：AF 上下文采样（本任务核心；cave 每 AF 帧执行）

判据要从"AF 帧时刻"看共享 DRAM 的**最新值**，所以只采 ctx/begin_in/status 这些 v3.23 已证同上下文可读的窗口（**按 Tier 分批，一次只加 1–2 个新地址**）：

| Tier | 采样项 | VA | **PA** | 宽 | 期望/判读含义 |
|---|---|---|---|---|---|
| T0（已证） | magic/seq | `0x1_1A000100/104` | — | u32 | seq>0 ⇒ cave 执行（D0） |
| T0 | `begin_in+0xB64` sdc_pdaf_enable | `0x1_0F820B64` | **`0x4_0F820B64`** | u32 | 现状 2；O3 成功应=1 |
| T0 | 事件块 G1/G0/STATUS | `0x1_160B6654/58/6C` | **`0x4_160B6654/58/6C`** | u32×3 | G0 bit1（J1）：现状 0；O1 成功应=1 |
| T0 | `pdobj/status+0x98` | `0x1_15C89470` | **`0x4_15C89470`** | u32 | 现状 **1**；PD 通应=**6** |
| T0 | `pdobj/status+0x9C` | `0x1_15C89474` | **`0x4_15C89474`** | u32 | 0=建区成功 |
| T0 | B 对象镜像 `+0xE2C` | `0x1_1609374C` | **`0x4_1609374C`** | u32 | PAS 状态机内部镜像（≠描述符） |
| **T1（新）** | **`ctx+8` PD 帧序号** | `0x1_15C0C1E8` | **`0x4_15C0C1E8`** | u32 | 连续多帧采样递增 ⇒ 生产侧在写 ctx（CE 有产数据）；不变 ⇒ CE 未产/回调链断 |
| **T2（新）** | `ctx+0xAEAC` 首 16 B | `0x1_15C1708C` | **`0x4_15C1708C`** | u32×4 | 初值哨兵 `0xFF800000`（◇ ce_pas §5）；变化 ⇒ PD 数据落地 |
| **T2（新）** | `ctx+0xAEA4` 头 8 B | `0x1_15C17084` | **`0x4_15C17084`** | u64 | 帧号/W/H（W≤0x29、H≤0x4D、非 0 ⇒ 有效头） |
| **T3（新）** | `ctx+0xDF86` 覆盖图前 8 B | `0x1_15C1A166` | **`0x4_15C1A166`** | u64 | 全 0 ⇒ 无 PD 覆盖；非 0 ⇒ 有统计 |
| **T3（新）** | `begin_in+0xC98..` pas[0..3] | `0x1_0F820C98/CA4/CB0/CBC` | **`0x4_0F820C98…`** | u8×4 | 全 0 ⇒ 输出未配置（O2 未成/写错实例）；≥1 ⇒ 已配置 |
| T3 | `ctx+0x318` 活跃实例指针 | `0x1_15C0C4F8` | **`0x4_15C0C4F8`** | u64 | ==`0x1_0F820000` ⇒ begin_in 为活跃实例 |

> **禁止放进 AF 上下文 cave**：`ring base 0x1_0FD61E18`、`ring idx 0x1_15C8898C`、`dedupe 0x1_0FA3B424`——v3.18 正是加入 ring/idx 采样后整包 cave 未执行（529 §37.1，◇ 高置信=未映射），此教训必须在包设计里规避。ring 的观测改用 O4-B。

#### O4-B：回调上下文计数/取键（分开的独立包；可先于 O1–O3 单独跑）

三个入口 hook（均从未 patch 过，站点字节已复核 ◆）：

| 站点 | file / VA / PA | stock | 动作 |
|---|---|---|---|
| 快照入口 `0x37DC50` | `0x37DC50` / `0x1_1CDB3C50` / `0x4_1CDB3C50` | `f353bea9`（`stp x19,x20,[sp,#-0x20]!`） | 计数++；采 `x0`(ctx)/`x1`(dst) 写洞；重放 2 条 prologue → `b 0x1_1CDB3C58` |
| 发布入口 `0x38A620` | `0x38A620` / `0x1_1CDC0620` / `0x4_1CDC0620` | `f37bbfa9`（`stp x19,x30,[sp,#-0x10]!`） | 计数++；重放 stp → `b 0x1_1CDC0624` |
| **入环成功点** `0x37DDF4` | `0x37DDF4` / `0x1_1CDB3DF4` / `0x4_1CDB3DF4` | `20008052`（`mov w0,#1`） | 计数++；采 `x21`=frame（`[x21+0xAC]`=seq、`[x21+0x6C]`=key）、`x20`=slot（`[x20+4]`=slot key）写洞；重放 `mov w0,#1` → `b 0x1_1CDB3DF8` |

判读：
- `0x37DC50` 计数 **=0**，但 ctx+8 在推 ⇒ **生产侧在产数据、回调没被触发**（最关键的"CE 产了数据但没入环"证据）；
- `0x37DC50` 计数 >0、`0x37DDF4` 计数 =0 ⇒ **回调触发、快照/发布发生，但环槽无 key 匹配**（未分配新槽 / key 不同源）；
- `0x37DDF4` 计数 >0 ⇒ **确实写进了环**；其采到的 `slot_key==frame_seq` 即闭环证据；此时若 `pdobj+0x98` 仍 1 ⇒ AF 未消费。

> 站点执行仅当回调真的被调；安装后 60p 录制 10 s 读洞即可。三个 hook 同包会多 3 个 desc；若严格单变量，可只上 `0x37DDF4`（一个点同时回答"入环成功次数+slot key"）。

### 5.3 判据矩阵（O4-A + O4-B 联合；能区分任务要求的 3 种情况）

前置：`magic`/`seq` 有效（否则见 D0）。记：
`S=ctx+8`（u32 序列）、`AE=ctx+0xAEAC[0..3]`、`CM=ctx+0xDF86[0..7]`、`B64=begin_in+0xB64`、`C98=begin_in+0xC98..`、`PD=pdobj+0x98`、`N1=0x37DC50 计数`、`N2=0x38A620 计数`、`N3=0x37DDF4 计数`、`K3=0x37DDF4 采到的 slot_key/frame_seq`。

| # | 观测组合 | 判定 | 下一刀 |
|---|---|---|---|
| **D0** | seq==0 或 magic 不符 | cave 未执行（安装/取指残留/地址未映射） | 换洞/换 cave；先恢复旧 hook 再装 |
| **H1** | seq>0，`S` 连续多帧**不变**，`AE` 仍哨兵/全 0，`CM=0`，`N1=N2=N3=0`，`PD=1` | **CE 未产数据**（PAS 完成回调从未触发） | 走 §6 强制 CE 配置候选；先查 O1–O3 是否真生效（B64/C98 采样） |
| **H1b** | `S` 不变、`AE` 全 0，但 `B64`/`C98` 显示"配置成功" | 配置写了但 **CE/ISP 没消费**（时序或实例错） | 对照 `ctx+0x318` 实例；改写入时刻（§6 M1） |
| **H2** | `S` **递增**（生产侧在写 ctx），但 `N1=0` 或 `N2=0` | **CE 产了数据但未入环**：回调/快照链断（PAS 回调未触发、或 ctx 实例不同） | 查 PAS 回调注册面（`isp_common_StatPasCb` 0xD548xx）/ 查 `ctx+0x318` 实例；用 O4-B 单点确认 |
| **H2b** | `S` 递增、`N1>0`、`N2>0`，但 `N3=0`（且 dedupe 不更新） | **进了快照/发布，但环槽 key 不匹配**（0x37DCD0 不分配新槽；写索引不动） | 查"谁分配 slot/推 idx"（§3.5 ○）；对照 `[frame+0x6C]` 与 `[frame+0xAC]` 是否同源 |
| **H3** | `N3>0`（`K3` 显示 `slot_key==frame_seq` 或相邻帧），即已入环；但 `PD` 仍 1 或 `0x388100` 计数 0 | **入环但 AF 未消费**（PD 门/状态机侧） | 查 `0x38A020`→`status+0xC0`→`0x388100`（光圈门/覆盖图命中；529 §30 已证 30p 正常） |
| **OK** | 以上 + `PD` 变为 **6**（且 `0x388100` 调用>0） | **PD 链路通** | 收 O4；转 AF 行为验证 |
| **D1** | `ctx+0x318 != 0x1_0F820000` 且其 `+0xC98=0`（需二次间接读） | begin_in 实例不匹配（A/B/C/P 多实例），写对/读错 | 以 `ctx+0x318` 为准重选采样目标 |
| **D2** | `C98` 全 0 但 `S`/`AE` 正常 | 输出使能未配置——与 O4 矛盾则说明用的是另一实例 | 先做 O2 再复测 |
| **D3** | seq 增长但 `S` 为 0/不连续（跳变） | 帧号不同源/生产者重置（去重键失效） | 查 `ctx+8` 写者（生产侧） |

**三个目标场景的精确映射**（任务要求）：
1. **CE 未产数据** ⇒ H1/H1b（`S` 不增、`AE` 不变、三个计数全 0）；
2. **CE 产了数据但未入环（0x37DCD0 命中但 key 不匹配）** ⇒ H2/H2b（`S` 增、`N1/N2` 有、`N3=0`，`K3` 缺失）；
3. **入环但 AF 未消费（环 slot 有效但 0x388100 仍 0）** ⇒ H3（`N3>0`/`K3` 有，`PD`≠6）。

### 5.4 采样包构建注意（血泪规则，来自 TASK-PREFLIGHT §2/§5 + 529 §37）

1. **magic/seq 最先写并 `dc civac`**（v3.19 教训：应用瞬间半写 cave 会复位）；
2. **新地址一次只加一个**：T1（ctx+8）先单独跑一轮，确认 cave 正常执行后再 T2、T3；
3. **总指令预算**：v3.23 cave 188 B + ctx 三组（约 12 条 ldr/str ≈ 60 B）+ 余量 ≤ 576 B（cave 区上限）；若超，先砍 T3；
4. **不采样 ring/idx/dedupe**（v3.18 未映射教训）；
5. **回滚**：DRAM-only，断电即恢复原厂；live 门禁读回 cave/hook/洞清 0；
6. 与 pdring 的 0x1EA0 设计**互斥**（同一 cave 区），谁先装谁用。

---

## §6 若 O1–O3 后 CE 仍不产数据：最小强制 CE 配置候选（回答任务 4）

按"最小改动/最大信息量"排序；**一次只上一个**，且每个都先过 O4-A 判据。

| # | 候选 | 改什么（file/字段） | 依据 | 判据（若成立） | 风险 |
|---|---|---|---|---|---|
| **M1（首推）** | **把 O2/O3 的写从"AF 帧 hook"移到"ISP 统计调用上下文"** | 在 `Isp_common_StatPas` 入口（file `0xCF0400` 函数区；VA `0x1_1D726400` 附近）或其调用点 hook，每次调用前写 `begin_in+0xC98..=S9 值`、`+0xB64=1` | ce_pas §3.2（S9 写者语义）/§5（PAS 设置读 begin_in+0xC98）；O2/O3 在 AF 帧时刻写，可能晚于 ISP 读配置的时点 | O4-A 的 `C98` 在 ISP 调用时=1；随后 `ctx+8`/`AE` 变化 | 中：写共享 DRAM 可能与生产者竞争；写错值只影响图像/对焦（DRAM 可逆） |
| **M2** | 强制 `begin_in+0xB64=1`（若 O3 失败） | cave 每帧写 `0x1_0F820B64=1`（O3 原案） | 529 §35（setter 守卫/双实例）；ce_pas §3.2 | 采样 `S`/`AE` 变化 | 低（纯 DRAM）；但 §4.2 的"2 语义"未闭环，可能无效 |
| **M3** | 强制 CE `pd_pixel` 非 0 | 在 `CE_STAT_PAS_TOP_Ctrl` 填充函数族（file `0xAD0D90–0xAD0FBC`）或 `Isp_common_StatPas` 调用它之前，写 `pastop_ctrl->pd_pixel=<30p 等效值>` | 138 §B4：`pd_pixel`=0 ⇒ PAS 无输入；该函数族由 `Isp_common_StatPas` 调用（◆ 本任务新证） | `AE`/`CM` 出现非 0；`PD`→6 | **高**：字段偏移/合法值/`pd_type` 字节序未知（○），写错可能触发 `"Invalid pd_type"`/`"PD statistics parameter error"`，最坏录制裁断（DRAM 可逆，重启恢复）；**不建议作为第一发** |
| M4 | 改 PAS DMA 描述符 `address_lsi` | 定位 `pas_info[].address_lsi` 写者（本任务 ○）后改指到 ctx+0xAEAC 的 PA | §4.1-5；若描述符本该指向该缓冲而没指，改对即通 | `AE` 变化 | 高：需要先闭环写者，否则盲改；`address_lsi` 是物理地址，填错 DMA 写飞（可能破坏其他内存）⇒ 必须最后做、且仅 DRAM 目标 |
| M5（不推荐） | 改 SRO/PAS 模式索引走 30p 配置 | 找 60p 视频请求构造器（ce_pas §4 缺项 1，○）替换 mode | 138 §A/B | 图像/对焦可能通但视频模式错 | 高：行为面大、可能破坏 60p 录制本身 |

**时序结论（本任务新增，重要）**：O1–O3 的 cave 挂在 `0x33C444`（AF 帧函数，60 Hz），而 **CE/PAS 配置的读取方是 ISP 请求/统计调用**（`Isp_common_StatPas`，每视频帧）。两者不一定同相；若配置在 ISP 读之后才写，就永远读不到。**M1 的"把写移到 ISP 调用上下文"比在 AF 帧上下文反复写更可能生效**，且不引入新值——只改时序，风险低于 M3。

---

## §7 证据等级（回答任务 5）

| 结论 | 等级 | 依据 |
|---|---|---|
| `0x37DC50` = `dst+0xB0←ctx+0xAEAC(0x30D8)`、`dst+0x3188←ctx+0xDF86(0x30B)`、`dst+0xA8←u16[ctx+0xC1F84]`、`dst+0xAC←u32[ctx+8]`，无模式判据 | **◆** | 逐指令直读 |
| `0x38A620` = 双缓冲 `ctrl(0x1_15C21A70)` 发布 + 尾调 `0x37DCD0`；`0x37DCD0` 只更新 key 匹配槽、不分配/不推 idx | **◆** | 逐指令直读 + 与 pdring §1.4/1.5 一致 |
| PD 回调 v1/v2（`0x3796E4`/`0x379738`）先 `0x37DC50` 再发布/入环；v2 还调 `0x38A020` 并置 `F+0x706 bit4` | **◆** | 逐指令直读 |
| `ctx+0xAEAC` 布局 = 2×0x186C（20 B 头+779×8 B），覆盖图 779 B，帧序号在 `+8` | **◆** | 尺寸分解 + 指令直读 |
| **app 内无 `ctx+0xAEAC` 写者**（编码级穷尽） | **◆** | MOVZ/MOVN 全镜像扫描 + 偏移可行性 + 64-bit 字面量扫描（0 命中）+ ctx 基址只读池 |
| 写者 = 生产侧（ISP/CE+事件调度），频率=每 PAS 帧，条件=§3.4 ①–④ | **◇** | 共享 DRAM/回调函数指针架构 + 负证明（无法直接看到 RTOS/CE 侧代码；相关字面量 0 命中） |
| ring 槽分配/写索引推进点 | **○** | app 内未找到索引写者（全镜像字面量槽只有 LDR） |
| CE 配置点 = `begin_in+0xB64`、`begin_in+0xC98..`/`calc_in+0xE64..`、`CE_STAT_PAS_TOP_Ctrl.pd_pixel`、`pas_info[].address_lsi`、`Isp_common_StatPas` | **◆ 代码/串存在**；**◇ h1v3 未配置**；**○ `pd_pixel` 运行期值/`address_lsi` 写者** | file/字符串直读 + 138 §B |
| `0xAD0D90` 函数族由 `Isp_common_StatPas`（file `0xCF04xx`）调用 | **◆** | BL 直读（`CF04D0→0xAD09C0` 等） |
| 与 138 "CE 面积/PD 像素"结论一致（pd_pixel 由读出模式给出；h1v3 未重填 ⇒ 不产 PD） | **◇** | 138 ◆ 代码 + 本任务静态判定 |
| 探针站点与 cave 可执行性（`0x33C444` 60p 热、cave 0x1DC0 全零） | **◆**（历史实测）/✓（字节复核） | v3.17/v3.23 真机 seq + 本任务 byte 断言 |
| O4 判据矩阵能区分三种场景 | **◇**（设计级，需真机一轮验证） | 逻辑覆盖 + 历史采样通道有效性 |

---

## §8 未闭环与下一步（诚实标注）

1. **`pas_info[].address_lsi` 写者 ○**：这是 CE PAS DMA 的唯一"物理地址编程面"；找到它 = 完全闭环 `ctx+0xAEAC` 写者。建议下一轮纯离线：全镜像搜 `address_lsi`/`lineoffset_byte` 的**结构填充函数**（从写 `format/size_pix` 的立即数站点反推，串只是打印器）。
2. **ring 槽分配/写索引推进 ○**：若确由生产侧完成，则"环空"可能只是"生产侧没写"，与 ctx 写者同一根因；建议 O4-B 的 `0x37DDF4` 计数先判定。
3. **`pd_pixel` 运行期值与 h1v3 下的值 ○**：静态无法判定；只有 hook `Isp_common_StatPas`/`0xAD0D90` 采样其入参结构才知。**不放进 O4 第一批**（新上下文风险）。
4. **`begin_in+0xB64=2` 语义 ○**：维持 529 §35 未解状态；O4-A 的 `B64` 采样是继续观测，不是结论。
5. **多实例**：ctx(`0x1_15C0C1E0`)/begin_in(`0x1_0F820000`)/ctrl(`0x1_15C21A70`)/聚合表(`0x1_15C22500`) 的活跃对应关系，仍需 `ctx+0x318` 指针采样（T3）确认。
6. **`0x37D310` 精确目标**：`[0x1_1CDB34C0]=ring base`、`[0x1_1CDB34C8]=0x1_1DF36C00`；它是否就是"PD 数据初值哨兵 0xFF800000"的来源，◇ 待专文；不影响 O4 判据。

---

## 附：地址速查（本任务全部按 `VA = file + 0x1_1CA36000`、`PA = VA + 0x3_00000000`）

```
# 链路代码
快照        0x37DC50  VA 0x1_1CDB3C50  PA 0x4_1CDB3C50
环更新      0x37DCD0  VA 0x1_1CDB3CD0  PA 0x4_1CDB3CD0   （入环成功点 0x37DDF4 VA 0x1_1CDB3DF4 PA 0x4_1CDB3DF4 stock 20008052）
双缓冲发布  0x38A620  VA 0x1_1CDC0620  PA 0x4_1CDC0620
环查找      0x37DE40  VA 0x1_1CDB3E40  PA 0x4_1CDB3E40
PD wrapper  0x38A020  VA 0x1_1CDC0020  PA 0x4_1CDC0020
回调 v1/v2  0x3796E4 / 0x379738  VA 0x1_1CDAF6E4 / 0x1_1CDAF738
AF 帧函数   0x389390  VA 0x1_1CDBF390
hook 站点   0x33C444  VA 0x1_1CD72444  PA 0x4_1CD72444（stock d3330194）
cave        0x1DC0    VA 0x1_1CA37DC0  PA 0x4_1CA37DC0（0x1DC0..0x2000 全零 576 B）
洞          0x1_1A000000（样本 +0x100 magic / +0x104 seq）

# 共享对象
ctx            0x1_15C0C1E0  PA 0x4_15C0C1E0
  ctx+0x8      0x1_15C0C1E8  PA 0x4_15C0C1E8   u32 PD 帧序号
  ctx+0x6C     0x1_15C0C24C  PA 0x4_15C0C24C   u32 ring key
  ctx+0x318    0x1_15C0C4F8  PA 0x4_15C0C4F8   u64 活跃实例指针
  ctx+0xAEA4   0x1_15C17084  PA 0x4_15C17084   u64 头（帧号/W/H）
  ctx+0xAEAC   0x1_15C1708C  PA 0x4_15C1708C   u32×(0x30D8/4) PD 主数据
  ctx+0xDF86   0x1_15C1A166  PA 0x4_15C1A166   u8×0x30B 覆盖图
  ctx+0xC1F84  0x1_15CCE164  PA 0x4_15CCE164   u16
status/pdobj   0x1_15C893D8  PA 0x4_15C893D8
  +0x98        0x1_15C89470  PA 0x4_15C89470   u32 需 ==6
  +0x9C        0x1_15C89474  PA 0x4_15C89474   u32 0=建区成功
  +0xC0        0x1_15C89498  PA 0x4_15C89498   u64 ←0x38A068 写入 (0x37DE40 结果)
ctrl 双缓冲    0x1_15C21A70  PA 0x4_15C21A70   [0]=cur [8]=next
聚合表         0x1_15C22500  PA 0x4_15C22500   stride 0xE2B8（≠ctx，勿混用）
begin_in       0x1_0F820000  PA 0x4_0F820000
  +0xB64       0x1_0F820B64  PA 0x4_0F820B64   u8 sdc_pdaf_enable
  +0xC98..     0x1_0F820C98/CA4/CB0/CBC  PA 0x4_0F820C98..  u8 pass[0..3].output_enable
calc_in 容器   0x1_15D5FEF0  PA 0x4_15D5FEF0   +0xE64 = 0x1_15D60D54 / PA 0x4_15D60D54
ring base      0x1_0FD61E18  PA 0x4_0FD61E18   （AF 上下文疑未映射，勿在 0x33C444 cave 采）
index          0x1_15C8898C  PA 0x4_15C8898C   u8 写索引
dedupe         0x1_0FA3B424  PA 0x4_0FA3B424   u32 最近入环帧号
事件块         0x1_160B6654/58/6C  PA 0x4_160B6654/58/6C
B 状态机镜像   0x1_16092920+0xE2C = 0x1_1609374C  PA 0x4_1609374C

# CE 配置点
CE PAS top ctrl  file 0xAD0D90–0xAD0FBC  VA 0x1_1D506D90  PA 0x4_1D506D90
Isp_common_StatPas file 0xCF04xx         VA 0x1_1D726400  PA 0x4_1D726400
PAS 输出描述符填充 file 0x7AD010         VA 0x1_1D1E3010  PA 0x4_1D1E3010
SRO/SDC PD 几何 file 0xA13800–0xA140xx  VA 0x1_1D449800  PA 0x4_1D449800
pd_pixel 串      file 0x21713E6          VA 0x1_1E8713E6
```

**未改动任何 `analysis/`、`HANDOVER/` 既有文件；未连相机/USB、未写固件/NAND；本文件新增。**

*（o4-ce-data 完）*
