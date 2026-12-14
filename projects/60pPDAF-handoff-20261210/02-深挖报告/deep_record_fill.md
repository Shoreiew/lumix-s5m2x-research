# deep-record-fill · BeginCapturingFrame 记录构建链、begin_in 构建者、+0xC98 填充与 S9 对照

> 子代理 `deep-record-fill`，2026-12-10 09:46–10:2x（时间盒 60 min），**纯离线**：
> 只读 `work/compress_pr_app.bin`（S5M2X V2.7 / MC8223X，36,160,000 B，VA 基址 `0x1_1CA36000`）与
> `work/s9unpack/compress_pr.app.bin`（S9 V2.1 / MC8259，36,127,440 B，VA 基址 `0x1_1C336000`）及既有报告；
> **未连相机、未跑模拟器、未写任何字节** ⇒ 无上机动作，不涉 `lumix_test_gate`/台账。
> 换算：**file = VA − 图像基址**；PA = VA + `0x3_00000000`。
> 等级：**◆ 指令直读可复核**｜**◇ 多源自洽强推断**｜**○ 未闭环**。
> 产物：`work/s9port/open/deep_record_art/scan_fn.py`（函数级扫描）与 `verify_fill.py`（本报告全部关键事实一键复核）。

---

## 〇、结论先行（先看 6 条，含 2 条对上级前提的修正）

1. **◆ BeginCapturingFrame 调用链已逐指令闭合**：
   `7 个函数/8 个提交点` → thunk **`0x8CB110`**（13 条，尾 `b`）→ **`ISP_BeginCapturingFrame` = file `0xD3B080`** →
   `memset(记录,0,0x22B8)`（`0xD3B4EC` 尺寸、`0xD3B518 bl memset`）→ **`memcpy(记录, 调用者 plan, 0xD20)`（`0xD3B51C–0xD3B528`）** →
   End `0xD3F920` 在 `0xD40650 add x19,x24,#0xC98`、`0xD40680 str x24,[param,#0x40]`、`0xD40A1C` 起 4×0xC 读 pas。
   Begin 的唯一调用者就是 thunk（`0xD3B080` ← `0x8CB140 b`）；End 唯一调用者 = thunk `0x8CB210`（←`0x8CB220 b`）。

2. **★ 修正一：`begin_in` 的 `+0xC98/CA4/CB0/CBC` 在 S5 里“有非零写者”，上级前提“S5 全镜像没有非零直接写 +0xC98 ⇒ 缺结构拷贝/转换层 +0x20 平移”不成立（读法有漏）。**
   写者 = **构建者 `0x89BE60`**：它把 plan 的 `+0xBDC` 子结构当基址（`dest`），循环 `0x89BFEC–0x89C004`：
   `add x0,x19,#0xbc` → `ldrb w2,[x1],#1`（`x1=ctx+0x3C`）→ `strb w2,[x0]` → `stp wzr,wzr,[x0,#4]` → `add x0,x0,#0xc`，
   即写 **`dest+0xBC = plan+0xC98`、`+0xC8=+0xCA4`、`+0xD4=+0xCB0`、`+0xE0=+0xCBC`**（终点 `dest+0xEC=plan+0xCC8`）。
   因为源地址是**指针算术**而非 imm12 `#0xC98`，此前的“按立即数 0xC98 全镜像扫描”扫不到它（`strb w2,[x0]` 的 imm=0）。

3. **★ 修正二：`+0xC98` 的值不是从 sysconf 兄弟块 `+0xC78` 拷来的，也没有任何 `+0xC78→+0xC98` 转换缺失；它的真正来源是 EEPROM `eep_fix+0x188D8` 的 bit13 取反。**
   - S5 写者 1：`0x89F898` `eor x1,x0,#0x2000; ubfx w1,#0xD,#1` → `strb w1,[sp+0x194..0x197]` = `capture_ctx(sp+0x158)+0x3C..0x3F`（在派发器 **`0x89F2A0`** 内）；
     该函数 `0x89F2C0` 先 `memset(sp+0x158,0,0x1638)`，`0x89FDE0` 用 `x0=sp+0x158` 调 capture main `0x89C0E0`；
   - S5 写者 2：`0x8ABC2C` 同模式 → `sp+0x4E4..0x4E7` = `capture_ctx(sp+0x4A8)+0x3C..0x3F`（在 `0x8ABA90` 内）；
   - capture main `0x89C0E0` 的 `0x89C524 bl 0x89BE60(x0=ctx=x19)`，构建者读 `ctx+0x3C`（`0x89BFB0 add x1,x20,#0x3c`）。
   - 官方 `eep_fix+0x188D8 = 0x0713`（bit13=0）⇒ `!bit13 = 1` ⇒ **4 路 pas 输出使能都写 1**（与 529 §41.2 模拟器活跃实例 `+0xC98/CA4/CB0/CBC=1` 一致）。
   - 因此 **S5 sysconf 旧布局（pas@`+0xC78`）与 begin_in 新布局（pas@`+0xC98`）之间的 0x20 差异，不在 begin_in 填充路径上**；`+0x20 平移缺失` 不是该字节的缺失机理。

4. **◆ 但是：8 个 Begin 提交点里只有 `0x89C558`（fn `0x89C0E0`）调用构建者 `0x89BE60`，其余 7 个提交点的 plan 对象 `+0xC98..+0xCC8` 全为 0。**
   构建者另有第 2 个调用点 `0x8ABFBC`（fn `0x8ABA90`），但它填的是**调用者 fn `0x8AC050` 的栈对象 `sp+0x360`**（`0x8AC0B0 memset 0xD20`、`0x8AC0E4 x1=sp+0x360` 传入），该对象随后交给**另一 ISP API `0xD52FE0`**（fn `0xD52FE0..0xD546D0`，7 KB；调用者仅 `0x8AC114`/`0x8B7E38`）——**不是 BeginCapturingFrame 的 8 个提交点之一**。
   | 提交点 | 所在函数 | plan 对象 | 构建者/填充 | `plan+0xC98/CA4/CB0/CBC` |
   |---|---|---|---|---|
   | `0x89C558` | `0x89C0E0` capture main（VdOut 请求链） | `sp+0x930` | memset 0xD20 + **`bl 0x89BE60`**（`0x89C524`）+ `0x8CB5A0` 填 +0xB30..+0xCE4 | **1/1/1/1**（来自 ctx+0x3C = !eep bit13）◆ |
   | （不在 8 点内）`0x8ABFBC` | `0x8ABA90`（坐标换算 caller B；guard+body） | 调用者 fn `0x8AC050` 栈 `sp+0x360`（`0x8AC0B0` memset 0xD20） | **`bl 0x89BE60`**（`0x8ABFBC`）→ 对象交 **`0xD52FE0`**（非 BeginCapturingFrame） | **1/1/1/1**，但去向另一 API ◆ |
   | `0x8AC3EC` | `0x8AC310` | `sp+0x9C0`（`0x8AC5F4` memset 0xD20） | 手填 +0xB00/B08/BC8/BD0/C28..C38/D04 | **0（memset 后全 0，无 writer）** ◆ |
   | `0x8ACC78`/`0x8AD07C` | `0x8ACBB0`（显示提交 path A，w0=0xB/C/D） | `sp+0x6E0` | 手填 +0xB00/B04/B08/BC8..BD8/BE0..BFC/C28..C38/D04 | **0** ◆ |
   | `0x8AF18C` | `0x8AEF60`（唯一调用者 `0x375A64`，AF 模块区） | `sp+0x310`（`0x8AF114` memset 0xD20） | 手填 +0xAF8/B00/B04/B0C/BA4/BA8/BD8/C04/C24/C28/D04 | **0** ◆ |
   | `0x8B3F7C` | `0x8B3840`（still，“sfw_front_module_still_isp_capturing.c”） | `sp+0xC60` | **自有循环 `0x8B3EF8–0x8B3F20`** 从 param `+0x77/78/79/7A` 写 +0xC98/CA4/CB0/CBC | 源 param 被 `0x8B3078–0x8B3084` 清 0 ⇒ **0** ◆（pas_writers §④） |
   | `0x8B63A0` | `0x8B6160` | `sp+0x720`（`0x8B6298` memset 0xD20） | 手填 +0x…（无 +0xC98 写者） | **0** ◆（本轮回扫 sp+0x13B8/13C4/13D0/13DC 零命中） |
   | `0x8B700C` | `0x8B6D60` | `sp+0xA50`（`0x8B6F08` memset 0xD20） | 手填 +0x…（无 +0xC98 写者） | **0** ◆（sp+0x16E8/16F4/1700/170C 零命中） |

   **Begin/End 成对关系（◆ BL/B 全镜像扫描）**：End thunk `0x8CB210` 的调用者 = `0x89AF98`(fn `0x89AF30`)、`0x8AC888`(`0x8AC310`)、`0x8ACDD4`(`0x8ACBB0`)、`0x8B41DC`(`0x8B3840`)、`0x8B6918`(`0x8B6160`)、`0x8B71B8`(`0x8B6D60`)。
   ⇒ **完整 Begin↔End 捕获周期只有 5 条，全部来自“不填 pas”的函数**；唯一填 pas 的 Begin 路径 `0x89C0E0` 在函数内**没有 End**（Begin-only 的长生命周期记录），`0x8ABA90` 的填 pas 对象去往另一 API `0xD52FE0`（亦无 End）。
   这就是“记录构建层”真正的可疑缺口：**60p 每帧统计所读的活跃记录，若来自这 5 条 Begin↔End 周期之一，则 `+0xC98=0`、入口门必 ret**；若来自 `0x89C0E0` 的一次性提交，则 `+0xC98=1`。**必须用 L0 运行期采样判定（§八）**。

5. **◆ S9 与 S5 在 begin_in 填充链上同构，不是“S9 有、S5 缺”**：
   | 环节 | S5 | S9 |
   |---|---|---|
   | 提交 thunk | `0x8CB110`（13 条 0x34 B，尾 `b`；x1=plan, x2=outblock） | `0x8F4080`（0x6C B 双出口：`0x8F40B8 bl Begin` / `0x8F40E8 tail b Begin`，语义同） |
   | BeginCapturingFrame | `0xD3B080`，记录 **0x22B8**，`memcpy 0xD20` @`0xD3B528` | **`0xD59F80`**，记录 **0x22C8**（`0xD5A3F4 mov x2,#0x22c8`），`memcpy 0xD20` @`0xD5A430` |
   | Begin 调用点 | 8 点 / 7 函数 | 8 点 / 8 函数（`0x8C51A0/0x8D5E30/0x8D6790×2/0x8D8B20/0x8DD3A0/0x8DFEB0/0x8E0AD0`） |
   | begin_in 构建者 | **`0x89BE60`** | **`0x8C4ED0`**（逐指令同构） |
   | 构建者调用者 | `0x89C524`（fn `0x89C0E0`）、`0x8ABFBC`（fn `0x8ABA90`） | `0x8C55FC`（fn `0x8C51A0`）、`0x8D5AE4`（fn `0x8D5570`） |
   | 构建者读 ctx 的 pas 源 | `ctx+0x3C..0x3F`（`0x89BFB0`） | **`ctx+0x5C..0x5F`**（`0x8C5058 add x1,x19,#0x5c`） |
   | eep bit13 站点 | `0x89F898`（fn `0x89F2A0`→ctx `sp+0x158`, 写 `sp+0x194`）、`0x8ABC2C`（fn `0x8ABA90`→ctx `sp+0x4A8`, 写 `sp+0x4E4`） | `0x8C944C`（fn `0x8C85C0`→ctx `sp+0x160`, 写 `sp+0x1BC`）、`0x8D5714`（fn `0x8D5570`→ctx `sp+0x4E0`, 写 `sp+0x53C`） |
   | eep 源/极性 | `eep_fix+0x188D8` bit13，`!bit13` | 同 |
   ⇒ **S9 的“sysconf 对齐 +0xC98”与 begin_in 填充无关**；两机 begin_in 的 pas 都来自同一条 EEPROM bit13 链。S9 差异只在记录尺寸 `+0x10`、ctx 字段偏移 `+0x20`、以及 Begin 后附加的 outblock 填充分支。

6. **◇ `+0xB64` 字段：记录构建层不写它。** 7 个提交函数均无 `plan+0xB64` 写者（memset 0 ⇒ 记录 `+0xB64=0`）。它的静态写者只有两类：
   ① **sdc setter `0x5CC650`**：`0x5CC674 ldr x1,[x3,#0x6B8]=0x1_0F810000` → `add x1,x1,#0x10,lsl#12` → **`0x5CC67C strb w0,[x1,#0xB64]`** 写**静态 begin_in 模板 B `0x1_0F820000+0xB64`**（同函数 `0x5CC688` 写 `A(0x1_16092920)+0x6000+0x998` 镜像、`0x5CC6A0/6A4` 清 `B+0xB65/A+0x999`）⇒ A↔B 镜像对 `A+0x998 ↔ B+0xB64`；
   ② **sen/sro 填充族 `0x107A8D0`**：`0x107A944 str w3,[x0,#0xB64]`，`x0=[lit]+index*0x2000`，同函数写 `+0xB60/B64/B68/B6C`（529 §二 的 `begin_in+0xB54..B60` 区）。
   529 §45.1 真机/§41.2 模拟器采到的 `begin_in+0xB64=2/1` **不可能**来自 8 个栈 plan（它们恒 0）⇒ 该采样点所指实例要么是静态模板 B 面、要么是 `0x107A8D0` 填的其它实例 —— **这正是 L0 必须用 `[ctx+0x318]` 指针而不是“固定面”来判定实例的原因**。

---

## 一、历史遍历（六道门①，本轮离线）
实读：`work/s9port/open/deep_instance_base.md`（§〇/§二/§四/§五）、`work/s9port/open/deep_ce_isp.md`、`work/s9port/open/deep_s9_request.md`、
`analysis/534-60pPDAF底层逻辑全链与最早断点-20261210.md`（§一/§八/§九）、`analysis/529-60pPDAF三层补丁改动单-20261209.md`（§33/§41.2/§45.1–45.3/§46）、
`work/s9port/pas_writers.md`（§③/§④/§⑦）、`work/s9port/g4_instance.md`（§④/§⑤/复核补遗）、`work/chain/VIDEO_CHAIN.md`（§2.1/§2.2/§6）、`work/chain/DISP_CHAIN.md`（§2.3/§2.4）。

| 症状/地址 | 历史结论 | 已证伪? | 与本例异同 |
|---|---|---|---|
| `BeginCapturingFrame` 记录池 + `memcpy(记录,调用者栈,0xD20)` | g4_instance §④/§⑤；534 §九（◆） | 未证伪，本轮逐指令复核 ◆ | 同址；本轮补“调用者 plan 对象具体地址与构建者” |
| S5 无“非零直接写 +0xC98” ⇒ 缺转换层/+0x20 平移 | deep_instance_base §〇-7/§四；534 §九.3（◇） | **本轮证伪（读法漏扫）**：写者存在，但是 `strb w2,[x0]` 指针算术；来源=eep bit13 | 同址；改为“6/8 提交路径缺调用构建者” |
| H1：instance=`0x1_0F81F000`、写 +0xC78 读 +0xC98 = 真 bug | deep_s9_request §4.4（◇强） | 前提已由 deep_instance_base 削弱；本轮再降：begin_in 填充根本不走该块 | 同题；0x20 问题仅在 sysconf 克隆结构，不在记录链 |
| S9 sysconf 已对齐 +0xC98、S5 未对齐 | o3_propagation/534 §八.4（◆） | 未证伪（结构层事实） | **但该对齐与 begin_in pas 填充无关**（本轮 ◆ 对照） |
| 真机视频期 `begin_in+0xC98=1`、`+0xB64=2` | 529 §45.1–45.3（◆采样） | 未证伪；**本轮给出解释**：值为 1 可由 eep bit13→构建者产生，值 2 只能来自静态模板 B/sen 填充族，“begin_in”采样实例未锚定（529 §41.2 自警） | 同题；L0 必须锚定 `[ctx+0x318]` |
| 60p 最早断点 = 视频请求 `P+0xE64=0` | 534 §一/§八（◆） | 未证伪 | 与本轮不冲突：记录层 gate 与请求层位是两根独立门 |
| `0x8B3840` 静照构造器 pas 源参数恒 0 | pas_writers §④（◆） | 未证伪 | 本轮补：它是 5 条 Begin↔End 周期之一 |

---

## 二、BeginCapturingFrame 调用链（S5，◆ 逐指令）

```
7 个提交函数 / 8 个提交点
   x0=锁 id(忽略)  x1=plan 对象(0xD20)  x2=outblock(0x108, 几何块)
        │  bl 0x8CB110
        ▼
thunk 0x8CB110（VA 0x1_1D301110；13 条；字节入口 F353BEA9）
   0x8CB114 mov x19,x1 ; 0x8CB118 mov x20,x2
   0x8CB11C/120/124 adrp/ldr/ldr w0=[0x1_1D301148] 锁对象首字
   0x8CB12C bl 0x1CA3656C（S_656c 加锁）
   0x8CB130/134 mov x1,x20 ; mov x0,x19
   0x8CB140 b 0x1D771080          ← 尾调用
        ▼
ISP_BeginCapturingFrame = file 0xD3B080（VA 0x1_1D771080；函数体 0x48A0 B）
   0xD3B0E0  mov x2,#0xAE8
   0xD3B0E4  add x1,x20,#0x10
   0xD3B0EC  bl memcpy               ; 局部 sp+0x1A8 ← plan+0x10, 0xAE8
   0xD3B0F0  mov x2,#0x108
   0xD3B0F4  add x1,x20,#0xBDC
   0xD3B0FC  bl memcpy               ; 局部 sp+0xA0 ← plan+0xBDC, 0x108
   0xD3B10C  bl 0xDF49A0             ; 命令号 w19（决定池）
   ...按命令号选 5 个池之一（0xD3F860/868/870/878/880 字面量）、
      0xD3B3B4 ldrb w2,[x24,#0x2B0] 找空槽
   0xD3B4EC  mov x2,#0x22B8          ; 记录尺寸
   0xD3B4F8  mov w1,#0
   0xD3B514  mov x0,x23              ; x23 = 池 + idx*0x22B8
   0xD3B518  bl memset               ; memset(记录,0,0x22B8)
   0xD3B51C  mov x2,#0xD20
   0xD3B520  mov x1,x20              ; plan
   0xD3B524  mov x0,x23              ; 记录
   0xD3B528  bl memcpy               ; ★记录 = plan 前 0xD20 B（含 +0xC98）
   0xD3B53C  stp w0,w19,[x21]        ; outblock[+0]=request_id, outblock[+4]=process_id
        ▼（RTOS/CE 侧处理；End）
ISP_EndCapturingFrame = file 0xD3F920（VA 0x1_1D776920）
   0xD3F97C/0xD3FA0C ldr w22,[param,#4]      ; process_id
   0xD3FA10 ubfx x24,w22,#0x10,#4            ; index
   0xD3FA14 ubfx w22,w22,#0x14,#8            ; type→池
   0xD3FE94/0xD3FF64 umaddl x24,w24,#0x22B8,xpool
   0xD40650  add x19,x24,#0xC98               ; x19 = 记录.pas[0]
   0xD40668  add x28,x24,#0xCC8               ; 4×0xC 终点
   0xD40680  str x24,[param,#0x40]            ; ★记录指针写入 param+0x40
   0xD40A1C  ldrb w0,[x19]  ; 0xD40A24 ldr x0,[param,#0x90] ; 0xD40A2C add x19,#0xC ; loop ×4
   0xD40D20  strb wzr,[x24,#0x22B0]           ; 释放占用位
        ▼
统计分派器 0xDC9F00：0xDCA3AC ldr x0,[x19,#0x40] ; 0xDCA3B0 str x0,[x20,#0x318]
        ⇒ 消费者 Isp_common_StatPas 0xCEEE80 读 [ctx+0x318]+0xC98/CA4 = 记录 pas 使能
```

---

## 三、begin_in 结构构建者（◆，S5）

### 3.1 构建者 `0x89BE60`（函数 `0x89BE60..0x89C0E0`，VA `0x1_1D2D1E60`）
- **参数**：`x0=ctx`（capture_ctx 或等价上下文对象）；`x1`（辅助指针）；`w2`（模式/状态值）；**`x3=dest`**。
- 调用点 A（capture main `0x89C0E0`，`0x89C518–0x89C524`）：
  `x0=sp+0x930`（plan B）→ `x3=x0+0xBDC`（dest=B+0xBDC）→ `x0=x19`（capture_ctx）→ `bl 0x89BE60`。
  即 **dest 是 plan 内部 `+0xBDC` 子结构**；构建者写 `dest+0 .. dest+0x105`，然后 pas 循环写 `dest+0xBC/+0xC8/+0xD4/+0xE0` = **plan+0xC98/CA4/CB0/CBC**。
- 调用点 B（`0x8ABA90`，`0x8ABFB8–0x8ABFBC`）：`x0=sp+0x4A8`（该函数局部 capture_ctx），`x3=x23+0xBDC`，其中 **`x23` = 本函数入参 `x1`**（由调用者 fn `0x8AC050` 传 `sp+0x360`，非本地栈），同语义；填好的对象之后交 `0xD52FE0`。
- **pas 循环（`0x89BFEC–0x89C004`，word 原字节）**：
  `60f20291 add x0,x19,#0xbc` ｜ `22144038 ldrb w2,[x1],#1` ｜ `02000039 strb w2,[x0]` ｜ `1ffc0029 stp wzr,wzr,[x0,#4]` ｜ `00300091 add x0,x0,#0xc` ｜ `1f0003eb cmp x0,x3` ｜ `61ffff54 b.ne`
  ⇒ 4 条 `{u8 output_enable=ctx+0x3C+i; +1..+3 保持 memset 0; +4..+0x0B 显式清 0}`。

### 3.2 被写字段表（plan 对象；dest=+0xBDC 子结构；◆ 逐指令）
| plan 偏移 | 构建者写? | 源 | 备注 |
|---|---|---|---|
| `+0xC98` pas[0].output_enable | **是**（`dest+0xBC`） | `ctx+0x3C` | 4 路同一来源字节 |
| `+0xCA4` pas[1] | **是**（`dest+0xC8`） | `ctx+0x3D` | 同上 |
| `+0xCB0` pas[2] | **是**（`dest+0xD4`） | `ctx+0x3E` | 同上 |
| `+0xCBC` pas[3] | **是**（`dest+0xE0`） | `ctx+0x3F` | 同上 |
| `+0xC9C/C A0` 等邻域 | 否 | — | memset 0 |
| **`+0xB64`** | **否** | — | memset 0；记录 `+0xB64=0`（§五） |
| `+0xB00/B04/B08` | 否（此构建者）；`0x8CB5A0` 写 `+0xB30/B A4/B A8/B B4/B B8/+0xCE4`；`0x1D2D1D10` 填 `+0xB08..` | — | 与 pas 无关 |
| `+0xBC8/BD0/BD8` | 否（调用者直接写） | `sp+0x14F8/1500/1508` | 见 `0x89C508–0x89C514` |
| `+0xD04` | 否（调用者写 1，`0x89C550`） | — | “有效”类标志 |

### 3.3 `ctx+0x3C..0x3F`（pas 源）从哪来（◆）
| 机 | 站点 | 目标 | 计算 |
|---|---|---|---|
| S5-A | `0x89F898`（fn `0x89F2A0` 派发器） | `sp+0x194..0x197` = `capture_ctx(sp+0x158)+0x3C..0x3F` | `eor x1,x0,#0x2000; ubfx w1,w1,#0xD,#1` ← `[x23+0x8D8]`，`x23=[0x1D2D6430]+0x18<<12` = `eep_fix+0x188D8` |
| S5-B | `0x8ABC2C`（fn `0x8ABA90`） | `sp+0x4E4..0x4E7` = `capture_ctx(sp+0x4A8)+0x3C..0x3F` | 同上 |
- 官方 `eep_fix+0x188D8 = 0x0713` ⇒ bit13=0 ⇒ **写 1**；该路径无 h/SDM/帧率判据 ⇒ **pas 使能值对所有视频模式相同**（◆”。
- 529 §41.2 模拟器实测活跃实例 `+0xC98/CA4/CB0/CBC=1` 与此完全吻合（◇ 因果已可解释）。

---

## 四、8 个提交点的成立路径与 plan 对象（◆）
（表见 §〇-4；End/`Begin↔End` 配对见该节）
- **8 个 Begin 提交点里填 pas 的只有 1 个**：`0x89C558`（capture main `0x89C0E0`，VdOut 请求 type 0x66/0x67/0x68；上游 `0x8402F0→0x89F2A0→0x89FDE0`，见 VIDEO_CHAIN §2.1）。
- 第二个构建者调用点 `0x8ABFBC`（fn `0x8ABA90`，坐标换算 caller B）填的是调用者 `0x8AC050` 的栈对象，随后调 `0xD52FE0`；`0xD52FE0` 与 BeginCapturingFrame/记录池的关系**本轮未闭环（○）**。
- **不填 pas 的 5 条完整 Begin↔End 周期**：`0x8AC310`、`0x8ACBB0`、`0x8B3840`(still)、`0x8B6160`、`0x8B6D60`。
- 其中 `0x8B3840` 是**唯一有“pas 意图”但不填 1** 的路径：它从 param `+0x77/78/79/7A` 填 pas，而 param 由 `0x8B2D90` 初始化时 `+0x70..+0x7B` 全部 `strb wzr` 清 0（`0x8B3078/7C/80/84` 是 pas 四个），此后无写者（pas_writers §④ ◆）⇒ still 的 pas 恒 0。
- `0x8B6160/0x8B6D60` 的 plan 基址本轮定位：`sp+0x720` / `sp+0xA50`（`0x8B6224`/`0x8B6E58 add x20,sp,#…`），pas 槽 sp 偏移 `0x13B8/13C4/13D0/13DC`、`0x16E8/16F4/1700/170C`，**逐点回扫 0 命中** ⇒ memset 后无 writer（◆）。

---

## 五、`+0xB64`（sdc_pdaf_enable 类）字段（◆/◇）
- **记录构建层不写**：8 个 plan 对象 memset 0xD20 后无 `plan+0xB64` 写者；Begin `memcpy(记录,plan,0xD20)` 原样带入 ⇒ **栈 plan 来源的记录 `+0xB64=0`**。
- 静态写者：
1. `0x5CC67C strb w0,[x1,#0xB64]`（sdc setter `0x5CC650`；`x1=[file 0x5CC6B8]=0x1_0F810000` + `0x10<<12` = `0x1_0F820000`）⇒ **模板 B `0x1_0F820000+0xB64`**，与 `0x5CC688 写 A+0x6000+0x998` 成镜像对（A=`0x1_16092920`）。官方 eep 值下该字节=2（`A+0x998=2`）——与 529 §45.1 真机 `begin_in+0xB64=2` 完全一致。
2. `0x107A944 str w3,[x0,#0xB64]`（fn `0x107A8D0`，sen/sro 填充族；`x0=[lit]+idx*0x2000`，同函数写 `+0xB60/B64/B68/B6C`）⇒ 另一类运行期实例。
- **判读**：真机 `+0xB64=2` 说明 529 §45 采样到的 “begin_in” 是**模板 B 面或同类实例**，不是 `BeginCapturingFrame` 池记录（池记录=plan 拷贝，`+0xB64=0`）。若 L0 采到 `[ctx+0x318]` 且其 `+0xB64=0`，说明活跃记录确实来自 8 个栈 plan 之一 → §〇-4 的“不填 pas”问题成立；若 `+0xB64=2`，则实例是静态模板族，问题不在记录构建层。

---

## 六、S9 ↔ S5 对照（◆ 逐指令；表见 §〇-5）
要点补充：
- S9 Begin `0xD59F80` 记录 0x22C8（比 S5 大 0x10），但 `memcpy 0xD20` 前缀相同 ⇒ **pas 相对偏移 +0xC98 不变**（S9 End 读点未逐指令确认，○ 但前缀布局由 memcpy 决定 ◇）。
- S9 Begin 在 memcpy 后附加：`0xD5A434 add x3,x21,#0x10; 0xD5A438 add x2,x21,#8; 0xD5A43C add x1,x21,#9; 0xD5A440 ldr w0,[x20]; 0xD5A444 stp w0,w19,[x21]; 0xD5A448 bl 0x1D05F460`（outblock 附加填充）；S5 对应位置是 `0xD3B534–0xD3B544 stp/ bl 0x1D741010`（几何块）——**两机在此处分叉为不同子函数，但都不碰 pas**。
- S9 构建者 `0x8C4ED0` 与 S5 `0x89BE60` 逐指令同构（除 ctx 源偏移 `+0x5C` vs `+0x3C`、`+0xE8` vs `+0xC8` 的取数 getter 不同）。
- **结论**：S9 并非“在另一环节填 +0xC98”；它与 S5 用同一种构建者。真正差别在**哪条提交路径在录制期活跃**，以及 S9 的视频请求构造层另有 `0x67DCD0` 对 sysconf 块 `+0xC98` 写 `0x13` 的独立意图（534 §八.4，与本链并行）。

---

## 七、最小语义修正点与模式条件化（离线改动单；上机前必须另过六道门）

> 前提：**L0（§八）先判定 60p 的活跃记录来自哪条提交路径**。以下为“若/则”，禁止盲改。

| 情形 | 最小修正点 | 改动形态 | 模式条件化位置 |
|---|---|---|---|
| **L0 判定活跃记录来自 `0x89C0E0`（即 `+0xC98=1`）** | **不改记录层**；缺口在请求层（534：`P+0xE64=0`）与 CE 使能 | 按 534 L1（`0x847A30` 后写 `P+0xE64=1`+影子 `+0x1EEC`）/ 534 §8.5 H1/H2 | 534 §8.5：`SDM==10 && 59.94`（h 读出点 `0x8AE478`/`0x9823D0`）；**不得**在记录层加全局写 |
| **L0 判定活跃记录来自 5 条不填 pas 的 Begin↔End 路径之一** | 在**该路径的 plan 构建末尾、`bl 0x8CB110` 之前**补 4 字节（与该路径同源的 mode/ctx 值），或改其 memset 后槽位 | 建议 `bl cave`（替换一条既有指令；cave 写 `plan+0xC98/CA4/CB0/CBC`），文件偏移候选见下表 | **记录构建层 7 个提交函数逐指令无 h/fps/SDM 读（◆）⇒ 该层没有模式判据**；条件必须由 cave 外部采样（`h==1 && fps>=50`，h 取 `0x8AE478` 读出点；或 `record/ctx+0x16C`，见注）实现。**不门控 = 全模式生效，禁止**。 |

> **免费 4 B 槽（◆ 重要）**：8 个提交点前都有一条 `mov w0,#1/#2`，而 thunk `0x8CB110` 在 `0x8CB11C–0x8CB124` 用 `[0x1_1D301148]` 锁对象首字**重新装载 w0**（`0x8CB124 ldr w0,[x0]`）⇒ 调用者的 w0 **是死参数**，该 4 B 指令可直接换成 `bl cave`（cave 里写 plan+pas 后 `ret`，无需恢复 w0），回滚=写回 4 B。**cave 本身必须按 ROADMAP 台账选“原始全零 + 从未执行”区（六道门⑤），且本单一切改动上机前必须重新过 `lumix_test_gate`。**

**候选注入点（每函数的 plan 基址 + pas 槽 sp 偏移 + 最近可替换指令；◆ 全部逐指令核对）**
| 函数 | plan 基址 | pas sp 偏移（C98/CA4/CB0/CBC） | 最近 patch 位点（file / 原指令） |
|---|---|---|---|
| `0x8AC310` | `sp+0x9C0`（`0x8AC5F4 memset 0xD20`） | `0x1658/1664/1670/167C` | `0x8AC3E8 mov w0,#2`（`0x8AC3EC bl 0x8CB110` 前一条） |
| `0x8ACBB0` | `sp+0x6E0` | `0x1378/1384/1390/139C` | `0x8ACC74`/`0x8AD078 mov w0,#2`（两处提交前） |
| `0x8AEF60` | `sp+0x310`（`0x8AF114 memset 0xD20`） | `0xFA8/FB4/FC0/FCC` | `0x8AF178 mov w0,#2`（`0x8AF18C bl` 前） |
| `0x8B6160` | `sp+0x720`（`0x8B6298 memset 0xD20`） | `0x13B8/13C4/13D0/13DC` | `0x8B6398 mov w0,#2`（`0x8B63A0 bl` 前） |
| `0x8B6D60` | `sp+0xA50`（`0x8B6F08 memset 0xD20`） | `0x16E8/16F4/1700/170C` | `0x8B7004 mov w0,#1`（`0x8B700C bl` 前） |
| `0x8B3840`（still，**不应为 60p 录像所用**，若 L0 证明相反再议） | `sp+0xC60` | `0x18F8/1904/1910/191C` | 源侧 `0x8B3078/7C/80/84 strb wzr`（param pas 硬清 0） |

> 注（模式条件化）：`record+0x16C` 在提交函数里以 `ldrh wX,[ctx+0x16C]` 形式出现（`0x8AC390`/`0x8ACC38`；`ctx=x19+0x10`/`x21+0x10`），是**请求上下文**里的 u16 字段；534 曾把它列为流 id 候选。它与 h/fps 的映射关系本轮未闭环（○）——**必须 L0 采样 h1v3/30p/APS-C60p 三组值后再写条件式**，不许直接假定。
> 记录层 **禁止**：无条件把 5 处 `strb #0xC78` 改 `#0xC98`（deep_instance_base §五 F1，已论证低收益高影响）；硬置 `[ctx+0x318]+0xC98=1`；改消费者 `Isp_common_StatPas`/`setSenConfig`（denylist 精神）。

---

## 八、验证判据（L0 只读探针；全部“录制中采样”，禁止事后读 DRAM）

**重点看的 3 个字段（按优先级）**：
1. **`[ctx+0x318]`（每路统计 ctx 的活跃 begin_in 指针）** —— 同时读 **`ctx+8`**（PD 帧号）：
   - `[ctx+0x318]` 本身用于判断“记录实例归属”（池地址区间 `0x1_17B5E848…`）与“是否与模板 B/其它实例相同”；
   - `ctx+8` 用于区分 **没触发 / 触发了没生效 / 生效被清**（0 恒定 ⇒ CE/PAS 未产数；增长 ⇒ 数据面已通）。
   PA 采样式：`0x4_17CDA6F8 + ch*0xA18 + 0x318`（S5；S9 = `0x4_17AF4AC0 + ch*0x13B8 + 0x318`）。
2. **该记录 `+0xC98` / `+0xCA4`（+`CB0`/`CBC`）** —— StatPas 入口门；判读：全 0 ⇒ 该活跃记录来自“不填 pas”的提交路径（§〇-4）；=1 ⇒ 门通过，缺口在请求/CE 层（534）。
3. **该记录 `+0xB64`（u8/u32 低字节）** —— 实例族判别：**0** ⇒ 栈 plan 拷贝（Begin↔End 周期记录）；**2** ⇒ 静态模板 B/sen 填充族实例（则 529 §45 的采样点不是活跃记录，需重锚）。**这是唯一能拆开“值=1 是构建者填的还是模板面固有的是”的字段。**

**辅助（建议同包采集，用于定位提交路径）**：
- thunk `0x8CB110` 命中计数 + 入口 `x1`（plan 指针）+ 返回地址（`0x8CB13C` 后的 LR）：命中即 1 次 Begin；LR ∈ {`0x89C558`,`0x8AC3EC`,`0x8ACC78`,`0x8AD07C`,`0x8AF18C`,`0x8B3F7C`,`0x8B63A0`,`0x8B700C`} 可**直接判定 60p 走哪条提交路径**（最省事、最决定性）。
- End thunk `0x8CB210` 计数与 LR（∈ 上表 6 个调用者）：确认哪条 Begin↔End 周期在录制期反复执行。
- `ctx+0x318` 指向记录的 `+0xBDC` 子结构读数：与构建者写入值对照，验证记录确由 `memcpy(plan,0xD20)` 带入。
- 正对照：同包 30p 跑一遍，确认 `ctx+8` 增长/门通过（验证观测链本身）。

---

## 九、未闭环（○）
1. **活跃记录与提交路径的运行期配对**：8 个 Begin 提交点中唯一填 pas 的 `0x89C0E0` 无 End；5 条 Begin↔End 周期均不填 pas；`0x8ABA90` 填 pas 的对象去往 `0xD52FE0`（另一 API，与记录池关系 ○）。谁在为 60p 每帧统计提供 `[ctx+0x318]` 记录 = **只能 L0 采样**（§八 thunk LR 方案）。
2. `0x89AF30`（End-only 函数）与哪条 Begin 配对：静态未见同函数 Begin（○）。
3. `record+0x16C` 的语义与 h/fps 的映射（模式门控输入）未闭环。
4. `0x8B6160`/`0x8B6D60` 的 plan 对象是否有**间接**的 pas 拷贝（如整块 memcpy 自身来源）：本轮只证明“本函数内无 pas 槽写者”，未逐块追溯其所有输入（○）。
5. S9 End 侧记录 `+0xC98` 读点未逐指令复核（本次只落实 Begin/构建者；前缀布局由 `memcpy 0xD20` 同偏移推定 ◇）。
6. **`0xD52FE0`（fn 7 KB，调用者仅 `0x8AC114`/`0x8B7E38`）的功能/下游**：它接收 `0x8ABA90` 填好 pas 的 plan 对象；是否最终把该对象写进同一 5 池记录、从而成为统计消费对象 = ○。

---

## 十、可复跑
```bash
source work/mac/env.sh; cd "$LUMIX_ROOT"
# 本报告全部关键事实一键复核（调用链/BL、构建者循环、eep bit13、S9 对照）
.venv-mac/bin/python work/s9port/open/deep_record_art/verify_fill.py
# 任意函数：列出 BL 目标、0xD20/0x22B8/0x13B8 尺寸点、sp 相对 store（找 plan 字段）
.venv-mac/bin/python work/s9port/open/deep_record_art/scan_fn.py s5 0x8AC310 0x8ACA20
```
产物：`work/s9port/open/deep_record_art/{verify_fill.py,scan_fn.py}`；本报告即为其输出的人工整理版。
**边界声明**：纯离线静态分析；未上机、未跑模拟器、未写任何字节、未调用 `lumix_test_gate`（无上机动作）。所有运行期数值均引用 529 §41.2/§45.1–45.3 的历史记录并标注来源，不是本轮新实验。
