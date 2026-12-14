# v6.1 · 6 站点组合探针（StatPas/CE + 事件链 + 发布链 + End 描述符）

> 子代理 `build-v61-eventpublish`，2026-12-10（**纯离线**：只读 `work/compress_pr_app.bin`
> （S5M2X V2.7 / MC8223X，36,160,000 B，sha256 `75a4946f…`）；未连相机、未碰 USB、未写任何固件字节）。
> 换算：**file = VA − `0x1_1CA36000`；PA = VA + `0x3_00000000`**。
> 等级：**◆ 指令/字节直读可复核｜◇ 强推断｜○ 未闭环**。

---

## 〇、本包回答什么

**E2 让 `Isp_common_StatPas` 走到 CE 配置点（executed 456 次）后，为什么 PAS 事件 / PD 环仍无数据？**

做法：**复用 v6.0 两个计数（H1/H2，cave 区 file 0x2600 逐字节原样）** + **新增 4 个只读采样点**
（H3 事件 setter / H5 PD 环 valid 置位者 / H6 End 描述符打包现场 / H7 CE_STAT_PAS_TOP_Ctrl 下装）。
共 **6 hook + 2 cave desc = 8 desc**，NEW=**852 B ≤ 0x400**，`MB_FLAGS=1`，窗1 洞
`0x4_1A000000..0x4_1A002000`；掉电即失效。

> 站点调整（相对最初规格）：**删除 H4 事件 setter 调用者 `0x6814F0`**，改为
> **H7 `0xCF0570`（`CE_STAT_PAS_TOP_Ctrl` 下装唯一调用点）**——它比 0xCF0380 更贴近
> "PAS 真正使能"（pd_pixel/mode/pgain_mode/int_mode 在这里下装，`deep_ce_isp` ◆）。
> 依据：`work/s9port/open/deep_ce_isp.md` §2.4/§3（`BL 0xAD0D30` 唯一调用点 = file 0xCF0570）。

---

## 一、6 个站点（原字节全部从镜像断言）

| # | 站点（file / VA / PA） | 原指令（镜像原字 LE） | 语义 / 依据 | 本包新字 → cave |
|---|---|---|---|---|
| H1 | `0xCEEE80` / `0x1_1D724E80` / `0x4_1D724E80` | `ff0318d1`（`0xD11803FF`） | `sub sp,sp,#0x600`，`Isp_common_StatPas` 函数入口第一条（v6.0 原样） | `e04dcc17` → cave1 `0x1_1CA38600` |
| H2 | `0xCF0380` / `0x1_1D726380` / `0x4_1D726380` | `e003192a`（`0x2A1903E0`） | `mov w0,w25`，per-strip 两分支汇合后、`BL AD2660`（CE 配置写）前一条（v6.0 原样） | `c448cc17` → cave2 `0x1_1CA38690` |
| H3 | `0x6312B0` / `0x1_1D0672B0` / `0x4_1D0672B0` | `01000090`（`0x90000001`） | `adrp x1, #0x1_1D067000`：PAS **事件状态 setter** 入口（`deep_video_record_source` §4：函数 `0x6312B0..0x631334`，`str w0,[x1]`/`str w0,[x2]`，唯一调用者 0x6814F0） | `5445e717` → `0x1_1CA38800` |
| H5 | `0x37DCD0` / `0x1_1CDB3CD0` / `0x4_1CDB3CD0` | `200a00b4`（`0xB4000A20`） | `cbz x0, 0x1_1CDB3E14`：**PD 16 槽环唯一写 valid=1 的 fill/校验者入口**（`deep_ring_format` §4.2，`0x37DDF4 mov w0,#1; 0x37DDF8 strb w0,[x20]`） | `ea12f217` → `0x1_1CA38878` |
| H6 | `0xD40758` / `0x1_1D776758` / `0x4_1D776758` | `098d83d2`（`0xD2838D09`） | `mov x9,#0x1c68`：**End（`0xD3F920`）打包 `param+0x90 ← record+0x1C68` 前一条**；`x24 = record`（`deep_desc_format` §一：`0xD40758–0xD4076C`，门 = `u32[record+0x1C6C]`） | `5e08cb17` → `0x1_1CA388D0` |
| H7 | `0xCF0570` / `0x1_1D726570` / `0x4_1D726570` | `f081f797`（`0x97F781F0`） | `bl 0x1_1D506D30`（= file `0xAD0D30` `CE_STAT_PAS_TOP_Ctrl` 下装器）：**全镜像唯一调用点**；`x1 = sp+0x20C = &pastop_ctrl`（`0xCF051C add x1,sp,#0x20c`），下装前现场 | `0449cc17` → `0x1_1CA38980` |

### ★ PC 相对类原指令的语义重编码（◆ 依据；json `pcrel_basis` 有记录）

站点首指令若在 cave 内按原字重放，PC 变了语义就错，故按语义重编码：

| 站点 | 原指令类型 | 处理 | 依据 |
|---|---|---|---|
| H3 | `adrp x1,#page(0x1_1D067000)` | 在 cave 内**重编码同 target page 的 adrp**（cave PC 不同 ⇒ 字面必然不同；`enc_adrp(cave_pc, 0x1_1D067000, 1)`） | adrp 的页 = 站点 PC 页；重放后 x1 必须 = `0x1_1D067000`（Unicorn D2 断言） |
| H5 | `cbz x0, 0x1_1CDB3E14` | 目标距 cave **3.6 MB > ±1 MB**（cbz imm19<<2）⇒ 不可直接重编码；改为等价 **`cbnz x0, 本地next` + `b target` + 本地 `b next`** | 3 指令语义等价：x0==0 → 跳 target（stock 早退）；x0≠0 → 原 next（Unicorn E1/E5 断言） |
| H7 | `bl 0x1_1D506D30` | 目标距 cave **11.3 MB < ±128 MB** ⇒ 按 cave PC **重编码 bl**；bl 返回后 **`x30` 恢复为站点原 next VA**（`movz/movk`×3，值 = `0x1_1D726574`，stock 语义：bl 后 x30 = site+4），再 `b next` | Unicorn G1/G2 断言（PC=next、x30=next） |

其余 3 站点（H1/H2/H6）首指令非 PC 相对 ⇒ 末尾**逐字重放原指令**后 `b` 原 next。

### 站点上下文（构建期镜像断言，json `hooks.*.context`）

- H3：`0x6312B4 ldr x2,[x1,#0x370]` / `0x6312B8 ldrh w1,[x2]` / `0x6312BC cmp w1,#1` / `0x6312C0 b.eq`；
  setter 写点 `0x631304 str w0,[x1]`、`0x631330 str w0,[x2]`（w0=0..5）。
- H5：`0x37DCD4 adrp x7` / `0x37DCDC ldr w6,[x0,#0xac]` / 16 槽不匹配 ret 路径 `0x37DD24`；
  valid=1 `0x37DDF4/0x37DDF8`。
- H6：`0xD40740–0xD40754` 同型上游块（`+0x1388/+0x13C4`）、`0xD4075C add x0,x24,x9`、
  `0xD40760 ldr w2,[x24,#0x1c6c]`（NULL 门）、`0xD4076C str x0,[x1,#0x90]`。
- H7：`0xCF0504 str w0,[sp,#0x20c] pd_pixel=1`、`0xCF051C add x1,sp,#0x20c`、
  `0xCF0528 mode=1 @+4`、`0xCF052C pgain_mode @+8`、`0xCF0560 strb @+0xC`、
  `0xCF0568 int_mode=2 @+0x10`、`0xCF0570 bl AD0D30`、`0xCF0574 mov w1,w26`（原 next）。

---

## 二、包结构（8 desc / NEW=852B ≤ 0x400 / MB_FLAGS=1 / 2 个 cave desc）

| # | desc | dst PA | len | src_off | 说明 |
|---|---|---|---|---|---|
| 0 | `cave_v60` | `0x4_1CA38600` | 288 | 0 | **v6.0 `cave_merged.bin` 逐字节原样**（H1 cave1 @0 / H2 cave2 @0x90）；镜像 0x2600..0x2800 全零断言 |
| 1 | `cave_new` | `0x4_1CA38800` | 540 | 288 | 新区 file 0x2800..（**stock 全零** 0x2800..0x2E00 断言）；H3@0 / H5@120 / H6@208 / H7@384 |
| 2 | `hook_h1` | `0x4_1D724E80` | 4 | 828 | `0xCEEE80` → `b 0x1_1CA38600` |
| 3 | `hook_h2` | `0x4_1D726380` | 4 | 832 | `0xCF0380` → `b 0x1_1CA38690` |
| 4 | `hook_h3` | `0x4_1D0672B0` | 4 | 836 | `0x6312B0` → `b 0x1_1CA38800` |
| 5 | `hook_h5` | `0x4_1CDB3CD0` | 4 | 840 | `0x37DCD0` → `b 0x1_1CA38878` |
| 6 | `hook_h6` | `0x4_1D776758` | 4 | 844 | `0xD40758` → `b 0x1_1CA388D0` |
| 7 | `hook_h7` | `0x4_1D726570` | 4 | 848 | `0xCF0570` → `b 0x1_1CA38980` |

- 窗0 `0x4_10000000..0x4_30000000`；窗1（洞）`0x4_1A000000..0x4_1A002000`；`MB_FLAGS=1`（代码补丁 → IC IALLUIS）。
- DESC（16B×8，`<QII`）见 `build_v61.json` → `stage.desc_hex`。
- `cave_v60.bin` sha256 = `68de7f9ae94fea5a…`（== v6.0 `cave_merged.bin`，构建期逐字节比对）；
  `cave_new.bin` sha256 见 json；`payload_new.bin` = cave_v60 + cave_new + 6×hook。

### 新 cave 4 段（540B，H3/H5/H6/H7）

```
H3 @0x1CA38800（120B）— 事件状态 setter 入口
  adrp x16,洞页 / magic 0xD3D3(0x1200) / count(0x1204)++ / idx=count&7(0x1208)
  0x1240+idx*8=x0 / 0x1280=x1 / 0x12C0=x2 / 0x1300=x3 / 0x1340=x30
  dc civac ×6（0x1200..0x1380）+ dsb ish
  重放 adrp x1,#0x1_1D067000（**按 cave PC 重编码**）→ b 原 next
H5 @0x1CA38878（88B）— PD 环 valid 置 1 者入口
  adrp x16,洞页 / magic 0xD5D5(0x1400) / count(0x1404)++ / idx(0x1408)
  0x1440+idx*8=x30 / 0x1480+idx*8=x0
  dc civac ×3（0x1400..0x14C0）+ dsb ish
  cbnz x0,本地 → b 0x1_1CDB3E14（**cbz 语义重放**）；本地: b 原 next
H6 @0x1CA388D0（176B）— End 描述符采样（x24=record）
  **唯一带栈帧的 cave**：stp x10,x11,[sp,#-0x40]! 保存 x10-x17（全部被破坏寄存器）
  magic 0xD6D6(0x1500) / count(0x1504)++ / idx(0x1508) / 0x1510+idx*8=x24
  范围检查 (x24>>32)==1 → 0x1550+idx*4=u32[+0x1C68] / 0x1570=+0x1C6C /
  0x1590=+0xC98 / 0x15B0=+0xCA4（**deref 前范围检查**）
  dc civac ×4（0x1500..0x1600）+ dsb / 恢复 x10-x17 + SP
  重放 `mov x9,#0x1c68` → b 原 next
H7 @0x1CA38980（156B）— CE_STAT_PAS_TOP_Ctrl 下装点
  magic 0xD7D7(0x1600) / count(0x1604)++ / idx(0x1608) / 0x1640+idx*8=x30 / 0x1680=x1
  范围检查 (x1>>32)==1 → 0x16C0=u32[x1+0]（pd_pixel）/0x16C4=+4（mode）/
  0x16C8=+8（pgain_mode）/0x16CC=+0xC（任务给的 int_mode 候选）/0x16D0=+0x10
  dc civac ×4（0x1600..0x1700）+ dsb
  重放 bl 0x1_1D506D30（**按 cave PC 重编码**）→ 恢复 x30=0x1_1D726574 → b 原 next
```

约束落实（构建期 capstone 静态审计 + Unicorn 行为验收）：
- **scratch 仅 x10-x17**；H6 是唯一用栈的 cave（64B 帧、8 个寄存器全部 stp/ldp 平衡恢复，
  Unicorn F5 断言 SP 复原 + x10-x17 复原）；其余 cave 无 `[sp]` 访问（审计断言）。
- **magic/count 先落盘**，随后 `dc civac` + `dsb ish`（审计断言顺序 + 计数在首个采样之前）。
- **deref 前范围检查**：H6 检查 x24、H7 检查 x1（`VA>>32==1` ⇒ 落在 app VA 段）；坏指针不 deref、
  不 fault（Unicorn F11/G9 断言）。
- **H6 的 x24 指针本身在范围检查前先落盘**（非 deref），坏指针也能被读到。
- 洞写面：每站点只写自己的 0x100 区（H6 0x1500..0x1600、H7 0x1600..0x1700；
  Unicorn 逐字节断言"其余洞区全零"）。

---

## 三、洞布局（PA `0x4_1A000000`，读窗 `0x1000..0x1700`）

| 区 | 字段 | 宽度 | 写入者 | 含义 |
|---|---|---|---|---|
| `0x1000` | magic=`0xD1D1` / count / idx | u32×3 | H1 | StatPas 调用次数；`0x1040/0x1080/0x10C0` = x0(ctx)/x1/x30(LR) 8 深 |
| `0x1100` | magic=`0xD2D2` / count / idx | u32×3 | H2 | per-strip CE 配置块执行次数（逐 strip）；`0x1140/0x1180/0x11C0` = x30/x8/x20 8 深 |
| `0x1200` | magic=`0xD3D3` / count / idx | u32×3 | H3 | 事件 setter 调用次数；`0x1240..0x1340` = x0/x1/x2/x3/x30 8 深 |
| `0x1400` | magic=`0xD5D5` / count / idx | u32×3 | H5 | PD 环 valid 置位者调用次数；`0x1440/0x1480` = x30/x0(frame) 8 深 |
| `0x1500` | magic=`0xD6D6` / count / idx | u32×3 | H6 | End 描述符采样次数；`0x1510` x24(record) 8×u64；`0x1550/0x1570/0x1590/0x15B0` = u32[+1C68]/[+1C6C]/[+C98]/[+CA4] 各 8 组 |
| `0x1600` | magic=`0xD7D7` / count / idx | u32×3 | H7 | TOP_Ctrl 下装次数；`0x1640/0x1680` = x30/x1(&pastop) 8 深；`0x16C0..0x16D0` = pastop u32×5（最新值） |

计数语义：第 k 次执行写槽 `k&7`（**先 ++ 再取 idx**，首次写槽 1；9 次覆盖 8 槽）。

---

## 四、判读（read_v61.py）

| flag | 条件 | 含义 |
|---|---|---|
| **STATPAS_CALLED** | H1 magic/count OK 且 count>0 | `Isp_common_StatPas` 被调用 |
| **CE_RAN** | H2 magic/count OK 且 count>0 | per-strip CE 配置写块执行（AD1ED0/AD2660 已调） |
| **EVENT_SETTER_CALLED** | H3 count>0 | PAS 事件状态 setter 被调用（事件链推进过） |
| **PUBLISH_RAN** | H5 count>0 | PD 环 valid 唯一置 1 者被调用（发布→入环链跑过） |
| **PASTOP_DOWNLOAD_RAN** | H7 count>0 | `CE_STAT_PAS_TOP_Ctrl` 下装执行（pd_pixel=1 等真实下装） |
| **END_GATE** | H6 count>0 | End 采样到 record；输出 8 组 `1C68/1C6C/C98/CA4` 原始 dump |

主判读 `verdict ∈ {STATPAS_NOT_CALLED, CE_NOT_RUN, CE_RAN}` + 组合解释句（读脚本自动打印）：
- `CE_RAN` 且 `PUBLISH_RAN=0` 且 `EVENT_SETTER_CALLED=0` ⇒ **CE 配置已执行但没变成 PAS 事件/PD 环数据**；
  断点在 CE 实际产出/事件投递层，不是"StatPas 没跑"。
- `PASTOP_DOWNLOAD_RAN=1` 且 `PUBLISH_RAN=0` ⇒ **TOP_Ctrl 已下装（pd_pixel 等参数打印）但环仍未被置 1**
  ⇒ 断在 CE/PAS DMA 产出 → 发布链。
- End 8 组全部 `1C6C==0` ⇒ `param+0x90=NULL`，StatPas 拿不到 PAS 描述符（跨组件未回填
  `+0x1C68/+0x1C6C`）——"CE 执行但无 PD 数据"的确定解释之一。
- `1C6C≠0` 但 `1C68==0` ⇒ 描述符未回填（param+0x90 指向全零）。
- H1 `x30` 期望全 = `0x1_1DD0110`（`0xDD010C bl StatPas` 返回地址）；H7 `x1` = `sp+0x20C` pastop 指针。

---

## 五、上机顺序（必须按此顺序）

```
1) 装桩 PASS：服务模式 04DA:2370，EL3 写桩 PASS（先跑 harness/自检，见 SOP）
2) stage + ARM：
     .venv-mac/bin/python work/s9port/probe/v61/stage_v61.py
   门禁：cave_v60 ∈ {stock 全零, v6.0 旧 cave, 本包}；cave_new ∈ {stock 全零, 本包}；
         6 hook ∈ {stock, 本包 b}（H1/H2 的 v6.0 旧 b 与本包相同）；洞预检干净；
         EXP=live；回读 NEW/EXP/DESC 全 OK → MB_REQ=0xA5A55A5A（ARMED）
3) 同一 boot 内触发一次：按一次快门 / 录 10s 落卡（SMC → 写桩执行补丁）
4) 读 DONE：DONE=0x5A5AA5A5 且 STATUS=0、APPLIED=8、SKIPPED=0
5) 电源周期（正常关机→开）→ 正常模式录 60p 30s（本包只读采样，不影响录制）
6) 电源周期 → 服务模式 → 读洞：
     .venv-mac/bin/python work/s9port/probe/v61/read_v61.py
     （可选 --raw --label 60pE2；结果落 read_v61_60pE2.json）
```

⚠ 本包计数是 **DRAM 洞**：与 v5.4–v5.9 同一惯例，**电源周期（不拔电池）后仍可读**；拔电池会清 DRAM。
⚠ 洞已有本包 magic（同一 boot 二次 stage）⇒ stage 默认 abort，请先电源周期。
⚠ 回滚：全部是易失 DRAM 补丁，**电源周期即回滚**；不改 UPD/NAND/EEPROM。

---

## 六、构建 / 离线验证

```bash
.venv-mac/bin/python work/s9port/probe/v61/build_v61.py        # 重建 cave/desc/json（断言镜像原字）
.venv-mac/bin/python work/s9port/probe/v61/unicorn_test.py     # 离线行为验收（PASS 94 / FAIL 0）
.venv-mac/bin/python work/s9port/probe/v61/stage_v61.py --plan-only   # staging 计划（零写入）
.venv-mac/bin/python work/s9port/probe/v61/read_v61.py --self-test    # 判读器自测（PASS 16 / FAIL 0）
```

本次离线验收结果（`SELFTEST.log` 有原始输出）：
- `build_v61.py`：PASS（**6 站点原字 + 36 条站点上下文镜像断言** + v6.0 cave 逐字节复用断言 +
  两段 stock 零区断言 + 4 个新 cave 的 capstone 静态审计 + PC 相对原指令语义复核）。
- `unicorn_test.py`：**PASS 94 / FAIL 0**（包级 32 + H1 9 + H2 8 + H3 9 + H5 9 + H6 12 + H7 10 + 集成 5；
  含 6 cave 寄存器保持/重放/隔离、9 次轮转、坏指针不 fault、H5 两条分支路径、H7 bl 返回 + x30 恢复）。
- `stage_v61.py --plan-only`：PASS（8 desc / NEW=852B / DESC 回读 hex / 两窗 / FLAGS=1）。
- `read_v61.py --self-test`：**PASS 16 / FAIL 0**（6 标签 + End 门两种异常 + pastop + 门禁 + 布局）。

文件 sha256（本轮离线构建产物；原始输出见 `SELFTEST.log`）：

| 文件 | sha256 |
|---|---|
| `build_v61.py` | `387ccfbd3fcb3ed6…` |
| `build_v61.json` | `23c7b875d1381eb0…` |
| `cave_v60.bin` | `68de7f9ae94fea5a…`（== v6.0 `cave_merged.bin`） |
| `cave_new.bin` | `0e9e9bf76698ac31…` |
| `payload_new.bin` | `d90886566bf31f54…`（852B） |
| `payload_desc.bin` | `3d1171f32bf335b3…` |
| `unicorn_test.py` | `f65c804559f788cb…` |
| `stage_v61.py` | `69f1fdf24bef29bd…` |
| `read_v61.py` | `da6fc752b867ca0f…` |

---

## 七、边界与下一步

- **本包只采样，不带任何写数据/配置动作**；6 hook + 2 cave desc，NEW=852B，远低于引擎上限。
- **H2 已确认 456 次（E2 现场）** ⇒ v6.1 的核心问题是"CE 之后哪一段断了"：
  H7（TOP_Ctrl 是否真下装）→ H6（End 门 1C6C/1C68 是否为 0）→ H3/H5（事件/发布链是否跑）。
- 若 `PASTOP_DOWNLOAD_RAN=1` 且 `PUBLISH_RAN=0`：下一包应采样 CE 寄存器回读
  （`PASTOP_TOP_Ctrl` 后 CE 窗口 `PA +0x0D1520B4` 等）与 PD 帧号（`ctx+8`/`ctx+0xAEAC` 快照），
  判断"下装是否生效/CE 是否真产数"。
- 若 End 8 组 `1C6C` 全 0：直接证明描述符门未开，无需再往 CE 硬件找；下一步是跨组件回填者定位。
- 时间盒内未做：真机（禁）、模拟器（本任务纯离线）、S9 对照（同构已在 `deep_s9_descriptor` ◆）。
