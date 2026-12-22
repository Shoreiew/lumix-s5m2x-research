# DEEP-GEOM-P2 · record desc rec2/rec3（`+0x50/+0x68`）的 `+0x10/+0x14` 源字段映射 与 最后一个数据补丁（P2）

> 子代理 `deep-geom-p2`，2026-12-10 23:5x–00:4x（时间盒 40 min，**纯离线**：只读
> `work/compress_pr_app.bin`（S5M2X V2.7 / MC8223X，36,160,000 B，sha256 前 16 `75a4946f2b762f0b`）、
> `work/mode7/m7_payload.bin`/`m7.json`、`analysis/542`、`work/s9port/probe/v79/*` 与既有报告；
> **未连相机/USB、未跑模拟器、未写任何固件字节**）。
> 换算：**file = VA(截 32 位) − `0x1CA36000`**（= `0x1_1CA36000` 低 32 位）；PA = 完整 VA + `0x3_00000000`。
> 反汇编 capstone 5.0.7。等级：**◆ 指令/字节直读可复核｜◇ 强推断｜○ 未闭环（须运行期）**。

---

## 〇、一页结论（给 lead）

1. **rec2/rec3 的 `+0x10/+0x14` 没有独立的 SDM 偏移**：它们与 rec0/rec1 的 `+0x10/+0x14` **同源**——
   都来自 SDM 描述符的 **`+0xA2` / `+0xB0`（u16，零扩展成 u32）**，只是走 `0x7F26F0` 里**第二组带门的写点**
   （file `0x7F28CC–0x7F28F0`，门 `0x7F28AC–0x7F28C8`）。逐指令见 §一/§二。
   ```
   第 1 路（0xCEF054）：msg+0x30/34/48/4C → 本地 desc+0x4C/50/64/68 → [门1 0x7F2884] I+0x0C/2×I+0x0C/I+0x28/2×I+0x28
   第 2 路（0xCEF080）：msg+0x60/64/78/7C → 本地 desc+0x7C/80/94/98 → [门2 0x7F28CC] I+0x0C/2×I+0x0C/I+0x28/2×I+0x28
   I+0x0C = SDM+0xA2（u16→u32）；I+0x28 = SDM+0xB0（u16→u32）
   ```
   ⇒ **两路 helper 检查的是同一对 SDM 字段**：`SDM+0xA2 == SDM+0xB0`（及 2× 冗余对）。
2. **对照验证（◆ 静态直读，24 项描述符全表）**：库存描述符里 **只有 id {1,12,13,23} 的 `+0x8E=1`**，
   它们全部 `+0xA2==+0xB0`（1/12/13 = 4/4，23 = 4/4）⇒ 两路 helper 都过；
   h1v3 canonical（`m7_payload[0:192]`）= `8/13` ⇒ 第 2 路必 `ret 3`；**P1 后 `8/8` ⇒ 静态预测第 2 路必 `ret 0`**。
   ⇒ **"P1 后第 2 路仍 3"在静态链上不可解释**：不存在"另一组 SDM 字段"可补。
3. **§八 P1 的"修好第 1 路"不是 P1 生效的证据**：pre-P1 的 v7.9 真机已能到 `0xCEF084`（60p T1 +9278），
   说明 **P1 之前 helper1 就已 `ret 0`**，即 **门 1 未写（`I+0x40≤1`）⇒ msg+0x30..=0 ⇒ trivially 0**。
   P1 只改 SDM10 → helper1 结果不会变。**全部真机数据与"P1 从未到达运期被消费的那份描述符"自洽**。
4. **P2 精确补丁（唯一有静态依据的数据补丁）= 把 P1 的 2 个 u16 写进 canonical payload**（boot 期通道），
   因为 `work/mode7/m7_payload.bin` 现在仍是 **pre-P1 值**（`+0xB0=0D 00`、`+0xB2=08 00`）；真机上的 8/4 只是
   devmem3 运行期直写、**没有落在 payload 里**。见 §五 表：
   `0x20C4010: 0D 00→08 00 (2 B)`、`0x20C4012: 08 00→04 00 (2 B)`。
   **不碰其它任何字节** ⇒ 不破坏 helper1/CheckInterval（改后 `A2=B0=8`、`A4=B2=4`，两处等式都成立）。
5. **风险/未闭环**：① 若 P2 后 w0 仍 3，则被消费的描述符不是 canonical SDM10 实例（运行期副本/另一 id/门时序），
   给出 1 次只读判据（§六）可直接区分；② `+0xA2/+0xB2` 的物理语义（PAS interval 像素周期）仍 ◇；
   若 helper 过但 PD/画面异常，第二单变量是抄本机原生 h1v3 SDM23 的 `4/4/4/4`。
6. **第二生产链已定位（◇，本轮新增，供 §六 排查用）**：视频帧生产路径
   `0x8B3840 → 0x8B34D0(desc=sp+0x390) → 0x8AF4B0(建 input struct) → 0x7F26F0 @0x8B3620`，
   随后 `0x8B4924` 调 builder `0x8CBDA0`（x5=desc）、`0x8B4980` 调 veneer `0x8CB1B0`（`b 0xD4BB90`）写
   `record+0x1C68`。它的 drive 描述符解析走**第二条解析器** `0x84D510`（`id=table[[x19+0x28]]`，
   表 file `0x20A2370`；再经 `0x982930` 同一张 24 项 id→desc 表），input struct 的 SDM 字段映射与
   `0x89B560` **逐字段相同**（§三）⇒ 即使走这条链，`+0xA2/+0xB0` 仍是唯一源。

---

## 一、record desc 布局与 builder 拷贝映射（◆ 指令直读）

`builder 0x8CBDA0`（由 monitor `0x89C0E0` 的 `0x89E8E0` 调用；另一条路径 `0x8B4924` 同函数）：
```
0x8CBDC4  mov x2,#0x120 ; w1=0 ; x0=x6=msg ; bl memset          ← msg = x6
0x8CBDE4  w0=[x23];  str w0,[x19]        ; msg+0x00 = x1[0]
0x8CBDEC  w0=[x23,#4]; str w0,[x19,#4]   ; msg+0x04 = x1[4]
0x8CBDF0  strh w24,[x19,#8]              ; msg+0x08 = u16 x3
…（msg+0x88+i*0x20 pas_info 4 项）
0x8CBE98  add x0,x19,#0xC  ; 0x8CBE5C add x1,x20,#0x28 ; 0x8CBE58 mov x2,#0x78
0x8CBE9C  bl memcpy                      ; ★ memcpy(msg+0xC, local_desc+0x28, 0x78)
0x8CBEA0… msg+0x108=desc+0xA0、+0x10C=desc+0xA4、+0x110=desc+0xA8、+0x114=desc+0xAC、
          +0x118..0x11B = byte desc+0xB0..+0xB3
```
⇒ **msg = local_desc + 0x1C**（msg+0xC ↔ desc+0x28）。4 条 strip record 的 `+0x10/+0x14`：
| record | msg 偏移 | 本地 desc 偏移 | helper 参数 |
|---|---|---|---|
| rec0 | `msg+0x30/+0x34` | `desc+0x4C/+0x50` | 第 1 路 x3/x4 |
| rec1 | `msg+0x48/+0x4C` | `desc+0x64/+0x68` | 第 1 路 x5/x6 |
| **rec2** | **`msg+0x60/+0x64`** | **`desc+0x7C/+0x80`** | **第 2 路 x3/x4** |
| **rec3** | **`msg+0x78/+0x7C`** | **`desc+0x94/+0x98`** | **第 2 路 x5/x6** |

---

## 二、`0x7F26F0` 的两组带门写点 + `0x89B560` 的 input struct 映射（◆）

### 2.1 `0x7F26F0`：写 `desc+0x7C/0x80/0x94/0x98` 的全部指令（第 2 路唯一写者）
```
门 2（file 0x7F28AC–0x7F28C8）：
  0x7F28AC  ldr x0,[x2,#0xc70]  ; x2=adrp 0x1D228000 → u64@file 0x7F2C70 = 0x1_0F870000 = G
  0x7F28B0  add x0,x0,#0x4000
  0x7F28B4  ldrh w0,[x0,#0x1c10]  ; = u16[G+0x5C10]
  0x7F28B8  cmp w0,#1 ; b.eq skip ; ★门：G+0x5C10 == 1 → 不写
  0x7F28C0  ldr w0,[x20,#0x48]    ; I+0x48
  0x7F28C4  cmp w0,#1 ; b.ls skip  ; ★门：I+0x48 ≤ 1 → 不写
写（file；x20=I，x19=local desc）：
  0x7F28CC/0x7F28D0  w0=[I+0x0C];               str w0,[desc+0x7C]   ; rec2+0x10
  0x7F28D4/0x7F28D8  w0=[I+0x0C]; add w0,w0,w0; str w0,[desc+0x80]   ; rec2+0x14 = 2×
  0x7F28E0/0x7F28E4  w0=[I+0x28];               str w0,[desc+0x94]   ; rec3+0x10
  0x7F28E8/0x7F28EC  w0=[I+0x28]; add w0,w0,w0; str w0,[desc+0x98]   ; rec3+0x14 = 2×
（对照 门 1 / 第 1 路：0x7F2860–0x7F28A8，G+0x5C10 同门 + I+0x40>1，写 desc+0x4C/0x50/0x64/0x68，源同为 I+0x0C/2×/I+0x28/2×）
```
`I+0x40=0x37BD40()`、`I+0x48=0x37BD70()` 是运行期 getter（`0x389F70`，`u32[*(0x389F98)+(5*w1+w0)*4+4]`），
决定**哪一组被写**（◆ 偏移、◇ 运行期值）。

### 2.2 `0x89B560` 的 input struct（`sp+0x174`）与 SDM 源字段（◆）
| I 偏移 | 写点（file） | 源 |
|---|---|---|
| `+0x00/+0x01/+0x02` | `0x89B74C/750/754/758/75C` | SDM `+0x8E / +0x8A / +0x8B`（字节） |
| `+0x04/+0x08` | `0x89B770/778` | u16 SDM `+0x9E / +0xA0` |
| **`+0x0C`** | **`0x89B780 ldrh [sp,#0x124]` → `0x89B784 str [sp,#0x180]`** | **u16 SDM `+0xA2`** |
| `+0x10` | `0x89B788/78C` | u16 SDM `+0xA4` |
| `+0x14/+0x18` | `0x89B790/798` | u16 SDM `+0xA8 / +0xAA`（跳过 `+0xA6`） |
| `+0x20/+0x24` | `0x89B7A0/A8` | u16 SDM `+0xAC / +0xAE` |
| **`+0x28`** | **`0x89B7B0 ldrh [sp,#0x1D4]` → `0x89B7B4 str [sp,#0x19C]`** | **u16 SDM `+0xB0`** |
| `+0x2C/+0x30/+0x34` | `0x89B7B8/C0/C8` | u16 SDM `+0xB2 / +0xB6 / +0xB8`（跳过 `+0xB4`） |
| `+0x3C/+0x40/+0x44/+0x48` | `0x89B7D0–0x89B7E8` | `0x37BD20()=1 / 0x37BD40() / 0x37BD30()=1 / 0x37BD70()` |
| `+0x4C..+0x58` | `0x89B7F4–0x89B810` | caller sp+0x118 的 16 B VdOut plan |
（`sp+0x124 = sp+0x120+4`，`sp+0x120` 由 `0x978300` 从 SDM `+0x9E..+0xAB` 拷入；`sp+0x1D4 = sp+0x1D0+4`，`sp+0x1D0` ← SDM `+0xAC..+0xB9`。）

### 2.3 最终映射表（◆，回答任务 1）
| helper 第 2 路 | record desc | 本地 desc | 写点(file) | input struct | SDM 源字段 | 宽度 |
|---|---|---|---|---|---|---|
| `*x3` = A | `+0x60` | `+0x7C` | `0x7F28CC/D0` | `I+0x0C` | **SDM+0xA2（u16 零扩展 u32）** | u32 值 |
| `*x4` = B | `+0x64` | `+0x80` | `0x7F28D4/D8` | `2×I+0x0C` | **2×SDM+0xA2** | u32 值 |
| `*x5` = C | `+0x78` | `+0x94` | `0x7F28E0/E4` | `I+0x28` | **SDM+0xB0（u16 零扩展 u32）** | u32 值 |
| `*x6` = D | `+0x7C` | `+0x98` | `0x7F28E8/EC` | `2×I+0x28` | **2×SDM+0xB0** | u32 值 |

⇒ `ret 3 ⟺ SDM+0xA2 != SDM+0xB0`（第 1 路/第 2 路同条件；2× 冗余对等价）。

---

## 三、第二条生产链（◇ 本轮新增；用于 §六 排查"被消费的描述符实例"）

视频帧生产函数 `0x8B3840`（frame 0x1980；caller `0x89A868/0x89AC98/0x8A09EC/0x8981xx`）：
```
0x8B3870  x23 = sp+0x390 ; 0x8B3880/90 memset(sp+0x390,0,0x2D8)     ← 本地 desc
0x8B3938  bl 0x84D510(idx=[x19+0x28], &sp+0x760)                     ← drive 描述符解析器 #2
            0x84D510: id = u32[*(file 0x7F2C70? no: 0x1D283520→file 0x84D520)=0x1_1EAD8370][idx*4]
                      → veneer 0x978230 → 0x982930(id,&ptr)（同一张 24 项 id→desc 表 file 0x20C4320）
0x8B3CAC  bl 0x8B34D0(x7=sp+0x390)
            0x8B34D0: 0x8B3614 bl 0x8AF4B0(desc=[sp+0x760], VdOut=sp+0xE8, I=sp+0xD4)
                      ※ 0x8AF4B0 的 I 字段映射与 §2.2 逐字段相同（+0x0C←SDM+0xA2 @0x8AF508、+0x28←SDM+0xB0 @0x8AF538）
                      0x8B3620 bl 0x7F26F0(I=sp+0xD4, desc=x21=sp+0x390)
0x8B4154  cbnz w1,0x8B48F4（= 4 个 enable 字节任一非 0）
0x8B48F4… 0x8B4924 bl builder 0x8CBDA0(msg=[global+0xB20]+0x5E8, x5=desc(sp+0x390)…)
0x8B4980  bl veneer 0x8CB1B0（b 0xD4BB90）→ memcpy(record_pool+w1*0x22B8+0x1C68, msg, 0x120)  @0xD4BCCC
```
⇒ 两条链的 record desc 都经同一个 builder/同一组 SDM `+0xA2/+0xB0`；**没有第三组字段**。
两链唯一差别是 drive 描述符的索引来源（`[ctx+0x1B0]` vs `table[[x19+0x28]]`）——若 §六 判据显示 w0 仍 3，
优先查"这条表把 60p 指到了哪个 id / 哪个实例"。

---

## 四、对照 SDM 验证（◆ 镜像直读 + 公式）

`helper` 值 = (`A,B,C,D`) = (`SDM+0xA2`, `2×+0xA2`, `SDM+0xB0`, `2×+0xB0`)；`ret 3 需 B≠0 且 (A≠C 或 B≠D)`。
| 描述符（模式） | file | `+0x8E` | `+0xA2` | `+0xA4` | `+0xB0` | `+0xB2` | 第 2 路预测 | 真机/实证 |
|---|---|---|---|---|---|---|---|---|
| SDM1（30p full id1） | `0x20C31E0` | 1 | 4 | 12 | 4 | 12 | **0（过）** | 30p w0=0（v7.9） |
| SDM13（APS-C 60p id13） | `0x20C41A0` | 1 | 4 | 12 | 4 | 12 | **0（过）** | APS-C 60p 有 PDAF |
| SDM12（id12，stock） | `0x20C40E0` | 1 | 4 | 12 | 4 | 12 | **0（过）** | — |
| SDM23（本机原生 h1v3 id23） | `0x20C3420` | 1 | 4 | 4 | 4 | 4 | **0（过）** | — |
| h1v3 canonical（pre-P1） | `0x20C3F60` ← `m7_payload[0:192]` | 1 | **8** | 4 | **0x0D** | 8 | **3（不过）** | 60p w0=3 |
| h1v3 canonical（P1 后） | 同上 | 1 | **8** | 4 | **8** | 4 | **0（应过）** | **真机仍 3 ⇒ 矛盾** |
| SDM10 stock（24 项表中 id10） | `0x20C3F60` 原厂 | 0 | 0 | 0 | 0 | 0 | 0（trivial） | — |
> 24 项表中 `+0x8E=1` 的只有 id {1,12,13,23}，全部 `+0xA2==+0xB0`；其余 20 项全 0（trivial 过）。
> 库存里**不存在**任何"第 2 路会 3"的描述符 ⇒ 真机 60p 的 3 只能来自 **h1v3 canonical 数据实例**。

**P2 推论**：既然第 2 路的源 = 第 1 路的源 = `+0xA2/+0xB0`，则"P2 = 把 SDM10 的 `+0xA2/+0xB0` 对齐"就是
**已做过的 P1**；`m7_payload.bin` 仍是 pre-P1（`0D 00/08 00`）⇒ **P2 的作用是把 P1 固化进 payload（boot 期通道）**，
让视频链在 boot/模式装载时读到的实例就是 8/8，而不是等 devmem3 运行期再写（且证明 P1 是否真的到达实例）。

---

## 五、P2 补丁（精确偏移 / 原值 / 新值 / 字节数）★

目标：`SDM10`（canonical h1v3 192 B 件），基址 file **`0x20C3F60`**；payload 内偏移 `0x00..0xBF`。
**原值取自 `work/mode7/m7_payload.bin` 当前字节（◆ 已核对：`m7_payload[0xB0:0xB4] = 0D 00 08 00`）**。

| # | 字段 | file 偏移 | payload 偏移 | 原值（m7_payload 当前） | 新值 | 字节数 | 语义 |
|---:|---|---|---|---|---|---|---|
| P2-1 | SDM `+0xB0`（B 块 interval_h） | **`0x20C4010`** | `0xB0` | **`0D 00`**（u16=13） | **`08 00`**（u16=8） | **2** | rec3+0x10 = C |
| P2-2 | SDM `+0xB2`（B 块 interval_v） | **`0x20C4012`** | `0xB2` | **`08 00`**（u16=8） | **`04 00`**（u16=4） | **2** | 下游 CheckInterval 的 `A4==B2` |

- 合计 **4 B**；其它 188 B（含 `+0xA2=08 00`、`+0xA4=04 00`、`+0xB4=04 00`）**不动**。
- **改后**：`+0xA2=8=+0xB0`、`+0xA4=4=+0xB2` ⇒ 若门 2 写/门 1 写都成立：第 1/2 路helper 均 `ret 0`
  （A=8,B=16,C=8,D=16）；`CheckInterval`（`0xCEE6C0`）两处 equality `A2==B0(8/8)`、`A4==B2(4/4)` 均过。
- **是否破坏 helper1/CheckInterval（回答任务 3）**：不会。helper1 的 4 个参数与 helper2 同源（`+0xA2/+0xB0`），
  P2 只把 B 块平移 5/4 个像素周期去等于 A 块，不引入新的不等；CheckInterval 的 `+0xA4==+0xB2` 由 P2-2 保证。
  pre-P1 状态（8/13、4/8）两处都不过；P1 后（8/8、4/4）两处都过。
- **注意（★ 与 lead 的既有认知不同）**：真机上"当前 `+0xB0=8/+0xB2=4`"是 **devmem3 运行期直写**的结果，
  `work/mode7/m7_payload.bin`（2026-12-04）**仍是 13/8**。若用该文件走 EL3/boot 期整块 192 B 写入，
  **会把 P1 回滚成 13/8**——这正是 P2 要修的"最后一个数据补丁"。

### P2 的替代/备选（仅在 P2 后仍 3 时按单变量顺序试）
| 备选 | 改法 | 依据/风险 |
|---|---|---|
| B2a 语义对齐本机原生 h1v3 的 4/4 | `0x20C4002: 08 00→04 00`（+0xA2）、`0x20C4010: 0D 00→04 00`、`0x20C4012: 08 00→04 00`（+0xA4 已 4） | SDM23 四字段全 4；风险：PAS 图案间隔从 8 变 4（◇ 物理语义未闭环） |
| B2b 反向对齐（A 块向 B 块靠） | `0x20C4002: 08 00→0D 00`、`0x20C4004: 04 00→08 00` | 仅当确认被消费实例的 B 块仍是 13/8 且可被同实例 A 块修复；不如 P2 语义好，不推荐 |

---

## 六、若 P2 后 `0xCEF084` 仍 w0=3：一次只读判据（已给 hook 点，不必再全链重查）

第 2 路 helper 入口 `0xCEF080`（或返回点 `0xCEF084`）采样 `desc=[x25+0x368]` 的
`u32[+0x60/+0x64/+0x78/+0x7C]`（= A/B/C/D），一次判别：

| 观测 | 结论 | 修法 |
|---|---|---|
| `8 / 16 / 8 / 16` 且 w0=3 | **不可能**（helper 逻辑不成立）⇒ w0=3 样本来自其它 desc/路径（v7.9 计数混流） | 分模式/分 record 索引重采样，或对 `0xCEF080` 加条件计数 |
| `8 / 16 / 13 / 26` | 被消费实例仍是 **pre-P1 的 SDM10 副本**（boot/模式装载期拷贝，晚写的 devmem3 未到达） | 走 P2（payload 固化）+ 触发一次模式重载；或补写该副本（地址需先只读采样得到，静态未定位 ○） |
| `0 / 0 / 0 / 0`（或 B=0） | 门 2 未写 / 描述符不是 h1v3 数据 | w0 不应为 3 ⇒ 判为其它流；查 `[ctx+0x1B0]` 与 `table[[x19+0x28]]` 命中的 id |
| 其它值 | 生产者不是上述两链（第三实例） | hook builder `0x8CBE9C` 的 `x20`（local desc）与 `x6`（msg）指针，回查 `0x7F26F0` 写值来源 |

**风险汇总**：① 4 B 数据补丁本身低风险（只影响 PAS interval 两字段，且 P1 已在真机验证该方向）；  
② 最高风险仍是**"被消费实例"未确认**（○）：`+0x114` busy/status、`address_lsi`、`+0x0C` 几何等仍由跨组件生产者填，
P2 只解"helper 门"，不保证 CE 真配成功（下一步判据仍为 `0xCF0380` 增量 & PD 快照 `0x37DC50` 增量）；  
③ B2a（4/4）会改变 PAS 像素周期，属物理语义未知量，仅作第二单变量。

---

## 七、可复跑（纯离线）

```bash
cd <workspace> && source work/mac/env.sh
python - <<'PY'
from capstone import *; import struct
d=open('work/compress_pr_app.bin','rb').read(); B=0x1CA36000
md=Cs(CS_ARCH_ARM64,CS_MODE_ARM)
def dis(f,n):
    for i in md.disasm(d[f:f+n*4],B+f): print(f"{i.address-B:08X} {i.mnemonic} {i.op_str}")
dis(0xCEF030,0x18); dis(0x8CBDC0,0xA0)          # 调用点/Builder
dis(0x7F26F0,0x210); dis(0x89B740,0xF0)          # 两组门写点 / I 映射
print(struct.unpack_from('<Q',d,0x7F2C70)[0])    # G
p=open('work/mode7/m7_payload.bin','rb').read()
print([hex(struct.unpack_from('<H',p,o)[0]) for o in (0xA2,0xA4,0xB0,0xB2)] )  # [8,4,13,8]
PY
```
关键 file 偏移：builder `0x8CBDA0`（memcpy `0x8CBE9C`）｜`0x7F26F0` 门2 `0x7F28AC–0x7F28F0`（源 `[x20,#0xC]/[x20,#0x28]`）｜
I 映射 `0x89B780/0x89B7B0`｜helper `0xCEC550`、调用点 `0xCEF054/0xCEF124/0xCEF080`｜
SDM10 `0x20C3F60`（`+0xA2@0x20C4002`、`+0xB0@0x20C4010`、`+0xB2@0x20C4012`）｜
第二链 `0x8B3840/0x8B34D0/0x8AF4B0/0x7F26F0@0x8B3620/0x8B4924/0x8CB1B0/0xD4BB90`。

## 八、证据等级
| 结论 | 等级 |
|---|---|
| builder memcpy `msg+0xC←desc+0x28`、rec2/rec3 `+0x10/+0x14`=`desc+0x7C/80/94/98` | ◆ |
| 第 2 路源 = `I+0x0C/2×I+0x0C/I+0x28/2×I+0x28` = SDM `+0xA2/+0xB0`（两路同源） | ◆ |
| 24 项描述符全表只有 {1,12,13,23} 过门且 `A2==B0` | ◆ |
| P1 后静态预测第 2 路 = 0；真机仍 3 ⇒ 实例/时序问题 | ◆ 指令 + ◇ 推断 |
| P2 = payload 固化 P1 的 2 个 u16（`0x20C4010`/`0x20C4012`） | ◆ 偏移值；◇ 能否闭环取决于实例 |
| 第二条生产链（0x8B3840/0x8B34D0/0x8AF4B0） | ◇（偏移/调用 ◆，触发条件 ○） |
| `+0xA2/+0xB0` 物理语义（PAS interval 像素周期） | ○ |
