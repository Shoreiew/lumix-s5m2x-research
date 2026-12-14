# deep-video-record-source · 60p 活跃 stats 记录来源锚定、begin_in/pas 缺失机理、A666C 生产者、最小实验

> 子代理 `deep-video-record-source`，2026-12-10 14:08–14:4x（时间盒 55 min），**纯离线**（禁相机/USB/模拟器）：
> 只读 `work/compress_pr_app.bin`（S5M2X V2.7 / MC8223X，36,160,000 B，VA 基址 `0x1_1CA36000`）
> 与既有报告；**未连相机、未碰 USB、未跑模拟器、未写任何字节** ⇒ 无上机动作，不涉及 `lumix_test_gate`。
> 换算：**file = VA − `0x1_1CA36000`**；**PA = VA + `0x3_00000000` = `0x4_1CA36000` + file**。
> 证据等级：**◆ 指令/字节直读可复核**｜**◇ 多源自洽强推断**｜**○ 未闭环**。
> 上级真机证据（536 §五/§八，◆ 2026-12-10 14:2x）作为本报告输入，不作重复验证。

---

## 〇、结论先行（含 2 条对上级前提的修正）

1. **◆ 活跃记录池已锚定 = `BeginCapturingFrame` 的“命令 2”池 `0x1_17B74398`（5 槽，stride `0x22B8`）。**
   真机 5 个池成员 `0x1_17B74398/0x1_17B76650/0x1_17B78908/0x1_17B7ABC0/0x1_17B7CE78` 恰好是
   `0x1_17B74398 + n*0x22B8`（n=0..4）⇒ **= Begin 池表第一项（file `0xD3F860` 字面量）+ 5 槽池**。
   End 侧同一池由 `type=(process_id>>20)&0xFF == 2` 选中（file `0xD3FE54–0xD3FE78`，字面量 `[0x1D778000+0xA68]=0x1_17B74398`，index≤4）。
   Begin 池选择：`cmd=[sp+0x6c]`，`cmd==2` → `file 0xD3C3F4` → 池 `0x1_17B74398`，槽数 5（`file 0xD3C408 mov w19,#5`）。
   ⇒ **真机 536 §八“5 个不同活跃记录来回轮换”= 该池满槽轮换，不是 5 个池。**

2. **◆ “命令 2”由 `begin_in[0] = plan+0x10` 决定**：Begin 内 `0xD3B0E0` 把 `plan+0x10` 拷到局部 begin_in，
   file `0xDF49A0` 解析：`w4=[begin_in]`，`w4==1` ⇒ 写 `cmd=2`（file `0xDF4A64–0xDF4A68`；`w4==4`→cmd4，`w4==2` 走组合判据→cmd3/4）。
   **静态写 `plan+0x10 = 1` 的提交路径只有 3 条**（◆ 逐指令 + 字面量直读）：
   - **视频 capture monitor `0x89C0E0`**：`0x89C4CC bl 0x89BB70`，后者把字面量 `file 0x89BD00 = u64 0x1` `str d0,[plan+0x10]`（`0x89BBB0`）；
   - **AF 路径 `0x8AEF60`**：`0x8AF134`/`0x8AF1D0` `str w1/w0=1,[plan+0x10]`（**Begin-only，无 End ⇒ 其记录不会被 End 投递，排除**）；
   - **still_isp_capturing `0x8B3840`**：`0x8B3D28 str d0,[plan+0x10]`，字面量 `file 0x8B4B10 = u64 {1,0}` ⇒ `begin_in[0]=1`（同一 cmd2 池，**保留为第二候选**）。
   其余：still_isp_processing `0x8B6160` 写 `{2,1}`（→cmd4，另一个池）；prores/rawdev/readback 三路径本函数内无 `plan+0x10` 直接写者（○，可能经 callee，非本轮目标）。
   ⇒ **60p 每帧 stats 记录来源的静态首选 = 视频路径 `0x89C0E0`；备选 = still `0x8B3840`；运行期用 Begin thunk LR 判别（§五 E0）。**

3. **★ 修正一：视频路径的 plan 确实调用了构建者 `0x89BE60`，但它的 pas 源 `ctx+0x3C..0x3F` 在派发器里被“另一条分支”整块清零 ⇒ 记录 pas 恒 0。**
   派发器 `0x89F2A0`（唯一调用者 `0x840300`，即 `0x8402F0` VdOut 请求提交）：
   - `0x89F428 ldrb w2,[x28]`（x28 = 请求对象）→ `0x89F4B4 strb w2,[sp+0x188]` = **`ctx+0x30 = [request+0]`**；
   - `0x89F830`：`ldrb w0,[sp,#0x188]`；**`0x89F834 cbz w0, 0x89FD00`**（bytes `60260034`）
     ⇒ 该字节为 0 时**整段 eep 标志站（`0x89F838–0x89F8CC`）跳过**；
   - 该站才会写 `ctx+0x3C..0x3F = !eep_fix+0x188D8.bit13`（`0x89F898 eor x1,x0,#0x2000`、`ubfx #0xd,#1`、`0x89F8A0–0x89F8AC` 四连 `strb`）；官方 eep `0x0713` bit13=0 ⇒ 4 字节全 1；
   - 跳过分支 `0x89FD00–0x89FD28` 反而**显式清零** `ctx+0x32` 与 `ctx+0x37..0x45`：
     `0x89FD0C strb wzr,[sp,#0x197]`（ctx+0x3F）、`0x89FD28 stur d0,[x0,#-0xa1]`（x0=sp+0x230 ⇒ 目标 sp+0x18F=ctx+0x37，d0=0，覆盖 ctx+0x37..0x3E）
     ⇒ **`ctx+0x3C..0x3F=0`**；
   - 构建者 `0x89BE60` 的 pas 循环（`0x89BFEC–0x89C004`，bytes `60f20291 22144038 02000039 1ffc0029 00300091 1f0003eb 61ffff54`）
     读 `ctx+0x3C..0x3F` 写 `plan+0xC98/CA4/CB0/CBC` ⇒ **plan 的 4 路 pas 使能全 0**；
     Begin `0xD3B080` `memcpy(记录,plan,0xD20)`（`0xD3B51C–0xD3B528`）⇒ **记录 `+0xC98/CA4/CB0/CBC=0`**，与 536 §五/§八 真机 100% 吻合。

4. **★ 修正二：`[request+0]` 在全部 4 个 VdOut 提交构造器里被显式清 0、且无任何置 1 写者（◆）。**
   `0x8402F0` 的 4 个调用点 = `0x4EBEB0`/`0x4EC1FC`/`0x84C688`/`0x84E3A8`；各自请求对象起始字节写：
   `0x4EBE88 strb wzr,[sp,#0x50]`、`0x4EC1EC strb wzr,[sp,#0x20]`、`0x84C4F8 strb wzr,[sp,#0x70]`、`0x84E2F4 strb wzr,[sp,#0x70]`
   （bytes 全为 `ff..0139` 形态）；派发器内对 `[x28]` 只有读无写（`0x89F3DC/0x89F428/0x89FD30`）。
   ⇒ **凡经 `0x8402F0 → 0x89F2A0` 的视频请求，`ctx+0x30` 恒 0 ⇒ pas 源恒 0。这是所有视频模式（含 30p）共有的结构事实，不是 60p 特有，也不是“缺构建者/缺结构拷贝”。**
   该结论**修正** `deep_record_fill §〇-4/§三` 与 `deep_ce_command §〇-1` 中“视频 plan pas=1”的假设（它们漏掉了派发器的清零分支）；
   与 `534` 的“S5 视频请求层不请求 PAS”一致，但把断点从“请求层 `P+0xE64`”精确到 **`0x89F834` 这个 ctx+0x30 门**。

5. **◆ `record+0xB64=0x010101` 的 plan 写者已定位 = 辅助填充函数 `0x8CB5A0`（不是构建者）。**
   `0x8CB5E4 add x19,x22,#0xB30` 后：`0x8CB71C strb w0,[x19,#0x34]` = plan+0xB64 ← `[x21+0xC5]`，
   `0x8CB724 strb w0,[x19,#0x35]` = +0xB65 ← `[x20+0xA]`，`0x8CB72C strb w0,[x19,#0x36]` = +0xB66 ← `[x20+0xB]`
   （bytes `60d20039/60d60039/60da0039`）；`x21=0x896CD0(*(u32*)(obj+0xC))`、`x20=0x8039E0(*(u32*)(obj+8))`（`0x8CB5D0/0x8CB5DC`）。
   视频路径在 `0x89C540 bl 0x8CB5A0`（builder 之后）⇒ 真机 `+B64..B66=01 01 01` 与该辅助填充完全同源。
   8 条提交路径都调用 `0x8CB5A0`（调用点 `0x89C540/0x8ABFD8/0x8AC734/0x8ACF8C/0x8B3F68/0x8B638C/0x8B6FF8/0x8B7B54`）⇒ **B64 三元组只能证明“记录来自 8 条栈 plan 之一”，不能单独区分路径**；路径判别仍需 Begin thunk LR。

6. **◆ `record+0x1C68/+0x1C6C` 不在 app 记录构建层**：Begin 只 memset `0x22B8` + memcpy 前 `0xD20`，
   `+0x1C68` 在拷贝范围外 ⇒ 恒 0；End 用 `+0x1C6C` 状态字做门（`0xD40758–0xD4076C`：
   `if u32[record+0x1C6C]!=0 then param+0x90=record+0x1C68 else NULL`）⇒ **描述符生产者在本 app 之外（RTOS/ISP/CE，与 deep_ce_command §〇-4 一致）**。
   真机 `+0x1C6C=0` ⇒ `[ctx+0x368]=param+0x90=NULL` ⇒ 即便将来把 pas 强开，CE 侧描述符仍是第二道缺口（§四判据表）。

7. **A666C 生产者（◆）**：`A666C = u32@0x1_160B666C`（PA `0x4_160B666C`）是 **PAS 状态机/事件链的输出**，不是独立门开关：
   - **状态 setter `file 0x6312B0`**（函数 0x6312B0..0x631334）：`0x631304 str w0,[x1]`、`0x631330 str w0,[x2]`（`w0=0..5`，`w0==2` 且旧值>1 时改写 4）；
   - setter 的**唯一调用者** = `file 0x6814F0`（函数 `0x681410`，PAS 事件处理/推进函数），
     其 3 个调用点 `0x640418(w0=2)`、`0x6414DC(w0=1)`、`0x641A9C(w0=5)` 全部位于 PAS 事件/完成处理代码区（0x640000–0x641B00）；
   - **clearer `file 0x630DB4`**（函数 `0x630D10` 内 `str wzr`）在 PAS 停止/清除时写 0；
   - C2（`0x630580`：`A666C!=0 && A6658 bit1`）与 C3（`0x630560`：`A666C!=0`）只是**读它**。
   ⇒ 录制期 `A666C=0` 的语义 = **PAS 事件链一次都没跑过**（冷启动 BSS 初值 0，没有被 setter 写、或被 clearer 清 0），
   **不是“另一个独立使能没打开”**。它与 begin_in pas=0 形成同一因果闭环：pas=0 → StatPas 入口 ret → CE 不配置 → 无 PAS 事件 → 状态 setter 不跑 → A666C=0
   （536 §四“只置 A6658 bit1 不触发”即此因；A666C=0 使 C2/C3 仍假）。
   ⚠ 历史对照：`o1_event_synth §二.4` 引 529 §38 的 60p 采样 `A666C=0x00010100≠0`、`A6654=0x00010101`、`A6658=0x00040000`；
   与本轮 536（14:2x）`A6654=0/A6658 bit1=0/A666C=0` 不一致 ⇒ **A666C 是会话/状态相关的**（低字节 u8 状态此前也为 0，差异在 +1/+2 字节），
   判读必须同 boot、录制中采样；**以 536 为当前 h1v3 录制条件的最新证据**，旧值不推翻“冷启动录制期=0”的结论，但说明其字节 1/2 另有写者（○ 未定位）。

8. **最小实验（§五）核心判断**：记录层 patch 只能解决 StatPas 的**入口门**；若 `+0x1C6C` 仍 0，
   CE 侧仍无 PAS 描述符 ⇒ 不保证出事件。**先单变量验证“记录+0xC98=1”是否成立、End/RTO 是否回填 `+0x1C6C`**，再谈事件层。

---

## 一、历史遍历（六道门①：症状/地址/函数名）

实读：`analysis/536`（新真机证据）、`analysis/534`（§一/§八/§九）、`analysis/529`（§35/§38/§40/§41/§43）、
`analysis/533`、`work/s9port/open/{deep_record_fill,deep_s9_submit,deep_record_consume,deep_ce_command,o1_event_synth,o3_propagation}.md`、
`work/s9port/port/{pas_event,pas_recon,beginin_active,ce_pas}.md`、`work/ctl/{live60.py,watch_pools.py,camread.py}`。

| 症状/地址 | 历史结论 | 已证伪? | 与本报告异同 |
|---|---|---|---|
| `[ctx+0x318]` 活跃记录 = Begin 池记录（`req+0x40` 单链） | deep_record_consume §〇-2/§2.3 ◆ | 否 | 同题；本轮补**池身份=cmd2/0x1_17B74398 5 槽** |
| 视频路径 `0x89C0E0` 调构建者、填 pas=1 | deep_record_fill §〇-4、deep_s9_submit §〇-4、deep_ce_command §〇-1 | **部分被本轮修正** | 构建者确实被调，但**源 `ctx+0x3C..3F` 被派发器清零** ⇒ 实际写 0 |
| 派发器 `0x89F2A0` eep bit13 站点写 `ctx+0x3C..3F=!bit13` | deep_record_fill §3.3 ◆ | 否（写者正确） | 本轮补：**该站被 `ctx+0x30` 门跳过时另有清零分支**（漏项） |
| “S5 全镜像无 begin_in 非零传播写者/无 +0x20 转换” | deep_instance_base/o3（◆） | 否 | 与“视频路径不填 pas”同向；但**原因不是缺写者，而是源被清零** |
| `+0xB64` 记录层无写者（恒 0） | deep_record_fill §〇-6/§五 | **本轮修正** | 构建者不写，但**辅助填充 `0x8CB5A0` 写 plan+0xB64/65/66**（真机 0x010101 与之同源） |
| `P+0xE64=0` = 视频不请求 PAS（最早断点） | 534 §一/§八 ◆ | 否（结论方向） | 本轮把“记录层为何也没有 pas”补上：**派发器 ctx+0x30 门**；并指出这不只 60p，而是全部视频请求 |
| `A666C` 状态门（C2/C3） | pas_event §3.4/§4.2、o1_event_synth §二/§三 ◆ | 否 | 本轮补 setter 唯一调用者 `0x6814F0`/fn 0x681410 及 3 个 w0 值、clearer 0x630DB4 |
| 60p 采样 `A666C=0x10100≠0` | 529 §38（旧） | 与新证据冲突 | 536：冷启动 h1v3 录制期 A666C=0 ⇒ A666C 会话相关（○ 字节 1/2 写者） |
| 运行期 devmem3 写 record+0xC98=1 无效 | 536 §六（◆ 负） | 否 | 本轮解释：记录每帧 memset+memcpy 重建，数据补丁必然被覆盖；且 devmem3 无 cache 维护 ⇒ **必须代码补丁**（§五） |
| `record+0xB64=2` 属静态模板 B | deep_record_fill §〇-6 | 否 | 与真机活跃记录 0x010101 不同 ⇒ 活跃记录确非模板 B（536 §三 的 BI 采样才是模板 B） |

---

## 二、活跃记录来源链（◆ 逐指令 + 字面量直读）

### 2.1 池身份（把“5 个池成员”钉到 cmd2 池）

```
VA 0x1_17B74398 / 0x1_17B76650 / 0x1_17B78908 / 0x1_17B7ABC0 / 0x1_17B7CE78
  = 0x1_17B74398 + n*0x22B8 (n=0..4)                       ← 真机 536 §八
Begin 池字面量（file，u64 值）：
  0xD3F860 = 0x1_17B74398   ← cmd2（5 槽：0xD3C408 mov w19,#5）
  0xD3F868 = 0x1_17B67338   ← cmd3（3 槽）
  0xD3F870 = 0x1_17B6DB68   ← cmd4（3 槽）
  0xD3F878 = 0x1_17B5E848   ← cmd5（2 槽）
  0xD3F880 = 0x1_17B62DC0   ← cmd6（2 槽）
End 池表（data slot，file 0xD42000 + off）：0xA38=0x1_17B67338, 0xA40=0x1_17B6DB68,
  0xA48=0x1_17B5E848, 0xA50=0x1_17B62DC0, 0xA68=0x1_17B74398
End 选择：w22=(process_id>>20)&0xFF；w22==2 → 0xD3FE54（index≤4, pool [0xA68]）；
  w22==3 → [0xA38]；w22==4 → [0xA40]；w22==5 → [0xA48]；w22==6 → [0xA50]
```
⇒ **真机采到的 5 槽 = cmd2 池，不是“5 个不同池”；ch0/ch1 交替只是该池 5 条记录轮换。**

### 2.1b 全部 Begin 提交点（8 点 / 7 函数，◆ 全镜像 BL 扫描）与视频上游

```
0x8402F0（VdOut 请求提交）──0x840300──► 0x89F2A0（派发器）──{0x89FDE0/0x8A0298/0x8A02E4}──► 0x89C0E0（capture_seq_monitor）
0x847CB0（视频请求 builder，state 机/calc_in）——★不调用 Begin★，P+0xE64 不在 CE 链上（deep_ce_command §〇-2 ◆）
thunk 0x8CB110 的调用者（= 全部 Begin 提交点）：
  #1 0x89C558 在 0x89C0E0（capture_seq_monitor，视频/电影 VdOut 链）  ← 本报告主候选；plan=sp+0x930
  #2 0x8AC3EC 在 0x8AC310（prores_raw）                              ; plan=sp+0x9C0
  #3 0x8ACC78 在 0x8ACBB0（raw_development）                          ; plan=sp+0x6E0
  #4 0x8AD07C 在同 0x8ACBB0（第 2 提交点）                            ; 同上
  #5 0x8AF18C 在 0x8AEF60（AF 区；Begin-only，无 End）                 ; plan=sp+0x310
  #6 0x8B3F7C 在 0x8B3840（still_isp_capturing）                      ; plan=sp+0xC60 ← 第二候选（同 cmd2 池）
  #7 0x8B63A0 在 0x8B6160（still_isp_processing）                      ; plan=sp+0x720
  #8 0x8B700C 在 0x8B6D60（still_isp_readback_correction）             ; plan=sp+0xA50
辅助构建者 0x89BE60 的调用者只有 #1（0x89C524）与坐标换算 0x8ABA90（0x8ABFBC，对象交 0xD52FE0，非 Begin）
```
⇒ 在录制链上可能每帧触发 Begin 的只有 #1（视频链）；#2/#3/#7/#8 为 ProRes/RAW/静照，不随 60p 录制逐帧发生；
#5 无 End（不投递）；#6 只在静照捕获时发生（但与 #1 共池，运行期仍以 LR 判别，见 E0）。

### 2.2 cmd2 的产生（begin_in[0]=plan+0x10=1）

```
thunk 0x8CB110 → Begin 0xD3B080:
  0xD3B0E0 memcpy(sp+0x1A8, plan+0x10, 0xAE8)     ; begin_in 局部副本
  0xD3B0F0 memcpy(sp+0xA0,  plan+0xBDC, 0x108)    ; 几何块
  0xD3B10C bl 0xDF49A0(begin_in, 几何块, &cmd)
  0xD3B31C w0 = [sp+0x6C] = cmd
  cmd==2 → 0xD3C3F4：x0=[0xD3F860]=0x1_17B74398，w19=5，按 [pool_counter] 找空槽（[rec+0x22B0]==0）
  0xD3B4F8..0xD3B528 memset(记录,0,0x22B8); memcpy(记录, plan, 0xD20)
解析器 0xDF49A0：w4=[begin_in]；w4==1 → [cmd]=2（0xDF4A64）；w4==4 → 4；w4==2 → 组合判据→3/4
```

**写 `plan+0x10=1` 的提交路径（◆）**

| 提交函数（file） | 写点（file/bytes） | 值 | Begin↔End？ | 结论 |
|---|---|---|---|---|
| 视频 capture monitor `0x89C0E0` | `0x89C4CC bl 0x89BB70` → `0x89BBB0 str d0,[x19]`；d0=字面量 `file 0x89BD00 = 0x1` | `plan+0x10=1, +0x14=0` | 有（End-only `0x89AF30`） | **首选来源** |
| still_isp_capturing `0x8B3840` | `0x8B3D28 str d0,[plan+0x10]`；d0=字面量 `file 0x8B4B10 = {1,0}` | 1,0 | 有（`0x8B41DC`） | **备选**（同池） |
| AF `0x8AEF60` | `0x8AF134/0x8AF1D0 str w?=1,[plan+0x10]` | 1 | 无 End | 排除（记录不会被投递） |
| still_isp_processing `0x8B6160` | `0x8B62BC str d0`；d0=`file 0x8B6A80 = {2,1}` | 2,1 | 有 | cmd4/另一池 |
| prores `0x8AC310`、rawdev `0x8ACBB0`、readback `0x8B6D60` | 本函数无 `plan+0x10` 写者 | 0 | 有 | ○（可能经 callee；不影响本判据） |

> 判别方法（运行期、只读）：Begin thunk `0x8CB110` 的 LR ∈ {`0x89C55C`(视频), `0x8B3F80`(stillcap), …}；
> 命中即该帧 Begin 的调用路径（`deep_record_fill §八` 已给 8 个 LR）。E0 只读预检用它，一天内可闭环。

### 2.3 真机记录特征逐条对号（536 §五/§八）

| 真机字段 | 本报告机理 | 等级 |
|---|---|---|
| 记录池 5 成员 = `0x1_17B74398+n*0x22B8` | cmd2 池（§2.1） | ◆ |
| `record+0xC98=0`/`+0xCA4=0` | 构建者读到被清零的 `ctx+0x3C..3F`（§〇-3） | ◆ |
| `record+0xB64..B66 = 01 01 01` | 辅助填充 `0x8CB5A0` 从 `x21/x20` 两对象取 3 个 u8（§〇-5，站点 `0x8CB71C/724/72C`） | ◆（同源）/◇（值=1 与视频对象的对应） |
| `record+0x1C68=0/+0x1C6C=0` | 在 memcpy 0xD20 之外，app 不写；跨组件生产者（§〇-6） | ◆（app 侧无写者） |
| `BI(0x1_0F820000)+0xB64=2/+0xC98=1` | 静态模板 B，由 sdc setter `0x5CC650`/事件链在启动/模式切换时填（`0x5CC67C`、`0x5CC688`） | ◆（历史+本轮复核字面量偏移） |

---

## 三、begin_in / pas 的填充点与缺失点（为什么录制记录没有 pas）

### 3.1 完整填充链（video 路径）

```
0x8402F0(x0=request)                       ; VdOut 提交（0x130 B）
  0x840300 bl 0x89F2A0                     ; 唯一调用者
    0x89F2C0 memset(ctx=sp+0x158, 0, 0x1638)
    0x89F428 w2=[request+0] → 0x89F4B4 strb w2,[ctx+0x30]
    0x89F4B8 bl 0x8A6EF0；若非 0 且 ctx+0x30!=0 → ctx+0x30=0
    0x89F830 cbz ctx+0x30 → 0x89FD00       ; ★ 门
      ├ 站（ctx+0x30!=0）：0x89F84C ldrh eep_fix+0x188D8；0x89F898..0x89F8AC
      │     ctx+0x3C..0x3F = !bit13 = 1（官方 eep 0x0713）
      └ 跳过（ctx+0x30==0）：0x89FD00..0x89FD28 显式清零 ctx+0x37..0x45（含 0x3C..3F）
    0x89FDE0 / 0x8A0298 / 0x8A02E4 bl 0x89C0E0(ctx)   ; capture monitor 3 条入口
0x89C0E0:
  0x89C470 memset(plan=sp+0x930,0,0xD20)
  0x89C4CC bl 0x89BB70 → plan+0x10=1（cmd2）
  0x89C4F0 bl 0x89BD10 → plan+0xB08..+0xB2E
  0x89C524 bl 0x89BE60(ctx, plan+0xBDC)   ; ★ begin_in 构建者：plan+0xC98/CA4/CB0/CBC ← ctx+0x3C..0x3F
  0x89C540 bl 0x8CB5A0                    ; 辅助填充：plan+0xB30..0xBC0、0xCE4..0xD00（含 +0xB64..B66）
  0x89C558 bl 0x8CB110 → Begin 0xD3B080
记录 = memset(0x22B8) + memcpy(plan, 0xD20)  ⇒ record+0xC98.. = plan+0xC98.. = 0
```

### 3.2 是否存在“另一个构建者/另一个 plan 结构”？→ **没有；构建者就是 `0x89BE60`，全镜像仅 2 个调用者**
- 构建者 `0x89BE60` 调用者：`0x89C524`（video，本路径）、`0x8ABFBC`（坐标换算 `0x8ABA90`，其对象交另一 API `0xD52FE0`，不是 Begin）。
  ⇒ 视频记录没有第二套 plan/第二构建者；**缺的不是构建者，是构建者的输入**。
- 唯一填 `plan+0xC98..` 的非零来源 = `ctx+0x3C..3F`（构建者循环）；该源在本路径**被上游分支清零**（§3.1）。
- S9 对照（deep_s9_submit/deep_record_fill ◆）：同构构建者 S9 `0x8C4ED0`，源 `ctx+0x5C..0x5F`；**S9 是否有同款清零分支未复核（○）**——若 S9 派发器没有此门，则这正好能解释“S9 视频有 PAS 请求、S5 没有”，建议列为 S9 对照下一刀。

### 3.3 最小语义补丁点（离线改动单；上机前另行过六道门）

| 方案 | 落点（file / VA / PA） | 原字节 → 新字节 | 语义 | 影响面 |
|---|---|---|---|---|
| **P1（首选，上游因果）** | `0x89F834` / `0x1_1D2D5834` / `0x4_1D2D5834` | `60260034`（`cbz w0,0x89FD00`）→ `1f2003d5`（`nop`） | 让 eep 标志站**总是执行**：`ctx+0x3C..3F=!bit13=1` → 视频 plan pas=1 | 全部视频请求（所有模式/帧率）；其余 ctx 标志改为 eep 值（原本被清零） |
| **P2（备选，更窄）** | `0x89BFF0` / `0x1_1D2D1FF0` / `0x4_1D2D1FF0` | `22144038`（`ldrb w2,[x1],#1`）→ `22008052`（`mov w2,#1`） | 构建者循环每次写 pas 输出=1（4 次 `strb` 不变）；不碰派发器其它标志 | video 与坐标换算两处构建者调用；still/AF 路径不经此构建者 |
| **P3（事件层，条件执行）** | 数据：`A666C=2`（PA `0x4_160B666C`）+ `A6658|=2`（PA `0x4_160B6658`）+ cave `bl 0x1_1D069D40`（状态机） | 数据写 + 少量代码 | 绕过 C2/C3 与“写事件位不触发” | 只应在前两方案证明记录/描述符都正常后使用 |

> 注：`file 0x89F834` 的 `cbz` 是**唯一跳到 `0x89FD00` 的分支**（全函数扫描仅此 1 条；也无分支跳入站 `0x89F838`，是 fallthrough）
> ⇒ `nop` 后清零分支成为死代码，改动恰为“单变量”。
> **`+0x1C68/+0x1C6C` 的来源**：app 内无写者（§〇-6，`movz #0x1C68/#0x1C6C` 全镜像 0 命中），
> 属跨组件（RTOS/ISP/CE）回填；只能等 P1/P2 让 pas=1 后观察它是否被回填，**不能从 app 侧直接补**。

### 3.4 安全性（End/StatPas 侧）

- End 的 pas 检查 `0xD40A1C ldrb w0,[x19]`（record pas++）；非 0 且 `param+0x90==NULL` → `0xD40A28 b 0xD40D8C`：
  0xD40D8C 打一条日志（`0x11CA37134`，msg id `0x21A`）后 `b 0xD40A2C` **继续循环、不失败**（deep_ce_command §〇 同样“只打日志、仍投递”）。
- StatPas 入口 `0xCEEFE4–0xCEF00C`：`x0=[ctx+0x318]`；`+0xC98`、`+0xCA4` 任一 0 即 ret；
  通过后 `x3=[ctx+0x368]` 并立刻 `ldr w22,[x3,#0xC]`（`0xCEF004/0xCEF008`）——**若 `ctx+0x368=NULL`（record+0x1C6C=0）此处会空指针取数**。
  ⇒ P1/P2 若只把记录 pas 开 1、而跨组件不回填 `+0x1C68/+0x1C6C`，存在 **StatPas 空指针异常/重启风险**（§五 风险与判据）。

---

## 四、`A666C` 生产者与 C2/C3 门（◆）

```
A666C = u32@0x1_160B666C（PA 0x4_160B666C）— “PAS 状态/STATUS”
写者 1（setter，fn file 0x6312B0..0x631334）：
   0x6312E8 cmp w0,#2 ; 0x631348 cmp w4,#1 ; 0x631350 mov w0,#4
   0x631304 str w0,[x1]（w0=0..5）; 0x631314 mov w3,#3 / strh [x2]; 0x631330 str w0,[x2]
   —— 唯一调用者：file 0x6814F0（fn 0x681410 内），w0=w20=fn 入参
   fn 0x681410 的 3 个调用点：0x640418(w0=2)、0x6414DC(w0=1)、0x641A9C(w0=5)
   以上三处均在 PAS 事件/完成处理区（约 0x640000–0x641B00），只有 PAS 事件/状态推进时才执行
写者 2（clearer，fn file 0x630D10）：0x630DB4 str wzr → 写 0（PAS 停止/清除）
读者：C2 file 0x630580（A666C!=0 && A6658 bit1）；C3 file 0x630560（A666C!=0）；
      C4 0x6305C0、C5 0x630640、C6 0x631530(u8@A666C)；PAS 状态机 0x633D40 及其快照
```

**为什么 60p 录制期恒 0（当前会话）**：
1. begin_in pas=0 ⇒ StatPas 入口 ret（§〇-3/4）⇒ CE 一个寄存器不碰（deep_ce_command §〇-2）⇒ 无 PAS 输出/事件；
2. 无 PAS 事件 ⇒ fn `0x681410` 不被调用 ⇒ setter 从不写 A666C；冷启动 BSS=0；
3. 即便外部把 `A6658 bit1` 合成 1，C2/C3 仍因 `A666C=0` 为假（536 §四 实测吻合），状态机 0x633D40 也不跑；
   ⇒ **A666C=0 是“PAS 链一次没跑”的指示器，不是可单独打开的开关**。它是同一因果链的**下游**，与“先有鸡后有蛋”：
   pas=0 → 无 CE → 无事件 → A666C=0 → 事件层门不过。
4. 会话相关性：529 §38 旧采样 `A666C=0x10100`（低字节 u8 状态亦 0，差异在 +1/+2 字节）说明该字的高字节另有写者（○ 未定位）；
   判读必须“同 boot + 录制中 + 记录指针对齐”，否则历史值不可比。

---

## 五、最小可上机实验设计（EL3 写桩 + dc civac；单变量；≤3 候选）

> 约束：本机 loader1=s3、无软件救援 ⇒ 只做 DRAM 运行期补丁（掉电即回原厂），不写 NAND/启动区；
> 代码补丁必须 `MB_FLAGS=1`（`ic ialluis` 广播）；数据补丁至少 `dc civac`（536 §六 已证 devmem3 无 cache 维护会假阴性）。
> 每次只改一个变量；先 E0 只读预检，再 E1 / E2 二选一；P3 只在判据满足时执行。

### E0（先做，只读，判“来源路径” + 基线）
- 采样：Begin thunk `0x8CB110` 的 LR（∈ {`0x89C55C` 视频, `0x8B3F80` stillcap, …}），命中计数；
  `[ctx+0x318]`（`PA 0x4_17CDA6F8 + ch*0xA18 + 0x318`）+ 其 `+0xC98/CA4/CB0/CBC/+B64/+1C68/+1C6C`；
  `ctx+8`；`BI 0x4_0F820000 +0xB64/+0xC98`；事件 `0x4_160B6654/58/6C`；`pdobj 0x4_15C893D8 +0x98/+0xC0`；环 `0x4_0FD61E18`（stride 0x96B8）。
- 判据：LR=0x89C55C 占多数 ⇒ 视频路径来源成立（若=0x8B3F80 ⇒ 走 stillcap 分支，本报告 §2.2 备选）；基线记录 `+C98=0` 应复现。
- 仅读、无补丁；不满足六道门也不需要新桩（复用既有 v3.30 观测 cave 或 536 的 devmem3 采样）。

### E1（首选；上游因果，P1）
| 项 | 内容 |
|---|---|
| 改动 | `file 0x89F834`（VA `0x1_1D2D5834`，PA `0x4_1D2D5834`）：`60260034` → `1f2003d5`（`nop`），1 条 4 B |
| 单变量 | 只改派发器的 `ctx+0x30` 门，使 eep 标志站对视频请求恒执行 |
| 预期 | 2 帧内：`record+0xC98=1`、`+0xCA4=1`（`[ctx+0x318]` 记录）；随后观察 `record+0x1C6C` 是否由跨组件回填非 0 |
| 判据链 | ①`record+C98/CA4=1` ⇒ 记录层修复生效；②`record+1C6C≠0` ⇒ 描述符回填 → ③`A6654/A6658 bit1` 出现、`A666C≠0` → ④`pdobj+0x98`→6、`pdobj+0xC0≠0` → ⑤环 slot `[+0]==1,[+4]==ctx+0x6C` → ⑥`ctx+8` 增长 |
| 提前止损 | 若 ①=1 但 ②=0 且出现 app 重启/录制中断 ⇒ 立即回滚（StatPas 空指针风险，§3.4）；②=0 而无异常 ⇒ 结论“跨组件描述符是下一道门”，停止事件层盲试 |
| 回滚 | 写回 `60260034`；电源周期清除全部 DRAM 补丁 |
| 风险 | 派发器其它 ctx 标志（+0x37..+0x45）由“清零”改为 eep 值，可能改变请求行为；影响全部视频模式（先求因果，后加模式门控） |

### E2（备选；更窄，P2；若 E1 被证明副作用过大）
| 项 | 内容 |
|---|---|
| 改动 | `file 0x89BFF0`（VA `0x1_1D2D1FF0`，PA `0x4_1D2D1FF0`）：`22144038` → `22008052`（`mov w2,#1`），1 条 4 B |
| 单变量 | 只改 begin_in 构建者的 pas 源循环，使 4 路 pas 输出恒 1 |
| 预期/判据/回滚 | 同 E1 ①–⑥；不影响派发器其它标志（更窄），但同样不填 `+0x1C68` |
| 风险 | 同时作用于坐标换算构建者 `0x8ABA90`（对象去 `0xD52FE0`），可能改变该 API 行为；同样有 StatPas 空指针风险 |

### E3（仅当 E1/E2 达成 ①② 而 ③ 仍不出现；事件层合成，P3）
- 数据（EL3 桩 + dc civac）：`A666C(PA 0x4_160B666C)=2`；`A6658(PA 0x4_160B6658) |= 2`；
  代码：在已执行热行（如 hook 现有 v3.24 站点）`bl 0x1_1D069D40`（状态机）；**不要**只写事件位（536 §四 已证无效）。
- 判据：`BI+0xE2C`（PAS 主使能镜像）=1、`BI+0xF5F` bit1=1、`BI+0xEBC=1`、快照 `0x1_15D77C40+0x640/641/642` 更新；
  随后 `pdobj+0x98/0xC0`、环 slot；反向判据：状态机没跑则 `+0xE2C` 仍 0。
- 风险：cave 需现有 infra（v3.24 设计、TASK-PREFLIGHT 规则）；仍是“事件层”，不能替代 CE 配置。

### 不做的实验（negative list）
- 运行期 devmem3 直接写 `record+0xC98=1`：记录每帧 `memset+memcpy` 重建 ⇒ 必被下一帧覆盖；且无 cache 维护（536 §六 已验证无效）。
- 写固定模板 `BI 0x1_0F820000+0xC98`：消费者读 `[ctx+0x318]` 动态记录，不是模板（529 §41.2/§43.1）。模板本身已是 1，无鉴别力。
- 在记录层无条件改 5 个池成员：池内容每帧重建，且影响所有请求类型，无法单变量。

---

## 六、未闭环（○）

1. **视频 vs stillcap 的活跃归属**：两者都写 `plan+0x10=1`（同 cmd2 池）。静态首选视频（PER-FRAME、上游 VdOut 链、5 槽轮换），但**未用运行期 LR 闭环**（E0）。
2. **`A666C` 高字节（+0x666D/6E）写者**：529 旧采样 `0x10100` 与 536 `0` 冲突；只知 u8 状态 setter/clearer（0x6312B0/0x630DB4），高字节来源未定位。
3. **`record+0x1C68/+0x1C6C` 的跨组件回填条件**：app 内无写者；P1/P2 后能否被回填 = 唯一可判据（E1 ②）。
4. **S9 派发器是否有同款 `ctx+0x30` 清零门未复核**：若 S9 无此门，则“S9 视频请求 pas=1、S5=0”获得直接解释；这是 S9 对照的下一刀（`0x8C85C0` 帧 0x17B0 内找 `ctx+0x30` / eep 站前后分支）。
5. **30p 的 PD 数据来源被本结论牵连**：若视频路径 pas 对所有模式恒 0，则“30p PD 来自 begin_in pas=1”的旧假设需重锚（可能来自坐标换算 `0x8ABA90`→`0xD52FE0` 链或 simulator 的 stillcap 路径）。本报告只指出矛盾，不给出 30p 结论。
6. `plan+0xB64=1,1,1` 与视频/备选路径的**值级对应**（x21+0xC5 / x20+0xA / x20+0xB 的具体对象语义）未闭环（同源已证，路径判别要 LR）。

---

## 七、可复跑（纯离线）

```bash
source work/mac/env.sh; cd "$LUMIX_ROOT"
# 关键事实一键复核（本报告所有 file/bytes/字面量/调用者）
.venv-mac/bin/python - <<'PY'
import struct
from capstone import *
d=open('work/compress_pr_app.bin','rb').read(); b=0x11CA36000
md=Cs(CS_ARCH_ARM64,CS_MODE_ARM); md.detail=True
# 1) 池字面量 0xD3F860..880 / End 槽 0xA68
for o in range(0xD3F860,0xD3F888,8): print(hex(o),hex(struct.unpack_from('<Q',d,o)[0]))
f=0x11D778000-b
for off in (0xA38,0xA40,0xA48,0xA50,0xA68): print(hex(off),hex(struct.unpack_from('<Q',d,f+off)[0]))
# 2) 关键站点
for o in (0x89F834,0x89BFF0,0x89F4B4,0x89F8A0,0x89FD0C,0x89FD28,0xDF4A64,0xD3B31C,0xD3C408,
          0x4EBE88,0x4EC1EC,0x84C4F8,0x84E2F4,0x8CB71C,0x8CB724,0x8CB72C,0xD40A1C,0xCEF004,
          0x631304,0x631330,0x630DB4,0x6814F0,0x677F94):
    print(hex(o), d[o:o+4].hex())
# 3) 字面量 {plan+0x10}
for o in (0x89BD00,0x8B4B10,0x8B6A80): print(hex(o),d[o:o+8].hex())
PY
# 8 提交点/构建者/辅助填充调用者全镜像扫描：见本报告 §2；用 capstone skipdata=True 全镜像 BL 目标匹配
```

**边界声明**：纯离线静态分析；未连相机/USB、未跑模拟器、未写任何字节、未调用 `lumix_test_gate`。
§五全部补丁/数据写均属离线改动单，上机前必须重新过六道门（`HANDOVER/TASK-PREFLIGHT.md`、`lumix_test_gate`、denylist）并准备回滚。
