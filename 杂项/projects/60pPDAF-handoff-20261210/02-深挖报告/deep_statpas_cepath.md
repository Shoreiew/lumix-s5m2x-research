# deep-statpas-cepath · `Isp_common_StatPas` 入口 → CE 写点完整 CFG 与条件表

> 子代理 `deep-statpas-cepath`，2026-12-10 23:0x–23:4x（时间盒 50 min，**纯离线**：只读
> `work/compress_pr_app.bin`（S5M2X V2.7 / MC8223X，36,160,000 B）、`work/s9port/**` 既有产物与
> `analysis/529/533/534/538/539/542`；**未连相机/USB、未写任何字节**）。
> 换算：**file = VA − `0x1_1CA36000`**；VA 低 32 位在 capstone 显示为 `#0x1d72xxxx`；
> 反汇编经 capstone 5.0.7。等级：**◆ 指令直读可复核｜◇ 强推断｜○ 未闭环**。
> 工具：本次临时脚本（`/tmp/cfg2.py` 等，方法=全函数线性反汇编 + 基本块 + 正向/反向可达 +
> 硬门提取），可复跑；既有 `work/s9port/open/deep_art/statpas_full.txt` 覆盖同一区间。

---

## 〇、一页结论

1. **函数边界（◆，更正历史）**：`Isp_common_StatPas` = file **`0xCEEE80 – 0xCF1ED0`**
   （代码 0x304C B / 3092 条，最后一条可执行指令 `0xCF1ECC b 0xCF1220`；其后
   `0xCF1ED0–0xCF213F` 是本函数自己的字面量池）。**下一个函数的入口 = `0xCF2140`**
   （`cmp x0,#0`…，被 file `0xDD135C` BL 调用）。**`0xCF0380`、`0xCF0570` 都在本函数内**。
   `deep_ce_isp.md` §2.1 的"函数体 0xCEEE80–0xCF3C1F、下一 prologue 0xCF3C20"**是错的**：
   0xCF2140 起是独立函数族（`0xCF2140/0xCF21E0/0xCF2350/0xCF3A90/0xCF3BC0/0xCF3C20` 全是 BL 目标）。
   本函数内**无 BL 目标**（[0xCEEE80,0xCF1ED0) 内 0 个），即是一整块单一函数。
2. **两个 CE 写点与入口的相对位置（◆）**：入口 `0xCEEE80` →（门/几何计算/统计段）→
   per-strip 循环内的 **`0xCF0380`**（=`BL 0xAD2660` 调用前的 `mov w0,w25`，同一调用对还有
   `0xCF0350 BL 0xAD1ED0`）；另一条支路 **`0xCF0570`**（=`BL 0xAD0D30`（CE_STAT_PAS_TOP_Ctrl）指令本身，唯一调用点）。两者是**互斥子路径**，都必经 `0xCEF004` 之后的公共段，但在
   0xCF0000 区一分为二：**`0xCF0188` 路 → 0xCF0380**；**`0xCF0030→0xCF04C0` 路 → 0xCF0570**。
3. **60p 走不进 `0xCF0380` 的最可能条件（排序，◇）**：
   **H1 `[ctx+0xB] > 2`**（→ `0xCEF9F0`，日志后 `w23=3` 返回，CE 一个不碰）；
   **H2 几何计算 helper `0xCEC550` 返回非 0**（→ `0xCEF08C` 立即返回 `w23=w0`；其错误条件 =
   `desc+0x30≠desc+0x48` 或 `desc+0x34≠desc+0x4C` 等几何对不齐，h1v3 v=3 几何最容易踩）；
   **H3 三个对象门 `ctx+0x3E8 / ctx+0x468 / ctx+0x900` 之一为 NULL，或 `desc+0x114≠0`**
   （→ 返回码 0x1B / 5 / 3）。三者都在 `0xCEF004` 与 `0xCF0380` 之间，且都是**运行期可采样标量**。
4. **strip 数（`desc+0xC`）本身不是"走不进 CE"的候选（◆ 反证）**：该值（w22）只决定
   `w21`、`w26/w28` 与 per-strip **循环次数**；即使 v=3≠1，循环仍会至少执行一次 `0xCF0350/0xCF0384`。
   因此 60p 的"CE 写点 = 0"必然由上面某条**提前返回**造成，而不是几何/路数不匹配。
5. **v7.7 的"入口时 `ctx+0x368=0` / `record+0x1C68/1C6C=0`"不能作为判死证据（◆ 逻辑矛盾）**：
   `0xCEF004 ldr x3,[ctx+0x368]` 是**无 NULL 检查的解引用**，若入口为 0 则 `0xCEF008` 必崩；
   而 60p 实测 `0xCEF004` 到达 +7659、整机不崩 ⇒ 运行期该指针**非 0**。v7.7 入口快照的 0 只说明
   "采样点太早/槽位混入非视频 ctx"，**正确采样点必须后移到 `0xCEF00C`（已 load 之后）**。

---

## 一、函数边界与调用图（◆）

| 项 | 值 |
|---|---|
| entry | file `0xCEEE80` = VA `0x1_1D724E80` = PA `0x4_1D724E80` |
| prologue | `0xCEEE80 sub sp,sp,#0x600`；保存 x19–x25/x30；栈 0x10C–0x5F8 清零/初始化 |
| 代码尾 | `0xCF1ECC b 0xCF1220`（函数尾跳表 stub 区 `0xCF1E80–0xCF1ECC` 都汇入 `0xCF1220`） |
| 字面量池 | `0xCF1ED0–0xCF213F`（`0x1_1EBBAC70/80/90…` 等日志串指针；stub 区 `adrp 0x1d727000 + #0xed0..#0xf00` 引用） |
| 下一函数 | `0xCF2140`（`cmp x0,#0`…，BL 调用点 file `0xDD135C`） |
| 函数长度 | 0x3050 B（代码 0x304C B ≈ 3092 条），基本块 785 个（本次 CFG），可达 778 个 |
| 直接调用者 | `0xDD010C`、`0xDDF8F0`（两处 ISP 统计分派函数的 BL；历史 ◆ 复核一致） |
| 内部 BL helper | `0xCEC550`（PAS 重叠/输出区计算，2×）、`0xCEE6C0`（PAS SPT/设置，1–2×）；CE 访问器 `0xAD1ED0/0xAD2660/0xAD09C0/0xAD0BE0/0xAD0D30/0xAD2A10/0xAD1A60` |
| 名字证据 | 函数内 6 处引用串 `"Isp_common_StatPas"`（literal `0xCF20B8` → VA `0x1_1EBC9F58`） |

> 注：`0xCF0380` 是 `mov w0,w25`（下一指令 `0xCF0384 BL 0xAD2660`）；v6.0/7.1/v7.6b 把它记作
> "CE 写点"。`0xCF0570` = `bl 0xAD0D30` 指令本身（其前 `0xCF056C mov w0,w27` 备参），记录中即 TOP_Ctrl 调用点。

---

## 二、入口 → 两个 CE 写点的完整分支链（◆ 指令级）

### 2.0 主链（30p 正对照路径，`rec+0xC98/CA4=CB0/CBC=1`、`ctx+0xB≤2`、helper 全 0）

```
0xCEEE80 入口
 ├─ 0xCEEFE0 cbz x25                       ctx==NULL → 0xCEF924 ret 0xD(13)
 ├─ 0xCEEFE4 ldr x1=[ctx+0x318] rec
 ├─ 0xCEEFE8 ldrb w1=[rec+0xC98] ; 0xCEEFEC cbz w1 → 0xCEF0E0 ret 0
 ├─ 0xCEEFF4 ldrb w24=[rec+0xCA4] ; 0xCEEFF8 cbz → 0xCEF100 ret 0
 ├─ 0xCEF004 ldr x3=[ctx+0x368] desc      ← 无 NULL 检查
 ├─ 0xCEF008 ldr w22=[desc+0xC]           ← senStripNum（h1v3 疑=3）
 ├─ 0xCEF00C cmp w22,#1 ; 0xCEF010 b.eq   若 w22≠1 → w21=!byte[ctx+0x9DD]（enable_pas_2nd_out）
 ├─ 0xCEF01C ldrb w1=[rec+0xCB0] ; 0xCEF020 cbz → 0xCEF108(2 路简化路)
 ├─ 0xCEF024 ldrb w19=[rec+0xCBC] ; 0xCEF028 cbz → 0xCEF108
 ├─ 0xCEF02C ldrb w4=[ctx+0xB] ; 0xCEF030 cmp #2 ; 0xCEF034 b.hi → 0xCEF9F0（日志+ret 3）
 ├─ 0xCEF054 BL 0xCEC550(w0=0, x1=&sp+0x10C, x2=&sp+0x13C, desc+0x30/0x34/0x48/0x4C)
 │    0xCEF058 cbnz w0 → 0xCEF08C ret w0            ← 几何计算失败立即返回
 ├─ 0xCEF080 BL 0xCEC550(w0=1, x1=&sp+0x10E, x2=&sp+0x140, desc+0x60/0x64/0x78/0x7C)
 │    0xCEF088 cbz w0 → 0xCEF134（继续）；否则 0xCEF08C ret
 ├─ 0xCEF134 ldr x20=[ctx+0x368]
 │    ├ 0xCEF138 cbz x20 → 0xCEF984（日志+ret 0x1B）
 │    ├ 0xCEF13C/40 cbz [ctx+0x3E8] → 0xCEF984
 │    ├ 0xCEF144/48 cbz [ctx+0x468] → 0xCEF984
 │    ├ 0xCEF14C/50 cbz [ctx+0x900] → 0xCEF944（ret 5）
 │    └ 0xCEF154 w23=3 ; 0xCEF158 ldr w0=[desc+0x114] ; 0xCEF15C cbnz → ret 3（busy）
 ├─ 0xCEF188 BL 0xCEE6C0(w0=0, x1=&sp+0x10C, x2=desc+0x20, x3=desc+0x40, x4=desc+0x44, x5=[sp+0x13C], x6=(w22==1))
 │    0xCEF190 cbnz w0 → 0xCEF874 ret
 ├─ 0xCEF194 ldr x1=[ctx+0x368] ; 0xCEF198 cbz w19(=rec+0xCBC) → 0xCEF638(跳过第二组)
 │    否则 0xCEF1B8 BL 0xCEE6C0(w0=1, x2=desc+0x50, x3=desc+0x70, x4=desc+0x74) ; 0xCEF1C0 cbnz → ret
 ├─ 0xCEF1CC cbz x1 → 0xCF0200（跳过缓存表）
 │    否则 0xCEF1D8 ldrb w0=[ctx+0x7FC]; 若≠0 比较 desc+0xC vs [[0x1D7280E0]+0xC]
 │       不相等 → 0xCEF1F4 BL 0xC370A4 拷 0x120 B 表
 ├─ 0xCEF200 起「统计累加/模式段」（0xCEF200–0xCF0070）：
 │    · 0xCEF210/0xCEF224/0xCEF238：全局调试对象门（[[0x1D7280A0]] ldrh bit12、
 │      [[0x1D7280A8]] bit3、[[0x1D7280E8]] 计数）→ 汇入 0xCEF240
 │    · 0xCEF240: w0=((byte[sp+0x284]^1)|w24)；0xCEF250 cbz w0 → 0xCF0790 子块
 │    · ……（多段统计求和/裁剪，含 0xCF005C cmp w22,w27、0xCF0058 ands 等）……
 ├─ 0xCF0064 b.lo(w22<w27) → 0xCF0188【P-loop 路】
 │     0xCF0188 取 desc 字段/全局，0xCF0240 存 loop 参数块；0xCF024C w25=0
 │     0xCF03BC → 0xCF0258 循环体：
 │        0xCF0350 BL 0xAD1ED0(w25, &sp+0x510)   ← 每路 CE_STAT_PAS Start_Write/area
 │        0xCF035C..0xCF0378 填 sp+0x340（desc 派生指针 + 长度）
 │        0xCF0380 mov w0,w25 ★ CE 写点
 │        0xCF0384 BL 0xAD2660(w25, &sp+0x340)   ← 每路 CE_STAT_PAS 另一组参数
 │        0xCF03A0 orr [x?+0x89C],#2              （状态位）
 │        0xCF03AC w25++ ; 0xCF03B4 cmp [sp+0xc0],w25 ; 0xCF03B8 b.lo → 0xCEF0B0(ret 0 路径)
 │        0xCF03BC/0xCF03C4 cbnz [sp+0xb8] → 0xCF0258
 └─ 0xCF0030 cbnz [sp+0x244] → 0xCF04C0【P-top 路】★ CE_TOP_Ctrl
       0xCF04D0 BL 0xAD09C0(w27,1) ; 0xCF04DC BL 0xAD09C0(w27,0) ; 0xCF04E8 BL 0xAD0BE0(w27,1)
       0xCF04EC ldr w0=[desc+0x114] ; 0xCF04F8 cbnz → 0xCF0870（busy 错误路径）
       0xCF04FC cbz w26 → 0xCF0778（跳过 TOP ctrl 下装）
       0xCF0500 pastop_ctrl[+0x00]=pd_pixel=1 ; 0xCF0528 [+0x04]=mode=1
       0xCF050C [+0x08]=pgain_mode=!byte[desc+0x118]
       0xCF0548 [+0x0C]=( [[0x1D728110]]==0 ? 2 : 0 ) ; 0xCF0564 [+0x10]=int_mode=2
       0xCF0570 bl 0xAD0D30(w27,&pastop_ctrl) ★ CE 写点（前 0xCF056C mov w0,w27）
       0xCF057C BL 0xAD2A10(w27,w26)
       0xCF0588 if byte[desc+0x11A]≠0 ; 0xCF05A4 BL 0xAD1A60(w27,w26)
       0xCF05B0 → 0xCF0038（回到主链尾）
```

### 2.1 路径结构（本次 CFG 统计，◆）

- 到 `0xCF0380`：从入口可达且能到目标的块 286 个；**硬门（必须走一边）24 个**，
  其中最前 16 个在 `0xCEF004–0xCEF1C4`（见下表），之后进入统计段/循环。
- 到 `0xCF0570`：同类块 257 个、硬门 24 个，前段与 0xCF0380 完全相同，
  在 0xCF0000 区分叉：`0xCF0064 b.lo` 走 P-loop；`0xCF0034 cbnz` 走 P-top。
- 两条 CE 写点的**共同前缀** = [入口…0xCEF200 之后的统计划分]；**公共硬门**：
  0xCEEFE0 / 0xCEEFEC / 0xCEEFF8 / 0xCEF010 / 0xCEF020 / 0xCEF028 / 0xCEF034 /
  0xCEF05C / 0xCEF088 / 0xCEF138 / 0xCEF140 / 0xCEF148 / 0xCEF150 / 0xCEF15C /
  0xCEF190 / 0xCEF1C0。

---

## 三、逐条件表（入口 → CE 写点；★=30p/60p 可能不同的候选）

| # | 地址(file) | 条件（寄存器/内存字段） | 比较/期望 | 数据来源对象 | 失败去向/后果 | 30p/60p 差? |
|---|---|---|---|---|---|---|
| G1 | `0xCEEFE0` | `x25(=ctx)` | ≠0 | 调用者 x0 | ret 0xD | 否 |
| G2 | `0xCEEFF4` | `byte[rec+0xC98]`（rec=[ctx+0x318]） | ≠0 | begin_in/record（E1/E2 补丁写 1） | ret 0 | ◆都=1（v7.7 8/8） |
| G3 | `0xCEEFF8` | `byte[rec+0xCA4]` | ≠0 | 同上 | ret 0 | ◆都=1（v7.7 8/8） |
| G4 | `0xCEF004/008` | `x3=[ctx+0x368]`, `w22=[desc+0xC]` | desc 非 0；w22=senStripNum | PAS 描述符（=record+0x1C68，534 §12） | desc=0 → **崩溃** | ★ w22 值：h1v3 v=3 vs 30p v=?；但不阻断（见 §四） |
| G5 | `0xCEF010` | `w22==1?` | — | 同上 | 仅决定 w21=!(ctx+0x9DD) | ◇ 值不同→w21 不同 |
| G6 | `0xCEF020` | `byte[rec+0xCB0]` | ≠0 | record pas[2].output_enable | =0 → 0xCEF108（2 路简化） | ◆29/60p 均=1（529 §；8/8 只在 C98/CA4） |
| G7 | `0xCEF028` | `byte[rec+0xCBC]` | ≠0 | record pas[3].output_enable | =0 → 0xCEF108 | ◆同上；w19 后续控制第二组 helper |
| G8★ | `0xCEF034` | `byte[ctx+0xB]` | ≤2 | ctx 模式/单元字节 | >2 → `0xCEF9F0` 日志 + **ret 3（CE 全不配）** | **★ 强候选 H1** |
| G9★ | `0xCEF05C` | `w0=BL 0xCEC550(...)` 返回值 | =0 | 几何：desc+0x30/+0x34/+0x48/+0x4C（4 路） | ≠0 → `0xCEF08C` **ret w0**（helper 内部错误码=3） | **★ 强候选 H2** |
| G10★ | `0xCEF088` | 第二次 `BL 0xCEC550` 返回值 | =0 | desc+0x60/+0x64/+0x78/+0x7C（4 路第 2 组） | ≠0 → ret | ★ 同 H2 |
| G11★ | `0xCEF138` | `x20=[ctx+0x368]` | ≠0（无检查则崩） | desc 指针 | =0 → `0xCEF984` 日志 **ret 0x1B** | ★ H3 之一（与 v7.7 矛盾，见 §四） |
| G12★ | `0xCEF140` | `[ctx+0x3E8]` | ≠0 | PAS 输入对象指针（调用者 0xDC9F00 由 param 填） | =0 → **ret 0x1B** | **★ 强候选 H3** |
| G13★ | `0xCEF148` | `[ctx+0x468]` | ≠0 | 同上 | =0 → **ret 0x1B** | **★ 强候选 H3** |
| G14★ | `0xCEF150` | `[ctx+0x900]` | ≠0 | 同上（0xCF0904 附近作计数基数） | =0 → `0xCEF944` **ret 5** | **★ 强候选 H3** |
| G15★ | `0xCEF15C` | `w0=[desc+0x114]` | =0 | desc busy/错误字段 | ≠0 → **ret 3** | ★ 强候选 H3' |
| G16 | `0xCEF190` | `w0=BL 0xCEE6C0(0,...)` | =0 | desc+0x20/0x40/0x44 + 几何结果 | ≠0 → `0xCEF874` ret | ★ 候选 H4（低） |
| G17 | `0xCEF1C0` | `w0=BL 0xCEE6C0(1,...)` | =0 | desc+0x50/0x70/0x74（仅 w19=rec+0xCBC≠0 时） | ≠0 → ret | ★ 候选 H4 |
| G18 | `0xCEF1D8` | `byte[ctx+0x7FC]` / 表比较 | ==0 或 desc+0xC==[[0x1D7280E0]+0xC] | 运行期缓存表 | 非相等→拷 0x120B 表（不返回） | 否（不阻断） |
| G19 | `0xCEF210/0xCEF224/0xCEF238` | `ldrh([[0x1D7280A0]] ,bit12)`、`[[0x1D7280A8]] bit3`、`[[0x1D7280E8]]` | debug 门 | 全局调试对象 | 汇入 0xCEF240（不返回） | 否 |
| G20 | `0xCEF250` | `(byte[sp+0x284]^1) | w24`（w24=rec+0xCA4） | =0 走 0xCF0790 子块；≠0 直行 0xCEF254 | 统计段分支 | ◇ 模式相关（sp+0x284 来自 begin_in/desc） |
| G21 | `0xCF0064` | `w22 < w27` | 真→0xCF0188（P-loop：0xCF0380） | w27=strip 派生 | 假→另一路（可到 0xCF0038/P-top） | ◇ 值随 w22 变 |
| G22 | `0xCF0034` | `byte[sp+0x244]` | ≠0 → 0xCF04C0（P-top：0xCF0570） | begin_in/desc 标志字节 | =0 → 0xCF0038（跳过 TOP ctrl） | ◇ 候选（TOP ctrl 只有 +8/+12/+50，模式初始化级） |
| G23 | `0xCF04FC` | `w26` | ≠0 才下装 pastop_ctrl | 派生标志（此处 w26 为全局/合并量） | =0 → 0xCF0778 跳过 AD0D30 | ◇ |
| G24 | `0xCF04F8` | `[desc+0x114]` | =0 | desc busy | ≠0 → 0xCF0870 错误路径 | 同 G15 |
| G25 | `0xCF0590` | `byte[desc+0x11A]` | ≠0 才调 AD1A60 | desc 门 | 只影响收尾调用 | ◇ |
| G26 | `0xCF03B8` | `[sp+0xc0] < w25`（循环退出） | — | [sp+0xc0]=w26=w22(strip 数), ◇ | 退出→0xCEF0B0（ret 0） | ★strip 值只改次数，不阻断 |

> 说明：G6/G7 的三值语义：`+0xCB0/0xCBC` 任一为 0 时走 `0xCEF108` "2 路"简化路径（只调 1 次
> helper 0，然后汇入 `0xCEF134` 公共门）；两者均非 0 时走"4 路"路径（2 次 helper）。**两条路
> 都通往 0xCF0380**，故历史把 `+0xCB0/+0xCBC` 当作 60p 断点不成立（◇→✗）。真机 30p 采样曾见
> 活跃实例 `+0xC98/CA4/CB0/CBC 均=1`（529 §，R529 30p 轮），与 4 路路径自洽。

---

## 四、`60p 走不进 CE 写点` 的最可能条件（H1–H3）+ 运行期可采样字段

判定方法：60p 已 **通过** C98/CA4（v7.7 8/8=1）且**到达 0xCEF004**（v7.6b +7659，整机不崩），
因此断点必在 `0xCEF004` 之后、`0xCF0380` 之前的某个**提前返回**。下列每条都带"若假设成立则
观测应为"的可证伪判据。

### H1（★最简、最可能）`byte[ctx+0xB] > 2` → 0xCEF9F0 → 日志 + ret 3
- 静态：`0xCEF02C ldrb w4,[x25,#0xb]; 0xCEF030 cmp w4,#2; 0xCEF034 b.hi → 0xCEF9F0`；
  `0xCEF9F0` 先查全局调试门，然后 `0xCEFA4C BL 0x1134`（日志）`0xCEFA50 mov w23,#3` → 返回。
  该路径**一条 CE 指令都不执行**。
- 采样：在 `0xCEF030` 处读 `w4`（或入口 hook 读 `u8[ctx+0xB]`）。30p 期望值：**0/1/2**（≤2）；
  60p 若 >2 即闭环。该字段在 ctx 对象里，ctx 来自调用者 x0（`[ctx+0x318]` 为 record）。
- 若 60p=2、30p=2 → H1 否决，立即转 H2/H3。

### H2（★次可能）几何计算 helper `0xCEC550` 返回非 0（ret 3）
- 静态：`0xCEF054` 第一组几何（desc+0x30/+0x34/+0x48/+0x4C），`0xCEF058 cbnz w0 → ret`；
  375 行 helper 内错误返回=3 的条件：`[desc+0x30]≠[desc+0x48]`（0xCEC590 b.ne→0xCEC644 日志→ret3）
  或（[desc+0x34]≠0 且 [desc+0x34]≠[desc+0x4C] 等，0xCEC5B0/0xCEC5B4）。**h1v3 把 v 从 1 改 3**，
  几何四元组很容易对不齐 ⇒ 60p 在这里被拒是自洽解释。
- 采样：`0xCEF058` 处读 `w0`（第一组返回）、`0xCEF084` 处读 `w0`（第二组返回）；
  同时采 `desc+0x30/+0x34/+0x48/+0x4C` 与 `desc+0x60/+0x64/+0x78/+0x7C`。
  30p 期望：返回值=0；两组几何对相等（+0x30==+0x48、+0x34==+0x4C；第二组 +0x60==+0x78、
  +0x64==+0x7C 或按 helper 内部判定）。60p 若返回=3 ⇒ 断点=几何数据（上游 request 构造），
  不是 CE/代码门。

### H3（★第三可能）对象门：`ctx+0x3E8 / ctx+0x468 / ctx+0x900` 有 NULL，或 `desc+0x114≠0`
- 静态：`0xCEF13C/0xCEF144` 空 → `0xCEF984`（日志 `BL 0x1D7FCE20`）**ret 0x1B**；
  `0xCEF14C` 空 → `0xCEF944` **ret 5**；`0xCEF158 [desc+0x114]≠0` → **ret 3（busy）**。
- 采样：入口 hook 同一次采 `u64[ctx+0x3E8] / u64[ctx+0x468] / u64[ctx+0x900] /
  u32[desc+0x114]`（desc=`u64[ctx+0x368]`，但**必须在 0xCEF00C 之后采**，见 §五）。
  30p 期望：三个指针非 0、`desc+0x114=0`。60p 若某个为 0 ⇒ 该字段的请求层构造者缺/晚到。
- 这三个对象由调用者 `0xDC9F00` 从统计请求 param 结构填入（534 §12.1 的 param+0x40→ctx+0x318、
  param+0x90→ctx+0x368 同源），属"请求结构携带物"；60p 视频请求可能没带某个输出 buffer。

### 被排除/降级的候选（◆ 逻辑）
- **desc 指针为 NULL（record+0x1C68/1C6C=0）**：若真 NULL，`0xCEF008` 解引用必崩；60p 不崩且
  0xCEF004 计数大 ⇒ **排除**（作为"原因"）。v7.7 入口值 0 只能说明采样点/槽位问题（§五）。
- **strip 数 v=3**：只改 `w21/w26/w28` 与循环次数；循环体最早在 `0xCF0350/0xCF0384` 必然执行，
  故**不能**解释 CE 写点严格 0（反而次数变多）。降级为"若 H1–H3 全否后的二级候选"。
- **rec+0xCB0/0xCBC**：决定 2 路/4 路路径，两路都到 0xCF0380 ⇒ 排除。
- **`begin_in+0xB64` / `pd_pixel`**：`deep_ce_isp` 已证本函数不读 `+0xB64`、pd_pixel 恒 1；
  CE 写点 0 是"没执行到"，不是"值错"。

---

## 五、历史记录核对（任务 4）

| 历史项 | 出处 | 本次核对 |
|---|---|---|
| `ctx+0x368` = PAS 描述符（=record+0x1C68），StatPas 读 `[x3+0xC]` strip | 534 §12.1（◆ 调用者 0xDC9F00 写） | **指令直读成立（◆）**：`0xCEF004 ldr x3,[ctx+0x368]`、`0xCEF008 ldr w22,[x3,#0xC]`、`0xCEF134` 再次 load 并做 NULL 门。**没有任何写者在本函数内**（只读）。 |
| v7.7 入口 `ctx+0x368=0`、`record+0x1C68/1C6C=0`（两模式） | 542 §六 / v77 README | **未证 + 与"不崩"矛盾**：`0xCEF004` 解引用无 NULL 检查，若为 0 必崩；且 60p 0xCEF004 +7659、30p CE 写点 +16290 ⇒ 运行期非 0。结论：v7.7 采样点太早/8 槽混入其他 ctx；**正确采样点=0xCEF00C 之后**。538 §A9 已提出同一疑点（"DESC_NULL 终局与 No-crash 不自洽"），本次给出指令级依据（◆）。 |
| `record+0x1C68/+0x1C6C` 是"PAS 描述符 + 门" | 534 §12.2 B1（◇，app 内无填充者 ⇒ 跨组件） | **门语义未证**：从本函数视角，`ctx+0x368` 是**指针**（被解引用），并非"u32 门 +0x1C6C"。v7.7 按 u32 读的 `+0x1C68/+0x1C6C` 如果真为 0，则指针必然为 0 ⇒ 与不崩矛盾。⇒ "B1 DESC_NULL 是 60p 断点"降级为 ○（被本函数不崩逻辑否证）。 |
| `End 0xD3F920` 打包 param+0x40=record、param+0x90=record+0x1C68 → `0xDC9F00` 写 `ctx+0x318/0x368` | 534 §12.1 | 与本 CFG 完全一致（◆，本函数入口即用 ctx+0x318/ctx+0x368）；未复核 End 本体（超时盒）。 |
| `+0xCB0/+0xCBC` 为 60p 断点候选 | 529 §（C98/CA4/CB0/CBC 四门） | **部分证伪**：本函数内 +0xCB0/+0xCBC 只是"2 路/4 路"路径选择（`0xCEF020/0xCEF028`），**两种都通往 0xCF0380**；且 v7.7 8/8 只覆盖 C98/CA4。⇒ 不是"CE 写点=0"的原因（◇→✗）。 |
| `0xCF0380` = CE 写点 | 542 §二（v6.0/6.1/v7.6b） | **成立（◆）**：`0xCF0380 mov w0,w25; 0xCF0384 bl 0xAD2660`，与 `0xCF0350 bl 0xAD1ED0` 同为每路 CE_STAT_PAS 下装。 |
| `0xCF0570` = CE_STAT_PAS_TOP_Ctrl 下装 | deep_ce_isp §3.3；534 §12 | **成立（◆）**：`0xCF0570 bl 0xAD0D30`（前 `0xCF056C mov w0,w27`），是 AD0D30 唯一调用点；参数块 pd_pixel=1/mode=1/pgain=!desc+0x118/+0xC=global/int_mode=2。 |

---

## 六、建议的下一步采样字段（可在同一 cave 一次采完；全部为运行期标量）

| 采样点（hook 地址，file） | 采样内容 | 30p 期望 | 60p 判读 |
|---|---|---|---|
| `0xCEF00C`（desc load 之后） | `x3`(=desc)、`w22`(=desc+0xC)、`w21`(=!ctx+0x9DD 或 0) | desc≠0；w22=R 值（30p 实测）； | desc=0 ⇒ 与不崩矛盾（探针/时序问题）；w22=3 ⇒ v=3（但非阻断，见 §四） |
| `0xCEF030` | `w4=byte[ctx+0xB]` | 0/1/2 | **>2 ⇒ H1 闭环**（ret 3） |
| `0xCEF058` / `0xCEF084` | `w0`（两次 `BL 0xCEC550` 返回） | 0 / 0 | **≠0 ⇒ H2 闭环**（几何对不齐，返回码 3） |
| `0xCEF138` | `x20=[ctx+0x368]`、`x0=[ctx+0x3E8]`、`[ctx+0x468]`、`[ctx+0x900]` | 全非 0 | **有 0 ⇒ H3 闭环**（ret 0x1B/5） |
| `0xCEF15C` | `w0=[desc+0x114]` | 0 | **≠0 ⇒ busy 门（ret 3）** |
| `0xCEF190` / `0xCEF1C0` | `w0`（`BL 0xCEE6C0` 返回） | 0 | ≠0 ⇒ H4（SPT/设置失败） |
| `0xCF0358` / `0xCF03B8` | `w25`（strip idx 首值）、`[sp+0xc0]`（循环上界）、`w28`、`[sp+0xb8]` | 首值 0；上界=strip 数 | 若 0xCF0350 计数>0 而 0xCF0380=0（中间跳过）⇒ 检查 `0xCF0358 cbz w28 → 0xCF03E8` 分支 |
| 对照（30p/60p 都必须） | CE 写点计数 `0xCF0380`、入口 `0xCEEE80`、`0xCEF004` | 30p 高 | 可区分"未触发/触发未生效" |

**观测设计要点**：① desc 指针与几何字段必须在 **0xCEF00C 之后**采（入口采会像 v7.7 一样读到 0）；
② 一次 cave 同时采 G8/G9/G10/G12/G13/G14/G15（±0xCEF030/058/084/138/15C 的寄存器/内存副本），
即可在单次 60s 录制内把 H1/H2/H3 一次判掉；③ 判读必须区分"提前返回码"（w23）——建议同时采
`0xCEF08C` 处的 w23 与 `0xCEF0E4`（最终返回 0 路径），返回码 3/0x1B/5 直接对应 H1/H2/H3。

---

## 七、未闭环（○）与边界

- H1–H3 只是**排序候选**，真实 60p 值未采（本轮纯离线、无相机）；三者互斥性未验证
  （理论上可在同一 ctx 上 H1 先触发，轮不到 H2/H3 观察）。
- 统计段 `0xCEF200–0xCF0070` 的 286 个路径块中，仍有若干数据分支（0xCEF468/0xCEFA98/0xCEFBBC/…）
  只做了"硬门"提取，未逐条语义命名；它们也**可能是 60p 提前返回点**（目标 0xCEFAAС 一带疑为
  错误返回）。若 H1–H3 全否，下一轮需对这段做逐块返回码归因。
- `0xCF0778`（TOP ctrl 跳过路径）与 `0xCF0870`（busy 错误路径）未展开。
- `0xCEF9F0`（ctx+0xB>2）分支内的日志/全局门只看了一屏；其返回码 3 已确认。
- 历史"函数体 0xCF3C1F"系记录错误，已在本文更正；`analysis/138` §B3/B4 的 0xCF04xx 段
  仍在本函数内（成立）。

---

## 附：可复跑

- 全函数反汇编：`awk '$1>="00CEEE80" && $1<="00CF1ED0"' work/s9port/open/deep_art/statpas_full.txt`
- 边界复核：全镜像 BL 目标扫描（本次脚本）→ 区间内 BL 目标 =
  `{0xCEE6C0,0xCEEA18,0xCEEE80,0xCF2140,0xCF21E0,0xCF2350,0xCF3A90,0xCF3BC0,0xCF3C20,0xCF48C0,0xCF5590}`，
  其中入 `[0xCEEE80,0xCF1ED0)` 的只有入口本身 ⇒ 单一函数。
- CFG/硬门：本次 `/tmp/cfg2.py`（capstone 5.0.7，基本块+正/反向可达+硬门提取）输出见 §二/§三。
