# DEEP-S9-SUBMIT · S9/S5 八条 Begin 提交路径逐条解析、视频路径归属与 S9↔S5 映射

> 子代理 `deep-s9-submit`，2026-12-10 10:0x–11:0x（时间盒 55 min），**纯离线**：
> 只读 `work/compress_pr_app.bin`（S5M2X V2.7 / MC8223X，36,160,000 B，VA 基址 `0x1_1CA36000`）与
> `work/s9unpack/compress_pr.app.bin`（S9 V2.1 / MC8259，36,127,440 B，VA 基址 `0x1_1C336000`）及既有报告。
> **未连相机、未碰 USB、未跑模拟器、未写任何字节** ⇒ 无上机动作，不涉及 `lumix_test_gate`；文中所有“补点/门控”均为离线设计单，上机前必须另过六道门。
> 换算：**file = VA − 图像基址**；PA = VA + `0x3_00000000`（S5）/ `0x3_00000000`（S9 同式）。
> 证据等级：**◆ 指令/字节直读可复核**｜**◇ 多源自洽强推断**｜**○ 未闭环**。
> 产物：`work/s9port/open/deep_submit_art/{xr.py,trace.py,verify_submit.py}`（本报告全部关键事实一键复核）。
> 本报告对上级两条前提做了修正：**“8 点 = 8 函数”不成立（两机均为 8 点 / 7 函数）**；
> **“S9 视频路径调构建者、S5 不调”被证伪（两机视频路径都调构建者，且都是唯一一条调构建者的提交路径）**。

---

## 〇、结论先行（先看 10 条）

1. **◆ 两机 thunk 与提交点已逐指令闭合**：
   - S5：thunk **`0x8CB110`**（13 条，尾 `b 0x1D771080`）← **8 个 BL 提交点 / 7 个函数**（`0x8ACBB0` 内 2 个点）；
   - S9：thunk **`0x8F4080`**（双出口 `0x8F40B8 bl Begin` / `0x8F40E8 b Begin`；入口 `cbnz w0` 真分支双锁）
     ← **8 个 BL 提交点 / 7 个函数**（`0x8D6790` 内 2 个点）。
   - 两机 Begin 本体：S5 `0xD3B080`（记录 `0x22B8`）、S9 `0xD59F80`（记录 `0x22C8`）；End：S5 `0xD3F920`、S9 **`0xD5EA90`**（prologue 逐字节同构）；
     End thunk：S5 `0x8CB210`、S9 **`0x8F41C0`**（各 6 个调用点）。

2. **◆ 8 条提交路径的模块身份用“模块字符串字面量指针”鉴定**（每个函数体 8 B 字面量池里直接存
   `"sfw_*.c"` 字符串指针；脚本 `verify_submit.py` 可复跑）：两机 7 个函数一一对应，模块集合完全相同：
   `capture_seq_monitor` / `prores_raw` / `raw_development` / `AF` / `still_isp_capturing` /
   `still_isp_processing` / `still_isp_readback_correction`（见 §二/§三表）。

3. **◆ 视频录制路径归属：两机都是 `capture_seq_monitor`**：
   S5 = **`0x89C0E0`**（提交点 `0x89C558`）；S9 = **`0x8C51A0`**（提交点 `0x8C5630`）。
   上游调用链两机逐层同构：电影命令派发器（S5 `0x4EC4B0` ↔ S9 **`0x526D10`**，prologue/尺寸 0x930↔0x920）
   → VdOut 请求提交（S5 `0x8402F0` ↔ S9 **`0x86CA90`**，两者均 0x130 B、prologue 逐字节同、BL 表 1:1）
   → 请求分发器（S5 `0x89F2A0` ↔ S9 **`0x8C85C0`**，帧 0x1790↔0x17b0；都含 eep bit13 站点；都以 3 个调用点调 capture monitor）
   → capture monitor（S5 `0x89C0E0` ↔ S9 `0x8C51A0`）。

4. **★ 上级核心假设【证伪】：“S9 视频走的提交路径会调构建者、S5 视频走的不调”。**
   - S5 视频路径 `0x89C0E0` 在 **`0x89C524 bl 0x89BE60`**（构建者）→ `0x89C558 bl 0x8CB110`（Begin）；
     该块**内部无分支**（直线，且全镜像扫描无任何分支从块外*跳入*块内；函数前段有若干条件旁路跳到块后，属该函数其它处理分支，到达本块的路径上不再有附加条件）；
   - S9 视频路径 `0x8C51A0` 在 **`0x8C55FC bl 0x8C4ED0`**（构建者）→ `0x8C5630 bl 0x8F4080`（Begin），同样为块内直线；
   - ⇒ 两机视频记录 plan 都被构建者写入 `+0xC98/CA4/CB0/CBC=!eep_fix+0x188D8.bit13 = 1`（官方值）。

5. **◆ 两机都只有 1 / 7 条提交路径调构建者**（S5 构建者调用者 = `0x89C524`/`0x8ABFBC`；S9 = `0x8C55FC`/`0x8D5AE4`）。
   第二条是**坐标换算族**（S5 `0x8ABA90` ↔ S9 `0x8D5570`，BL 表 1:1 同构），其填好的对象去往**另一 ISP API**
   （S5 `0xD52FE0` @`0x8AC114`；S9 **`0xD72060`** @`0x8D5C2C`），**不是 BeginCapturingFrame**。

6. **◆ Begin/End 配对两机同构**：5 条完整 Begin↔End 周期 = prores / raw_development / still×3（均不调构建者）；
   capture monitor 的 Begin 在本函数、End 经 **End-only 小函数**（S5 `0x89AF30` ↔ S9 `0x8C3F70`，逻辑同构）→ End thunk；
   该 End-only 函数既被 capture monitor 自身调用（S5 `0x89E4C4` / S9 `0x8C75A4`），也被电影派发链调用
   （S5 `0x939F40`@`0x93A2A0` / S9 `0x949680`@`0x949A68`）。

7. **层内确有差异，但都不改变 pas 值**（详见 §六）：记录尺寸 `+0x10`（0x22B8→0x22C8）；pas 源 ctx 偏移 `+0x3C`→`+0x5C`（+0x20 结构版本）；
   变更检测 ctx `+0xF2C`→`+0xF4C`；eep 站点不同；**thunk 的 w0 语义不同**（S5 是死参数——`0x8CB124 ldr w0,[x0]` 覆盖；
   S9 是真参数——`0x8F409C cbnz w0` 选两条加锁路径）；Begin 后 outblock 填充子函数不同（S5 `0x1D741010` / S9 `0x1D05F460`）。

8. **★ 回答关键问题：不是。** S9 视频 60p 有 PDAF、S5 60p 没有，**不能**归因于“提交路径/是否调构建者”这一层：
   两机该层同构、视频路径都填 PAS。继续往下看，**视频请求 builder 层也同构**（S5 `0x847CB0` ↔ S9 **`0x874BB0`**，
   4 状态机 + state==2 构造路径逐指令同构），且 **两机在 state==2 都把它那套 enable 类比字段写 0**
   （S5 `P+0xE64=0` @`0x847F38`；S9 对应 **`+0xD6C=0`** @`0x874E50`，结构差 `0xF8`，◇）——
   ⇒ “S9 请求、S5 不请求”在 builder 级同样不成立（与 `deep_s9_request` 对 `0x67DCD0` 的证伪一致）。
   剩余差异只可能在 **begin_in 消费者 / CE 调度 / 运行期活跃记录实例** 三层，必须运行期判据（§七）。

9. **◇ 模式条件化**：**提交路径本身不带 h/fps/SDM 信息**（pas 源 = EEPROM bit13 常量；变更检测只比较 plan↔ctx 旧值；
   `record+0x16C` 不在 Begin 提交路径里，只在视频请求 builder 里被读：S5 `0x847E54 ldr w19,[x20,#0x16c]`、
   S9 `0x874E18/0x874F0C`）。门控必须外采样：**SDM h 读出点 S5 file `0x8AE478`（`ldrh w1,[x20,#0x24]`）**、
   **TG 查表 fn file `0x9823D0`**、**`record+0x16C`（video builder `0x847CB0`→`0x836890` 流 id 解析）**；设计见 §七。
   现有 `+0xC98=1` 已由构建者写入 ⇒ 该层**不需要**再补写；门控只用于将来其它层的补丁。

10. **○ 下一刀（只读 L0，不改任何字节）**：两机分别采 thunk LR 定位活跃提交路径 + `[ctx+0x318]+0xC98/+0xB64` + End thunk LR；
    S5 采 60p/30p/APS-C60p 三组（相机上线后执行；是“哪条路径/哪个实例在 60p 活跃”的唯一决定性问题）。

---

## 一、方法与证据（为什么这次能给出“逐条身份”）

1. **thunk 的 8 个“LR 候选”** = 全镜像解码 `BL/B/B.cond/CBZ/CBNZ/TBZ/TBNZ`（`xr.py:_tables`），
   找分支目标 == thunk 入口的站点；进入 thunk 时 `x30` = 站点+4（thunk 第一条指令前未改 x30）⇒ 送给 L0 的 LR 判据就是 `site+4`。
2. **模块身份**：Panasonic app 每个模块把 `"sfw_xxx.c"` 字符串地址以 **8 B 字面量**放在本函数尾部字面量池，
   函数在模块初始化/日志处 `adrp+ldr` 取用。本轮直接扫描**函数体范围内**的 8 B 字面量，命中
   `VA(0x1_1xxxxxxx) ∈ 字符串区`，再解析字符串 ⇒ **函数→模块**（◆ 可复核，`verify_submit.py §⑥`）。
   注意：不是靠 `adrp+add`（这些字符串实际用 `adrp+ldr` 从字面量池取，所以早前 `str_xref` 式“adrp+add 扫描”会 0 命中）。
3. **函数边界**：用既有 `work/s9port/s5_starts.npy`（42,007 项）/`s9_starts_full.npy`（41,650 项），关键函数入口全部核对在表内。
4. **同构判定**：prologue 字节、函数尺寸、BL 目标表逐项、以及关键块（构建者/Begin、state 机、End 读 `+0xC98`）逐指令对照。

---

## 二、S9 侧 8 条提交路径逐条解析（thunk `0x8F4080`）

> 全部 **◆**：BL site = 全镜像扫描；模块名 = 函数体字面量池字符串指针；上游 = BL 调用链（可再向上追）。

| # | BL site（file） | LR | 所在函数 | 模块（字符串 file） | 用途 / 上游（1–2 跳） | 调构建者？ | Begin/End 配对 |
|---|---|---|---|---|---|---|---|
| 1 | `0x8C5630` | `0x8C5634` | **`0x8C51A0`**（0x3420 B） | **sfw_front_capture_seq_monitor.c**（`0x20A1F40`） | **视频/电影 VdOut 请求链**：`0x526D10` 电影派发器 →（`0x52727C/0x5272A8`）`0x526700`/`0x526A30` →（`0x86CAA0`）`0x86CA90` VdOut 请求提交 →（`0x8C8D7C/0x8C9390/0x8C9420` 3 点）`0x8C85C0` 请求分发器 → `0x8C51A0` | **是**：`0x8C55FC bl 0x1CBF AED0`（=file `0x8C4ED0`）；块内直线、无跳入 | Begin 在本函数；End 由 End-only `0x8C3F70`（本函数 `0x8C75A4` 调用）→ End thunk `0x8F41C0` @`0x8C3FE0` |
| 2 | `0x8D6190` | `0x8D6194` | `0x8D5E30` | **sfw_front_module_prores_raw.c**（`0x20A2B80`） | ProRes RAW 路径；上游 `0x8EE7C0`（无 BL 调用者 = 表/回调驱动） | 否 | End @`0x8D636C` |
| 3 | `0x8D6858` | `0x8D685C` | `0x8D6790` | **sfw_front_module_raw_development.c**（`0x20A2BA0`） | RAW 显影；上游 `0x8EE9A0`/`0x8EEA60`/`0x8EEB20`（3 个表驱动 thunk，形态同 S5 `0x8C5FA0/0x8C6060/0x8C6120`） | 否 | End @`0x8D69A0` |
| 4 | `0x8D6C40` | `0x8D6C44` | 同 `0x8D6790`（第 2 提交点） | 同上 | 同上 | 否 | 同上 |
| 5 | `0x8D8D34` | `0x8D8D38` | `0x8D8B20` | **AF 区**（无字符串；上游 `0x37EE60` @`0x37F45C`，file `0x37xxxx` = AF 模块区） | AF 统计/取景（与 S5 `0x8AEF60` 同区同形） | 否 | 无 End（Begin-only） |
| 6 | `0x8DDB10` | `0x8DDB14` | `0x8DD3A0` | **sfw_front_module_still_isp_capturing.c**（`0x20A30B8`） | 静照 ISP 捕获；上游 `0x8C2140`/`0x8C2940`/`0x8C9F70`/`0x8CA0D0` 族 | 否；**自有 pas 循环** `0x8DDA98–0x8DDAC0`（plan=`sp+0xCD0`；`0x8DDA9C add x25,x0,#0xc98`；`0x8DDAA8 mov x0,x24` + `ldrb/strb/stp/add#0xc/cmp/b.ne`）**与 S5 `0x8B3EF8` 逐指令同构** ◆ | End @`0x8DDE34` |
| 7 | `0x8E00EC` | `0x8E00F0` | `0x8DFEB0` | **sfw_front_module_still_isp_processing.c**（`0x20A3170`） | 静照后处理；上游 `0x8E9F40`→`0x8EABA0`→`0x8EB7E0` / `0x8ED640`→`0x8EE640` | 否 | End @`0x8E06C8` |
| 8 | `0x8E0D70` | `0x8E0D74` | `0x8E0AD0` | **sfw_front_module_still_isp_readback_correction.c**（`0x20A31C0`） | 静照读回校正；上游 `0x8C2560`/`0x8C2670`/`0x8C2940`/`0x8C3980`/`0x8EB000`/`0x8ED640` | 否 | End @`0x8E13B0` |

**S9 构建者的第二个调用点（不在 8 个 Begin 提交点内）**：`0x8D5AE4 bl 0x1CBF AED0` 在 fn **`0x8D5570`**
（坐标换算族；调用者 `0x8D5B70` → `0x2E3C50` → `0x2E46B0/0x2E48A4`；BL 表与 S5 `0x8ABA90` 1:1 同构）。
对象填好后交给 **`0xD72060`**（@`0x8D5C2C`，S5 对应 `0xD52FE0` @`0x8AC114`）——**另一 ISP API，不是 BeginCapturingFrame**。

**S9 thunk `0x8F4080` 原文（◆，file/bytes）**：
```
08F4080 f353bea9 stp  x19,x20,[sp,#-0x20]!   08F4084 f30301aa mov  x19,x1    08F4088 f40302aa mov x20,x2
08F408C 01000090 adrp x1,#0x1cc2a000          08F4090 217840f9 ldr x1,[x1,#0xf0]
08F4094 230040b9 ldr  w3,[x1]                 08F4098 fe0b00f9 str x30,[sp,#0x10]
08F409C 80010035 cbnz w0,#0x1CC2A0CC          ← w0 是真参数：双锁路径
  w0==0: 08F40A0 mov w1,#2 ; 08F40A8 bl 0x1C336CCC(加锁) ; 08F40B8 bl 0x1D08FF80(=Begin)
  w0!=0: 08F40D0 bl 0x1C3372A4(另一加锁)       ; 08F40E8 b  0x1D08FF80(=Begin)
```
（对照 S5 `0x8CB110`：`0x8CB124 ldr w0,[x0]` 把调用者 w0 覆盖 ⇒ **S5 的 w0 是死参数**；`0x8CB140 b 0x1D771080` 单出口。）

---

## 三、S5 侧 8 条提交路径逐条解析（thunk `0x8CB110`）

| # | BL site（file） | LR | 所在函数 | 模块（字符串 file） | 用途 / 上游（1–2 跳） | 调构建者？ | Begin/End 配对 |
|---|---|---|---|---|---|---|---|
| 1 | `0x89C558` | `0x89C55C` | **`0x89C0E0`**（0x31C0 B） | **sfw_front_capture_seq_monitor.c**（`0x20A9DD8`） | **视频/电影 VdOut 请求链**：`0x4EC4B0` 电影派发器 →（`0x4ECB14/0x4ECB40`）`0x4EBDA0`、(`0x4ECB28`)`0x4EC180` →（`0x4EBEB0`/`0x4EC1FC`）`0x8402F0` VdOut 请求提交 →（`0x840300`）`0x89F2A0` 请求分发器 →（`0x89FDE0`/`0x8A0298`/`0x8A02E4` 3 点）`0x89C0E0` | **是**：`0x89C524 bl 0x1D2D1E60`（=file `0x89BE60`）；块内直线、无跳入 | Begin 在本函数；End 由 End-only `0x89AF30`（本函数 `0x89E4C4` 调用）→ End thunk `0x8CB210` @`0x89AF98` |
| 2 | `0x8AC3EC` | `0x8AC3F0` | `0x8AC310` | **sfw_front_module_prores_raw.c**（`0x20AA880`） | ProRes RAW；上游 `0x8C5DD0`（无 BL 调用者，表驱动，形态同 S9 `0x8EE7C0`） | 否 | End @`0x8AC888` |
| 3 | `0x8ACC78` | `0x8ACC7C` | `0x8ACBB0` | **sfw_front_module_raw_development.c**（`0x20AA8A0`） | RAW 显影；上游 `0x8C5FA0/0x8C6060/0x8C6120`（3 表驱动 thunk） | 否 | End @`0x8ACDD4` |
| 4 | `0x8AD07C` | `0x8AD080` | 同 `0x8ACBB0`（第 2 提交点） | 同上 | 同上 | 否 | 同上 |
| 5 | `0x8AF18C` | `0x8AF190` | `0x8AEF60` | **AF 区**（无字符串；上游 `0x374C50` @`0x375A64`，file `0x37xxxx`） | AF 统计/取景 | 否 | 无 End（Begin-only） |
| 6 | `0x8B3F7C` | `0x8B3F80` | `0x8B3840` | **sfw_front_module_still_isp_capturing.c**（`0x20AADA8`） | 静照 ISP 捕获；上游 `0x8980D0`/`0x898900`/`0x89A800`/`0x89AC30`/`0x8A0900` ← `0x8A0C10`/`0x8A0D40` | 否；**自有 pas 循环** `0x8B3EF8–0x8B3F20`（plan=`sp+0xC60`；源 `x24=sp+0x7DD`；源 param `+0x77..7A` 已被 `0x8B3078-84` 清 0 ⇒ pas=0，`pas_writers §④` ◆） | End @`0x8B41DC` |
| 7 | `0x8B63A0` | `0x8B63A4` | `0x8B6160` | **sfw_front_module_still_isp_processing.c**（`0x20AAE60`） | 静照后处理；上游 `0x8C0A80`→`0x8C16B0`；`0x8C4CD0`→`0x8C5C40` | 否 | End @`0x8B6918` |
| 8 | `0x8B700C` | `0x8B7010` | `0x8B6D60` | **sfw_front_module_still_isp_readback_correction.c**（`0x20AAEB0`） | 静照读回校正；上游 `0x8982B0`/`0x898680`/`0x898900`/`0x89A8D0`/`0x8C19C0`/`0x8C2E80`/`0x8C4CD0` | 否 | End @`0x8B71B8` |

**S5 构建者的第二个调用点**：`0x8ABFBC bl 0x1D2D1E60` 在 fn `0x8ABA90`（坐标换算 caller B；`0x8AC050`@`0x8AC0F4` 调用），
对象交 `0xD52FE0`（@`0x8AC114`）—— 非 Begin（与 S9 `0x8D5570`/`0xD72060` 对应）。

**S5 thunk `0x8CB110` 原文（◆）**：`08CB110 f353bea9 stp x19,x20,[sp,#-0x20]!` … `08CB124 000040b9 ldr w0,[x0]`
（覆盖调用者 w0）… `08CB12C bl 0x1CA3656C`（加锁）… `08CB140 d0bf1114 b 0x1D771080`（单出口，S9 是双出口+真 w0 分支）。

---

## 四、S9 ↔ S5 逐条映射表（含“视频路径/是否填 PAS”标注）

| # | S9 函数（提交点） | S5 函数（提交点） | 模块（两机同名 .c） | 结构证据 | 视频录制路径？ | S9 填 PAS？ | S5 填 PAS？ |
|---|---|---|---|---|---|---|---|
| 1 | `0x8C51A0`（`0x8C5630`） | `0x89C0E0`（`0x89C558`） | capture_seq_monitor | ◆ 同名模块字符串；◆ 上游 5 层链 1:1（派发器/请求提交/分发器/3 个 monitor 调用点）；◆ 构建者+Begin 相邻直线 | **是（两机相同）** | **是**（构建者，`!eep bit13=1`） | **是**（构建者，`!eep bit13=1`） |
| 2 | `0x8D5E30`（`0x8D6190`） | `0x8AC310`（`0x8AC3EC`） | prores_raw | ◆ 同名模块字符串；◇ 上游单 thunk（`0x8EE7C0`↔`0x8C5DD0`，均无 BL 调用者） | 否 | 否（plan `+0xC98` 无本函数写者） | 否（同） |
| 3 | `0x8D6790`（`0x8D6858`+`0x8D6C40`） | `0x8ACBB0`（`0x8ACC78`+`0x8AD07C`） | raw_development | ◆ 同名模块字符串；◆ 均为“3 表驱动 thunk（`0x8EE9A0/EA60/EB20` ↔ `0x8C5FA0/6060/6120`）+ 函数内 2 提交点” | 否 | 否 | 否 |
| 4 | `0x8D8B20`（`0x8D8D34`） | `0x8AEF60`（`0x8AF18C`） | AF 区（无字符串） | ◇ 同 file `0x37xxxx` 上游形态（`0x37EE60` ↔ `0x374C50`）；Begin-only 同 | 否 | 否 | 否 |
| 5 | `0x8DD3A0`（`0x8DDB10`） | `0x8B3840`（`0x8B3F7C`） | still_isp_capturing | ◆ 同名模块字符串；◆ **自有 pas 循环逐指令同构**（`0x8DDA98` ↔ `0x8B3EF8`） | 否 | ◇ 循环源是否恒 0 未复核（S5 为 0） | 0（源被清，`pas_writers §④`） |
| 6 | `0x8DFEB0`（`0x8E00EC`） | `0x8B6160`（`0x8B63A0`） | still_isp_processing | ◆ 同名模块字符串 | 否 | 否（同 S5 无 pas 槽写者，待复核 ○） | 否（回扫零命中 ◆） |
| 7 | `0x8E0AD0`（`0x8E0D70`） | `0x8B6D60`（`0x8B700C`） | still_isp_readback_correction | ◆ 同名模块字符串 | 否 | 否（同上） | 否（同上） |
| — | `0x8D5570`（`0x8D5AE4`，非 Begin） | `0x8ABA90`（`0x8ABFBC`，非 Begin） | 坐标换算族 | ◆ BL 表 1:1（`0x86B530↔0x83ECB0`、`0x86B510↔0x83EC90`、`0x516470↔0x4DFAA0`、`0x5044A0↔0x4CEBF0`、`0x8C42B0↔0x89B1E0`、`0x8C4ED0↔0x89BE60` …）+ 对象去另一 API（`0xD72060↔0xD52FE0`） | 否 | 对象非 Begin | 对象非 Begin |

**Begin/End 相关函数映射（◆ 除注明外）**：
| 环节 | S5 | S9 | 证据 |
|---|---|---|---|
| Begin 本体 | `0xD3B080`（记录 0x22B8；`memcpy 0xD20` @`0xD3B528`） | `0xD59F80`（记录 0x22C8；`memcpy 0xD20` @`0xD5A430`） | 前序报告 + 本轮调用点 |
| End 本体 | `0xD3F920`（`+0xC98` 读 @`0xD40650/0xD40A1C`） | **`0xD5EA90`**（`add #0xC98` @`0xD5F7D8`、`#0xCC8` @`0xD5F7F0`） | prologue 逐字节同（`f353b8a9 f40300aa f50b00f9 f71300f9 fe2b00f9 f70301aa f50302aa`）◆ |
| Begin thunk | `0x8CB110` | `0x8F4080` | 见 §二/§三原文 |
| End thunk | `0x8CB210`（6 调用点） | `0x8F41C0`（6 调用点） | ◆ 全镜像扫描 |
| End-only 小函数 | `0x89AF30` | `0x8C3F70` | ◇ 逻辑同构：读全局→`ldrb`→`cbnz`→（置 0）→ End thunk；S5 帧 `stp x19,x30,[sp,#-0x10]!` / S9 `stp x19,x20,[sp,#-0x20]!` |

---

## 五、视频录制路径归属的调用链证据（S5 与 S9 两侧）

### 5.1 S5（◆ 全部 BL 直读）

```
电影命令派发器 0x4EC4B0（file 0x4EC4B0，0x930 B；prologue f353b6a9 f55b01a9 f76302a9 f96b03a9 fb7304a9）
  ├ 0x4ECB14 / 0x4ECB40 → 0x4EBDA0（VdOut 请求构造，0x3E0 B）
  ├ 0x4ECB28            → 0x4EC180（0xC0 B）
  └ 0x4EC6FC / 0x4ECCDC → 0x93C350 → 0x4A6D90 → 0x939F40 → 0x89AF30（End-only）
        │
        ▼
0x8402F0（VdOut 请求提交，0x130 B）──0x840300──► 0x89F2A0（请求分发器，帧 0x1790）
        │                                              ├ 0x89FDE0 type 0x66 → 0x89C0E0
        │                                              ├ 0x8A0298 type 0x67 → 0x89C0E0
        │                                              └ 0x8A02E4 type 0x68 → 0x89C0E0
        ▼
0x89C0E0（capture_seq_monitor，0x31C0 B）
  0x89C520  mov x0,x19            ; capture_ctx
  0x89C51C  add x3,x0,#0xBDC      ; dest = plan(sp+0x930)+0xBDC
  0x89C524  bl  0x1D2D1E60        ; ★ builder 0x89BE60（填 plan+0xC98/CA4/CB0/CBC）
  0x89C540  bl  0x1D3015A0        ; 0x8CB5A0 辅助填充
  0x89C554  mov w0,#0
  0x89C558  bl  0x1D301110        ; ★ thunk 0x8CB110 → Begin 0xD3B080
```
⇒ **视频/电影档进入、录制起停、输出配置**都会打到这条 monitor；它是唯一同时含 builder+Begin 的提交路径。

### 5.2 S9（◆ 同层同构）

```
S9 电影命令派发器 = 0x526D10（0x920 B；prologue 与 S5 0x4EC4B0 逐字相同；adrp 表基 0x1C85D000 vs S5 0x1CF22000）
  ├ 0x52727C / 0x5272A8 → 0x526700（0x330 B；与 S5 0x4EBDA0 同 prologue f353aea9…，BL 表 1:1）
  ├ 0x527290            → 0x526A30（0xD0 B；与 S5 0x4EC180 同 prologue f353b1a9…）
  └ （同层）            → 0x949680 → 0x8C3F70（End-only；S5 为 0x939F40→0x89AF30）
        ▼
0x86CA90（VdOut 请求提交，0x130 B，prologue 与 S5 0x8402F0 逐字节同）──0x86CAA0──► 0x8C85C0（分发器，帧 0x17B0）
        │                                               ├ 0x8C8D7C / 0x8C9390 / 0x8C9420（3 点）→ 0x8C51A0
        ▼
0x8C51A0（capture_seq_monitor，0x3420 B）
  0x8C55EC  add x3,x25,#0xBDC     ; x25 = plan（sp+0x990 区）
  0x8C55FC  bl  0x1CBF AED0       ; ★ S9 builder 0x8C4ED0
  0x8C560C  bl  0x1CC2A5A0        ; 对应 S5 0x8CB5A0
  0x8C562C  mov w0,#0
  0x8C5630  bl  0x1CC2A080        ; ★ thunk 0x8F4080 → Begin 0xD59F80
```

> S9 Begin 后附加分支与 S5 不同（`0xD5A434–0xD5A448 bl 0x1D05F460` 对 S5 `0xD3B534–0xD3B544 bl 0x1D741010`），
> 两者都只填 outblock/几何块，**不碰 pas**（deep_record_fill §六）。

---

## 六、关键问题回答

### 6.1 “S9 视频 60p 有 PDAF 而 S5 没有，是否因为 S9 视频路径调构建者、S5 不调？” → **否（证伪）**

**证据链（全部 ◆）**：
1. 两机**唯一**调 begin_in 构建者的提交路径都是 capture_seq_monitor（S5 `0x89C524`；S9 `0x8C55FC`），
   而 capture_seq_monitor 就是电影/VdOut 请求链的落点（§五）⇒ 两机**视频路径都调构建者**。
2. 两机构建者写入的 pas 值同为 `!eep_fix+0x188D8.bit13`（官方 eep `0x0713` ⇒ bit13=0 ⇒ 写 1）：
   S5 站点 `0x89F898`（fn `0x89F2A0`，ctx `sp+0x158`+0x3C）、`0x8ABC2C`；S9 `0x8C944C`（fn `0x8C85C0`，ctx `sp+0x160`+0x5C）、`0x8D5714`。
3. 两机构建者+Begin 块**内部无分支**（全镜像 B/B.cond/CBZ/TBZ 目标扫描：无任何分支从块外*跳入*块内）；
   到达该块的路径上“填 pas + 提交 Begin”无附加条件（函数前段条件旁路只决定该函数其它分支）。
⇒ 该层不能解释 S9/S5 的 PDAF 差异；上级“差异只能是走哪条提交路径/是否调构建者”的前提**不成立**。

### 6.2 那么“其它差异”在哪（本层与相邻层可确证的清单）

| # | 差异 | S5 | S9 | 等级 | 与 PAS 的关系 |
|---|---|---|---|---|---|
| D1 | Begin 记录尺寸 | `0x22B8` | `0x22C8`（+0x10） | ◆ | 不改 pas 偏移（`memcpy 0xD20` 前缀同，pas 仍 +0xC98） |
| D2 | pas 源 ctx 偏移 | `ctx+0x3C` | `ctx+0x5C` | ◆ | 同值（eep bit13），仅结构版本 +0x20 |
| D3 | 变更检测 ctx 偏移 | `+0xF2C` 起 | `+0xF4C` 起 | ◆ | 只读比较，不写 pas |
| D4 | eep bit13 站点 | `0x89F898`/`0x8ABC2C` | `0x8C944C`/`0x8D5714` | ◆ | 同源同极性 |
| D5 | thunk 的 w0 | **死参数**（`0x8CB124 ldr w0,[x0]` 覆盖） | **真参数**（`0x8F409C cbnz w0`，两条加锁路径） | ◆ | 与 PAS 无关；但影响“可替换 4 B 槽”的选点（见 §七） |
| D6 | Begin 后 outblock 子函数 | `0x1D741010` | `0x1D05F460` | ◆ | 只填 outblock/几何 |
| D7 | 视频请求 builder（4 状态机） | `0x847CB0`（0x4C0 B） | **`0x874BB0`**（0x4B0 B；prologue/状态机/构造路径逐指令同构） | ◆/◇ | **两机 state==2 都把 enable 类比字段写 0**：S5 `P+0xE64`@`0x847F38`；S9 `+0xD6C`@`0x874E50`（◇ 结构差 0xF8） |
| D8 | `+0xE64`/`+0xD6C` 读点 | `+0xE64` 的 ldrb 读点：`0x4A5784`（fn `0x4A01C0` 0x67B0 B；**经复核是 debug 字段打包器**——`mov w1,#0xe60; strh w1,[x19,#0xe6c]` 把字段 offset+值成对打包，**不是 CE 语义**）、`0x5C9A2C`（fn `0x5C9510` 位域写者）、`0x8480A8`（builder 自身）、`0x1DA48A4`（fn `0x1DA2D90`，○ 未定性） | 候选 `0x26552C`/`0x266058` 读 `+0xD6C`（fn `0x2654E0`/`0x265B20`，○ 未定性） | ○ | 534 §一“CE 串行化 0x4A56E0 区读 P+0xE64”需重核：该区 0x4A5784 实为 debug 打包；真正 CE 读点仍在 ○ |
| D9 | begin_in 消费者门 | `[ctx+0x318]+0xC98/CA4`（8 站点） | 同结构、**12 站点**（`deep_s9_request §4.4` ◇） | ◇ | 真正的“生效/被清”层，需运行期 |

**结论**：S9/S5 的 60p PDAF 差异不在“提交路径/构建者”层；也不在“视频请求 builder 写 enable”层（两机都写 0）。
剩余候选集中在 **D8/D9（消费者/CE 调度）** 与 **运行期活跃记录实例**：即 S5 30p 的 PD 数据来自 `begin_in`（534 §8.3 B 链），
60p 是否仍是同一条 active 记录（且 CE 是否按 60p 的 strip/几何去消费它）是唯一未判定的问题。

---

## 七、模式条件化（h/fps/SDM）与门控设计

### 7.1 该提交路径是否带 h/fps/SDM？→ **不带（◆）**
- pas 4 字节值 = `!eep_fix+0x188D8.bit13` 的常量，与模式无关（S5/S9 同源；deep_record_fill §3.3）；
- capture monitor 里的 plan↔ctx 变更检测（S5 `0x89DC6C–0x89DCB4` / S9 `0x8C5D5C–0x8C5DA0`）只比较 pas/几何旧值，**不读 h/fps/SDM**；
- `record+0x16C` **不在 Begin 提交路径**（提交函数中 0 命中），只在视频请求 builder 里被读：
  S5 `0x847E54 ldr w19,[x20,#0x16c]`；S9 `0x874E18 ldrh w0,[x20,#0x16c]`、`0x874F0C` ⇒ 之后由 `0x836890`（S5）/S9 对应解析为流 id。
- ⇒ 任何“只影响 60p(h1v3)”的补丁**不能**放在本层盲写，必须在**外部采样点**取 h/fps 后条件写。

### 7.2 外部采样点（file 偏移，◆）
| 量 | 采样点 | 指令/语义 |
|---|---|---|
| **SDM h** | **S5 file `0x8AE478`**（fn `0x8AE430`） | `814a4079 ldrh w1,[x20,#0x24]`（`x20` = SDM 结构，来自 `0x8AE464 bl 0x1D283510`；同块 `0x8AE474 ldrh w0,[x20,#0x3e]`=Hact、`0x8AE484 +0x40`=Vact、`0x8AE4A0 +0x26`=v）⇒ `SDM+0x24 = h`，h≥2 相位被片内相加（534 §二） |
| **TG 查表** | **S5 file `0x9823D0`** | u16 记录表（0x10 B/项，`0x982408 ubfiz x4,x2,#4,#0x10`；`0x98240C ldr w4,[x6,x4]`；`0x982418 cmp w0,w4`）—— 用于 (eSM/帧率) 查表判定 59.94 |
| **record+0x16C** | S5 `0x847CB0`（builder，`0x847E54`）/ S9 `0x874BB0`（`0x874E18`） | 视频流 id 输入；`0x836890(id)` 解析出记录几何（deep_mode_templates §二） |

### 7.3 门控设计（只用于将来**其它层**补丁；当前提交层 pas 已 =1，无需补）

- **判据式**：`(SDM.h == 1) && (fps == 59.94)` —— 仅命中 h1v3-SDM10（FF 1080p60）与 APS-C 60p（SDM13，h=1）；
  若要把范围再收窄到“仅 h1v3”，再叠加 `eSM == 46 或 SDM 指针 == SDM10 表项`（`0x20C4870` 区，534 §8.5）。
  注意：**SDM==10 单独不够**（eSM46@30fps 可能也映射 SDM10，534 §8.5 已警告）。
- **落点**（任选其一，均需单变量 + 过门禁）：
  - 请求层 H1/H2（534 §8.5）：`file 0x847A50` 原 `21008052`→`bl cave1`；`file 0x847F38` 原 `7f923939`→`bl cave2`；
    cave 里读 `0x8AE478` 的 h（当前 SDM）与 TG 结果，条件成立才写 `P+0xE64=1`（+影子 `+0x1EEC`）。
  - **若将来证明提交层需要补**（本报告不支持，仅备选）：S5 有**免费 4 B 槽** `file 0x89C554`（原 `00008052 mov w0,#0`；
    因 thunk `0x8CB124 ldr w0,[x0]` 覆盖 w0 ⇒ 该指令是死参数），可换成 `bl cave`（cave 内改 `plan+0xC98..` 后 `ret`，
    无需恢复 w0/x1/x2——thunk 前 x1=plan、x2=outblock 在 `0x89C54C`/`0x89C548` 已设好，cave 不得破坏 x1/x2）。
  - **S9 侧同位置不可用**：S9 thunk 的 w0 是活参数（`0x8F409C cbnz w0`），`0x8C562C mov w0,#0` 不能换；S9 是参照机，不需要补。

---

## 八、未闭环（○）

1. **运行期活跃提交路径/活跃记录实例配对**：静态只能定位 8 个提交点；60p 到底走哪条、`[ctx+0x318]` 指向哪一族记录
   （池记录 `+0xB64=0` vs 静态模板族 `+0xB64=2`）必须 L0 录制中采样（相机上线后执行）。两机 thunk LR 集合已给全（§二/§三）。
2. **D7/D8（S9 `+0xD6C` ↔ S5 `+0xE64` 的 0xF8 结构映射）** 只有指令序列同构（◇），未用消费者闭合；
   且本轮复核发现 534 §一引用的 `0x4A56E0 区` 读点 `0x4A5784` 实为 **debug 字段打包器**（把 `+0xE60…` 逐字节带 offset 打包），
   **不是 CE 语义** ⇒ “P+0xE64 的 CE 消费者”需重新定位（○）。若 D7 成立则“两机视频请求都不请求 PAS”，会把差异进一步推向 D9。
3. S9 三条 still/prores 路径的 `plan+0xC98` 写者未逐函数回扫（S5 已扫：全 0）；代码同构但未重复验证。
4. AF 两条路径的模块名未取得字符串（无字符串字面量）；按 file `0x37xxxx` 区域 + 上游形态判定为 AF（◇）。
5. S9 End-only `0x8C3F70` ↔ S5 `0x89AF30` 为逻辑同构（◇，prologue 帧形不同），配对关系由双方调用者结构推断。

---

## 九、可复跑

```bash
source work/mac/env.sh; cd "$LUMIX_ROOT"
# 本报告全部关键事实（两机 thunk/LR/构建者/Begin 原文、state2 enable 写入、SDM h 点、模块字符串映射）
.venv-mac/bin/python work/s9port/open/deep_submit_art/verify_submit.py
# 上游调用树（任意函数）：BL 全镜像调用者 + 包含函数
.venv-mac/bin/python - <<'PY'
import sys; sys.path.insert(0,'work/s9port/open/deep_submit_art')
from trace import show_tree
show_tree('s9',0x8C51A0,depth=3); show_tree('s5',0x89C0E0,depth=3)
PY
```
产物：`work/s9port/open/deep_submit_art/{xr.py,trace.py,verify_submit.py}`；本报告即其输出的人工整理版。

**边界声明**：纯离线静态分析；未上机、未跑模拟器、未写任何字节、未调用 `lumix_test_gate`（无上机动作）。
文中所有“补点/cave/门控”均为离线设计单，真机/模拟器前必须重新走六道门（`lumix_test_gate`）并过 denylist。
