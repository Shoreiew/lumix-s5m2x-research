# deep-geom-helper · `Isp_common_StatPas` 的两个几何 helper：真身、返回 3 条件、60p 触发字段与最小修法

> 子代理 `deep-geom-helper`，2026-12-10 23:3x–00:3x（时间盒 45 min，**纯离线**：只读
> `work/compress_pr_app.bin`（S5M2X V2.7 / MC8223X，36,160,000 B，sha256 前 16 `75a4946f2b762f0b`）、
> `work/mode7/m7_payload.bin`/`m7.json`、`work/s9unpack/compress_pr.app.bin`（S9 V2.1）与既有报告；
> **未连相机/USB、未跑模拟器、未写任何固件字节**）。
> 换算：**file = VA − `0x1_1CA36000`**；PA = VA + `0x3_00000000`；反汇编 capstone 5.0.7。
> 等级：**◆ 指令/字节直读可复核｜◇ 多源自洽强推断｜○ 未闭环（须运行期）**。
> 上游：`deep_statpas_cepath.md`（CFG）、`deep_fill_trigger.md`（desc 写者）、`deep_g2_desc_source.md`（0x89B560/0x7F26F0）、
> `deep_desc_format.md`、`deep_sensor_mode.md`、`analysis/542`（真机 A/B 采样）。

---

## 〇、一页结论（给 lead）

1. **地址换算核对：两处说法一致，无矛盾（◆）**。`0xCEF054`/`0xCEF080` 两条 `BL` 的 imm26 解码目标都是
   VA `0x1_1D722550`（`=0x11D722550`），**file = 0x1D722550 − 0x1CA36000 = `0xCEC550`**，与 `deep_statpas_cepath`
   报告一致；镜像指令直读：`0xCEF054 = 0x97FFF53F`、`0xCEF080 = 0x97FFF534`（均 `bl 0xCEC550`）。**以镜像为准，报告名正确**。
2. **函数真身（◆，更正命名）**：`0xCEC550–0xCEC7FC`（172 条，`ret` 在 `0xCEC640/0xCEC6CC/0xCEC6EC`），
   字面量池 `0xCEC800–0xCEC857`。池里挂着本函数自己的名字串 `0x1EBC9F70 = "isp_common_SetZigzagParam"`
   （pool+0x30 被 `0xCEC748` 装入 `x2` 参与带时间戳日志）。
   ⇒ **0xCEF054/0xCEF080 调到的 helper 是 `isp_common_SetZigzagParam`，不是 `isp_common_CalcPasInOverlapAndOutArea`**；
   后者是紧邻的下一个函数 **`0xCEC860–0xCECB5C`**（池 `0xCECB70` = 其名字串）；它虽也被 StatPas 调用 4×（0xCEF638/0xCF0678/0xCF06AC/0xCF1BD8），但**不是 0xCEF054/0xCEF080 这两条 BL 的目标**。
   本函数日志格式 = `"PAS:x_offset %s(%d) != %s(%d)"`（短格式 file 0x1EBCA7D8；长格式 0x1EBCA7A0），
   源码 = `.../iefw_isp_common_stat_pas.c`（串 0x1EBCA7F8），行号 **0x420（selector 0）/0x425（selector 1）**。
3. **返回码只有 0 / 3（◆）**：0 = 两路 PAS 区间参数自洽（同时向 `sp+0x10C/10E` 写一个 u16 分类码 1/2/3、
   在"x4 字段≠0"路径向 `sp+0x13C/140` 写 u32=0x40）；3 = **x_offset/interval 不自洽**（打错误日志后返回 3）。
   StatPas 把非 0 当致命：`0xCEF05C` / `0xCEF088` 的 `cbnz w0` 都跳到 `0xCEF08C` **直接 `ret w23=w0`**，
   整个 `Isp_common_StatPas` 返回 3，**一个 CE 寄存器都不配**（= 542 观测到的 CE 写点 0 次）。
4. **返回 3 的精确条件（◆，参数 A=*x3, B=*x4, C=*x5, D=*x6）**：
   ```
   if (B == 0):  A == 0            -> return 0 (out16=1)
                 A != 0            -> out16=2；要求 A == C，否则 return 3
   else:         out16=3, out32=0x40；要求 A == C 且 B == D，否则 return 3（两条日志行 0x420/0x425）
   等价：return 3 ⟺ (B!=0 ∧ (A!=C ∨ B!=D)) ∨ (B==0 ∧ A!=0 ∧ A!=C)
   ```
5. **字段来源链（◆ 逐指令，这是本轮关键）**：StatPas 的 `desc=[ctx+0x368]=record+0x1C68` 是
   `0x8CBDA0` builder 产出的 0x120 B `msg`；`msg+0xC..0x83` = 本地 desc（`0x89B560` 建、`0x7F26F0` 填）
   `+0x28..0x9F` 的原样拷贝。于是：
   | helper 参数 | msg 偏移（=record+0x1C68+…） | 本地 desc 偏移 | **SDM 描述符字段** |
   |---|---|---|---|
   | 第 1 路（`0xCEF054`，w0=0）x3/x4/x5/x6 | `+0x30/+0x34/+0x48/+0x4C` | `+0x4C/+0x50/+0x64/+0x68` | **SDM `+0xA2` / 2×`+0xA2` / `+0xB0` / 2×`+0xB0`** |
   | 第 2 路（`0xCEF080`，w0=1）x3/x4/x5/x6 | `+0x60/+0x64/+0x78/+0x7C` | `+0x7C/+0x80/+0x94/+0x98` | **同上** |
   ⇒ **helper 实际检查的是 SDM 描述符的 `+0xA2 == +0xB0`**（"PAS in-area 与 out-area 的 x_offset/interval 必须相等"；
   2× 那对是冗余校验）。`0x7F26F0` 的两组写入各有运行期门：第一组（供 0xCEF054）在
   `[G+0x5C10]!=1 ∧ 0x37BD40()>1` 才写；第二组（供 0xCEF080）在 `[G+0x5C10]!=1 ∧ 0x37BD70()>1` 才写。
   60p 观测（第一路 w0=0、第二路 w0=3）⇒ 第一组被门跳过（`0x37BD40()≤1`，◇ 运行期），第二组已写 → 暴露不一致值。
6. **60p 触发字段（◆ 值 / ◇ 语义）**：h1v3 的 SDM10（file `0x20C3F60`，payload 第 0 件）里
   **`+0xA2 = 8`、`+0xB0 = 13`**（另 `+0xA4=4`、`+0xB2=8`）→ 第一路若被写会 8≠13 报 3；
   第二路已写 → `0xCEF084` 处 `w0=3`（与真机 8/8 样本一致）。
   对照：30p 全幅 SDM1 `+0xA2=+0xB0=4`；**本机原生 h1v3 SDM23（file 0x20C3420）`+0xA2=+0xB0=4`、
   `+0xA4=+0xB2=4`** → 过 check；SDM13/APS-C 与 SDM1 同（4/4、12/12）；SDM10 原厂全 0（0=0 也过）。
   ⇒ **S5M2X 60p 应满足的公式：`SDM+0xA2 == SDM+0xB0`（且下游 `CheckInterval` 还要 `SDM+0xA4 == SDM+0xB2`）**。
   **SDM23 之所以能过，就是它的 A/B 两块 interval 完全一致（4/4、4/4）。**
7. **第二道门也要求 `+0xA4==+0xB2`（◆）**：过了 helper 后 StatPas `0xCEF188` 调 `isp_common_CheckInterval`
   （file `0xCEE6C0`，447 条，池 `0xCEEDC0` 带名字串 0x1EBC9F90），它比较
   `msg+0x28 vs msg+0x40`（= A2 与 B0 各乘同一 getter 系数 → 等价 A2==B0）与 `msg+0x2C vs msg+0x44`
   （= **`+0xA4` vs `+0xB2`**）。h1v3 payload 的 `+0xA4=4`、`+0xB2=8` → **即使只改 `+0xB0`，下一道门仍会返回 3**
   （`0xCEF190 cbnz → 0xCEF5E74` 收尾）。故最小修法必须成对改。
8. **最小修法（推荐 P1，纯数据 4 B）**：把 h1v3 payload 的 B 块 interval 对齐 A 块：
   `file 0x20C4010: u16 0x000D → 0x0008`（`+0xB0`）、`file 0x20C4012: u16 0x0008 → 0x0004`（`+0xB2`）。
   改后 `+0xA2=+0xB0=8`、`+0xA4=+0xB2=4` → helper 返回 0（out16=3、out32=0x40）且 CheckInterval 两项相等过关。
   判据：v7.9 `0xCEF084` w0=0；CE 写点 `0xCF0380` 增量>0；PD 快照 `0x37DC50` 增量>0；无重启/花屏。
9. **P2（语义对齐本机原生 h1v3）**：把四字段都设 4（`+0xA2 8→4`、`+0xB0 13→4`、`+0xB2 8→4`，`+0xA4` 已 4），
   即抄 SDM23 的 interval 值；风险比 P1 大（真 PAS 图案间隔会从 8 变 4），仅在 P1 出现"过了门但 PD 仍不对/花屏"时再试。
10. **不建议**：改 code 让 helper 恒 0（绕过校验）——会把 8/13、4/8 的不自洽几何喂给 CE，且下一道 CheckInterval
    仍会拦（或更糟：放过去后 CE area 错）；也不建议单改 `+0xB0`（见第 7 条）。

---

## 一、helper 真身与调用（◆）

| 项 | 值 |
|---|---|
| 调用点 1 | file `0xCEF054`（`me`=`Isp_common_StatPas`，VA `0x1_1D724E80` 起）；`w0=0`，x3=desc+0x30, x4=+0x34, x5=+0x48, x6=+0x4C, x1=sp+0x10C, x2=sp+0x13C |
| 调用点 2 | file `0xCEF080`（同函数），`w0=1`，x3=desc+0x60, x4=+0x64, x5=+0x78, x6=+0x7C, x1=sp+0x10E, x2=sp+0x140 |
| 调用点 3 | file **`0xCEF124`**（同函数；`deep_statpas_cepath` 的 CFG 漏了这条，`deep_desc_format` §2.2 有记）：2 路简化路 `0xCEF108`（`rec+0xCB0` 或 `rec+0xCBC`==0 时进入）复制了调用点 1 的同一套参数（`w0=0`、desc+0x30/+0x34/+0x48/+0x4C、out=sp+0x10C/0x13C），返回后 `0xCEF128/130` 同样 `cbnz w0 → 0xCEF08C ret`；**其返回 3 条件与调用点 1 相同** |
| 目标 | **file `0xCEC550`**（VA `0x1_1D722550`） |
| 函数体 | `0xCEC550–0xCEC7FC`（prologue `stp x19,x20,[sp,#-0x40]!`；3 个公共 `ret`：`0xCEC640/6CC/6EC`） |
| 字面量池 | `0xCEC800–0xCEC857`：`+0x00 L(0x1EAEDD60)`、`+0x08 R(0x1EBBE950)`、`+0x10 L2(0x1EBB7670)`、`+0x18 R2(0x1EBCA798)`、`+0x20/+0x28/+0x40` 诊断对象、**`+0x30` 函数名 `isp_common_SetZigzagParam`**、`+0x38` 长日志格式、`+0x48` 短格式、`+0x50` 源文件名 |
| 名字证据 | `0x2193F58–0x2193FF0` 连续的函数名串表：`Isp_common_StatPas / isp_common_SetZigzagParam / isp_common_CheckInterval / isp_common_CalcPasInOverlapAndOutArea / isp_common_SetPasSpt / isp_common_CalcSptInvCoef`；各名字的 u64 指针只在对应函数的池里出现（本轮全镜像 u64 指针扫描核实） |
| 错误日志 | 短格式串 `"PAS:x_offset %s(%d) != %s(%d)"`（0x1EBCA7D8，行 0x420/0x425），带时间戳格式串 0x1EBCA7A0；`+0x800/+0x808`（selector0 名字 L/R）、`+0x810/+0x818`（selector1 名字 L2/R2）；`0x800` 池在 `0xCEC7C0..` 一带 |
| 与 `CalcPasInOverlapAndOutArea` 的区别 | 后者 = file `0xCEC860–0xCECB5C`（194 条；prologue `sub sp,#0x60`），池 `0xCECB60–0xCECB9F` 内有名字串 `0x1EBC9FB0`、日志 `strip_num: %d, start_strip_num: %d, pas_in_area[%d]...`（行 0x72C）。**它确实被 StatPas 调用 4×**（file `0xCEF638`、`0xCF0678`、`0xCF06AC`、`0xCF1BD8`，参数与本报告的两个几何点不同）；但 **`0xCEF054/0xCEF080` 两条 BL 的目标是 `0xCEC550`**，所以本次返回 3 的 helper 不是它 |

调用关系（◆）：`0xCEF054`→helper→`0xCEF058 mov w23,w0`→`0xCEF05C cbnz w0,0xCEF08C`；成功则设参→`0xCEF080`→
`0xCEF084 mov w23,w0`→`0xCEF088 cbz w0,0xCEF134`；否则 `0xCEF08C` 收尾 `mov w0,w23; ret`。
⇒ 真机在 `0xCEF084` 采到 `w0=3` 就是**第二个 helper（selector 1，检查 `desc+0x60..0x7C`）返回 3**。

## 二、逐分支错误条件表（◆）

寄存器约定：`x1`=out_u16，`x2`=out_u32，`x3`=A 指针，`x4`=B 指针，`x5`=C 指针，`x6`=D 指针，`w23`=selector(0/1)。
本表对三个调用点（0xCEF054 / 0xCEF124 / 0xCEF080）通用：前两条 selector=0、参数=desc+0x30/34/48/4C；第三条 selector=1、参数=desc+0x60/64/78/7C。

| # | file | 指令 | 条件/动作 | 返回 |
|---|---|---|---|---|
| P0 | `0xCEC55C` | `ldr w0,[x4]` | **B = *x4** | — |
| P1 | `0xCEC560` | `cbz w0,0xCEC624` | B==0 → 路径 A | — |
| P2 | `0xCEC56C/84` | `*x1=3 ; *x2=0x40` | 仅 B≠0 路径 | — |
| P3 | `0xCEC590/94` | `cmp A,C ; b.ne 0xCEC644` | **A≠C → 错误日志(行0x420/0x425) → ret 3** | 3 |
| P4 | `0xCEC5A0/A4` | `cmp *x1,#2 ; b.ls 0xCEC6E0` | out16≤2（B==0 分支置 1/2）→ ret 0 | 0 |
| P5 | `0xCEC5B0/B4` | `cmp B,D ; b.eq 0xCEC6E0` | **B==D → ret 0；否则另一条日志 → ret 3** | 0/3 |
| A1 | `0xCEC624/28` | `ldr w0,[x3]; cbnz 0xCEC6D0` | B==0 且 A≠0 → out16=2，转公共比较（A vs C） | — |
| A2 | `0xCEC62C/34` | `*x1=1 ; ret` | B==0 且 A==0 → out16=1 | 0 |
| A3 | `0xCEC684/8C` | 同 P3 的日志 | B==0、A≠0 且 A≠C | 3 |
| A4 | `0xCEC6D0/DC` | `*x1=2 ; b 0xCEC570` | 进入公共段后再比较 A==C（相等则 ret 0） | 0/3 |

**out16/out32 语义（◇）**：out16 = 区间关系分类（1=双零/无 PAS、2=仅一路有效、3=两路都有效），
out32=0x40 = 定值（只在 B≠0 路径写）。二者被 `0xCEF170/0xCEF1AC` 传给下一道
`isp_common_CheckInterval`（`w1`=out16、`w5`=[sp+0x13C]；注意第二路也取 `[sp+0x13C]`，`0xCEF1B4` 没取 +0x140）。

## 三、desc 字段来源链（◆）——helper 读的到底是什么

```
drive 描述符（T0[id] → id→desc 表 → SDM10/SDM1/SDM23…）
  └ 0x983630 / 0x9839B0：SDM +0x8A..+0x8E / +0x9E..+0xAB / +0xAC..+0xB9 → 栈 (0x89B740/0x89B76C)
  └ 0x89B560(ctx, VdOut plan, …)：
       本地 desc(I) 建好（0x89B724 memset）+ 0x7F26F0(I, desc) 填 desc
  └ 0x89C34C 调 0x89B560；0x89C438 调 G2 0x89B050
  └ monitor 0x89E8BC–0x89E92C：builder 0x8CBDA0(msg=ctx+0x5E8, desc=sp+0x358) → thunk 0x8CB1B0
  └ 0xD4BB90：memcpy(record_pool+0x1C68, msg, 0x120)          ← desc = record+0x1C68 的真身
```
builder `0x8CBDA0` 实测（◆）：`memset(msg,0,0x120)`；`msg+0=arg2[0]`、`msg+4=arg2[4]`、`msg+8=mode(u16)`；
**`memcpy(msg+0xC, 本地desc+0x28, 0x78)`**（→ msg+0xC..0x83 = desc+0x28..0x9F）；
`msg+0x88+i*0x20` 4 条 pas_info（`+0x90` 地址 = `[ctx+0x238]` 递增）；
`msg+0x108=desc+0xA0`、`+0x10C=desc+0xA4`、`+0x110=desc+0xA8`、`+0x114=desc+0xAC`、`+0x118..0x11B=desc+0xB0..0xB3`。

`0x7F26F0` 对本地 desc 的写点（◆；I=构建输入结构，字段来自 SDM +0x9E..+0xB9）：
- 无条件：`desc+0x3C=I+0x04`、`+0x40=I+0x08`、`+0x44=I+0x0C*(I+0x40+1)`、`+0x48=I+0x10`、
  `+0x54=I+0x20`、`+0x58=I+0x24`、`+0x5C=I+0x28*(I+0x40+1)`、`+0x60=I+0x2C`、
  `+0x6C=I+0x04`、`+0x70=I+0x08`、`+0x74=I+0x0C*(I+0x48+1)`、`+0x78=I+0x10`、`+0x84=I+0x20`、
  `+0x88=I+0x24`、`+0x8C=I+0x28*(I+0x48+1)`、`+0x90=I+0x2C`、`+0xA8=1`、`+0x9C=2/3`、
  `+0xB1/+0xB2/+0xB3=1`、`+0xB4..0xCF=memcpy(I+4,0x1C)`、`+0xD0..0xEB=memcpy(I+0x20,0x1C)`、
  `+0xEC=I+0x3C`、`+0xF0=I+0x40`、`+0xF4=I+0x44`、`+0xF8=I+0x48`、`+0xFC..+0x10C=I+0x4C..`
- **有门的两组（本轮核心）**：
  - 组 1（供 `0xCEF054`，即 msg+0x30..0x4C）：`if ([G+0x5C10]!=1 && 0x37BD40()>1)`：
    `desc+0x4C=I+0x0C`、`+0x50=2*I+0x0C`、`+0x64=I+0x28`、`+0x68=2*I+0x28`
  - 组 2（供 `0xCEF080`，即 msg+0x60..0x7C）：`if ([G+0x5C10]!=1 && 0x37BD70()>1)`：
    `desc+0x7C=I+0x0C`、`+0x80=2*I+0x0C`、`+0x94=I+0x28`、`+0x98=2*I+0x28`
  - `G = u64@file 0x37BD68 = VA 0x1_172BC3E0`，读 `[G+0x5C10]`（`0x7F286C`）；`I+0x40=0x37BD40()`：
    若 `[G+0x2F4F]` bit2 置位 → 0，否则 `0x389F70(w0=0)`；`I+0x48=0x37BD70()` = `0x389F70(w0=1)`。
    `0x389F70` = `u32[ u64@file 0x389F98 + (5*u32[u64@file 0x389FA0 +0xA0] + w0)*4 + 4 ]`
    （`u64@0x389F98=0x1_1DF36CF8`，`u64@0x389FA0=0x1_15C893D8`）——这两个是运行期对象，值 ○。
  输入结构 I 的 SDM 来源（`0x978300`→`0x9839B0`，`0x89B770..0x89B7CC`）：
  `I+0x04..+0x18 ← SDM+0x9E,0xA0,0xA2,0xA4,0xA8,0xAA`；`I+0x20..+0x34 ← SDM+0xAC,0xAE,0xB0,0xB2,0xB6,0xB8`。
  ⇒ 因此 **msg+0x30/0x34 = SDM+0xA2 / 2×(+0xA2)；msg+0x48/0x4C = SDM+0xB0 / 2×(+0xB0)**；
  第二路同理。`+0xA6/+0xB4` 两个 u16 不进入 I（被跳过）。

**结论（◆）**：helper 的两个比较对分别就是 **`SDM+0xA2 == SDM+0xB0`** 与 **2× 版本**；
`+0xA4/+0xB2` 不在本 helper 里，但下游 `CheckInterval`（`0xCEE6C0`）比较 `msg+0x2C vs msg+0x44`
= `SDM+0xA4 vs SDM+0xB2`（另外比较 `msg+0x28 vs msg+0x40` = `A2*(g+1) vs B0*(g+1)`）。

## 四、30p vs 60p 实际值对照（◆ 镜像直读）

| 描述符 | file | h/v | Hact/Vact | `+0x8E` | `+0xA2` | `+0xA4` | `+0xB0` | `+0xB2` | helper 结果 |
|---|---|---|---|---|---|---|---|---|---|
| SDM1（30p 全幅 eSM34，id1） | `0x20C31E0` | 1/1 | 6064/4040 | 1 | **4** | 12 | **4** | 12 | 过（A==B、A4==B4） |
| SDM13（APS-C 60p，id13） | `0x20C41A0` | 1/1 | 4160/2320 | 1 | 4 | 12 | 4 | 12 | 过 |
| SDM23（**本机原生 h1v3**，id23） | `0x20C3420` | **1/3** | 6064/1342 | 1 | **4** | **4** | **4** | **4** | 过 |
| SDM10 原厂（id10） | `0x20C3F60` | 1/1 | 6064/4040 | 0 | 0 | 0 | 0 | 0 | 过（0=0，但 desc 使能/几何无效） |
| **SDM10 h1v3 payload** | `0x20C3F60`（m7_payload[0:192]） | **1/3** | 6064/1136 | 1 | **8** | **4** | **13** | **8** | **`0xCEF080` → 3**（真机 8/8 样本 w0=3） |
| S9 id24（S9 60p 模板） | S9 `0x20BEE58` | — | — | 1 | **8** | **4** | **13** | **8** | 与 h1v3 payload 同（尾部逐字节相同） |

补充（◇ 根因推测）：h1v3 payload 的**头部**字段 = S9 id24 字段**平移 +4 B**（例：H_win=6084 在 S5+0x14=6084=S9+0x10；
V_start=232 在 S5+0x18 = S9+0x14）；但 `+0x82..+0xBE` 这段是**把 S9 同偏移字节原样搬进 S5 同偏移**，
导致 A/B 两块出现"错 2 B 的串位"：A=(0,15,8,4,1,0,6064) 与 B=(72,0,13,8,4,1,0) 的中段 (8,4,1) 相互错开。
这解释了为什么 8/13、4/8 不自洽——**不是 S5 语义，而是模板搬运错位**。

### 为什么第一路 `0xCEF084` 之前没报错（◇）
真机 A/B：第一路 helper 返回 0（否则到不了 `0xCEF080`），第二路返回 3。
按 §三：第一路的组 1 由门 `[G+0x5C10]!=1 ∧ 0x37BD40()>1` 控制；第二路组 2 由 `0x37BD70()>1` 控制。
`0x37BD70()` 在 60p 显然 >1（组 2 已写才会报 3）；`0x37BD40()` 带"bit2 置 0"旁路，60p 下更可能 ≤1
⇒ 组 1 未写，`msg+0x30..0x4C` 保持 0 → 第一路走 P1/A2（out16=1，ret 0）。这是**运行期 getter 值**（○），
可在下一轮用只读探针采：`u8@VA 0x1_172BC3E0+0x2F4F` bit2、`u32[...]` 数组值、`msg+0x30/0x34/0x48/0x4C/0x60/0x64/0x78/0x7C`。

## 五、最小修法（数据优先，单变量）

### P1（推荐，4 B，纯数据）：让 B 块 interval 对齐 A 块
文件 `work/mode7/m7_payload.bin` 的 SDM10 192 B 件（目标 file `0x20C3F60`），改两处 u16：
| 偏移 | 文件地址 | 原值 | 新值 | 含义 |
|---|---|---|---|---|
| `+0xB0` | `0x20C4010` | `0D 00` (13) | `08 00` (8) | B 块 interval_h 对齐 A 块 `+0xA2=8` |
| `+0xB2` | `0x20C4012` | `08 00` (8) | `04 00` (4) | B 块 interval_v 对齐 A 块 `+0xA4=4` |

改后：`+0xA2==+0xB0=8`、`+0xA4==+0xB2=4` →
① helper 第二路：B=2*8≠0 → out16=3、out32=0x40；A==C、B==D → ret **0**；
② `0xCEF188/0xCEF1B8` 的 `CheckInterval` 两项 equality 全等 → 过；
③ 继续到 `0xCF0380/0xCF0570` 的 CE 配置段。
**判据（下一轮 v7.9，30p 正对照不变）**：`0xCEF084` w0=0；`0xCF0380` 增量>0；`0x37DC50` PD 快照增量>0；
无花屏/重启；第一路 w0 仍 0（预期）。**若 T1=0 而 CE 写点仍 0 ⇒ 下一个断点在 `0xCF0064`/`0xCF0188` 分支（另立项）**。
风险：这两个字段是真 PAS interval 参数（喂 CE），8/4 是否物理正确未闭环；但它们是"in/out 两块应相等"的成对量，
P1 只恢复"相等"这一必要关系，不改 A 块模板值，是单变量最小改动。

### P2（备选，语义对齐原生 h1v3 SDM23）：四字段全设 4
`0x20C4002: 08 00→04 00`、`0x20C4010: 0D 00→04 00`、`0x20C4012: 08 00→04 00`（`+0xA4` 已 4）。
依据：本机原生 h1v3 SDM23 的 A/B 两块就是 4/4、4/4。风险：interval_h 8→4 改变 CE PAS 图案间隔；
仅在 P1 过关但 PD 数据/花屏异常时作为第二单变量。

### P3（不推荐）
- 代码绕过（把 helper 恒 ret 0）：会把不自洽的 8/13、4/8 喂 CE，且下一道 CheckInterval 仍会拦/或放过去产生错误 area。
- 换 T0[46]→23（SDM23）：SDM23 的 Vstart/Vwin 是 24/1352，不是 mode7 的 232/1138，16:9 窗口与 VdOut/TG/linebase 补丁不配套 ⇒ 会破坏视频几何，不能单换。

## 六、边界与未闭环（○）

1. 第一路为何恰好"组 1 未写"只由静态门 + 真机"第一路未报错"反推（◇）；`0x37BD40()/0x37BD70()`/`[G+0x5C10]`
   的具体运行期值需只读探针（地址已给），本轮未采。
2. `out32` 第二路写入 `sp+0x140` 但 `CheckInterval` 两处都取 `[sp+0x13C]`；第一路若走 A2 路径不写 out32，
   `[sp+0x13C]` 为栈残留（30p 轮曾写 0x40）——`CheckInterval` 的 `x_offset[0]`/`interval` 下界检查能否过属 ○，
   修复后第二路 out16=3、组 2 已写，风险下降。
3. `isp_common_CheckInterval`（0xCEE6C0）的门/语义只按调用参数反推（◆偏移、◇语义），未逐分支展开全部日志行。
4. `+0xA2/+0xB0/+0xA4/+0xB2` 的物理语义（PD interval_h/v 的像素周期）仍 ◇；P1/P2 哪组值正确需真机判据
   （CE 写点>0 且 PD 快照>0 且画面正常）才能闭环。
5. 本报告未复核 S9 侧 helper 是否同构比较同样字段；S9 id24 的值在 S5 规则下同样不自洽（8/13、4/8）⇒
   **不能把 S9 模板当"自洽值模板"**，只能当几何来源。

## 七、可复跑（纯离线）

```bash
cd <workspace> && source work/mac/env.sh
python - <<'PY'
from capstone import *; import struct
d=open('work/compress_pr_app.bin','rb').read(); OFF=0x1_1CA36000
md=Cs(CS_ARCH_ARM64,CS_MODE_ARM)
for f,ln in [(0xCEF030,0x70),(0xCEC550,0x2B0),(0xCEC860,0x300),(0xCEE6C0,0x700),(0x89B730,0x110),(0x7F26F0,0x3F0),(0x8CBDA0,0x120)]:
    for ins in md.disasm(d[f:f+ln], OFF+f):
        print(f"{ins.address-OFF:08X} {ins.mnemonic} {ins.op_str}")
print([hex(struct.unpack_from('<Q',d,o)[0]) for o in (0xCEC830,0xCECB70,0xCEEDEC,0xCEEDC0,0xCEEDF0,0xCEEDF8,0xCEC838,0xCEC848,0xCEC850)])
print(struct.unpack_from('<H',d,0x20C4002)[0],struct.unpack_from('<H',d,0x20C4004)[0],
      struct.unpack_from('<H',d,0x20C4010)[0],struct.unpack_from('<H',d,0x20C4012)[0])
PY
```
关键地址速查：helper `0xCEC550`（VA `0x1_1D722550`）；调用点 `0xCEF054/0xCEF124/0xCEF080`（前两条 selector0，第 3 条 selector1）；错误日志格式串 `0x1EBCA7D8`；
函数名串表 `0x2193F58..0x2193FF0`；desc 写者 `0x8CBDA0`→`0x8CB1B0`→`0xD4BB90`（memcpy @`0xD4BCCC`，目标 `record+0x1C68`）；
`0x7F26F0` 两组门写 `0x7F2884..`（`I+0x40`）/`0x7F28CC..`（`I+0x48`）；SDM10 件 file `0x20C3F60`
（`+0xA2`@`0x20C4002`、`+0xB0`@`0x20C4010`、`+0xB2`@`0x20C4012`）。
