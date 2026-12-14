# v7.1 修正版只读探针（60p PDAF 独立审计 §4 收束用）

> 日期：2026-12-10｜纯离线构建/自测（只读 `work/compress_pr_app.bin`；未连相机、未碰 USB、未跑 gate）
> 版本关系：**v7.0 冻结，不复用其语义**；v7.1 = 按 `60pPDAF-独立审计与收束方案-20261210.md`
> §3 修正 + §4.2C 硬断言 + §4.3 站点 + §4.4 判读矩阵 + §5 硬门禁重写。
> 对象命名强制走 `60pPDAF-交接-20261210/CANONICAL-OBJECTS.md`。

## 0. 一句话

**只读、零语义写入**：7 个 hook `b →` 同一合并 cave（app 镜像 stock 零区 file `0x2000`），
cave 只写 DRAM 洞 `VA 0x1_1A000000 + 0x2000..0x2C3F`。修正 v7.0 的 **PD 对象混淆**
（STATS_CTX+8/+0xAEAC → **PD_CTX 绝对地址**）、**入口计数冒充 CE 已配置**（新增门后
`0xCEF004` + CE 写点 `0xCF0570`）、**LR 不参与判读**（新增视频 LR 卫星）、
**无 raw/boot nonce/模式元数据**（JSON 全量落盘）、`read_v70.py --out` 缺失（已实现）。

## 1. 探针站点（原字节全部从 `work/compress_pr_app.bin` 构建期断言；file = VA − `0x1_1CA36000`）

| # | 站点 file | 原字节（LE） | 原指令 | cave 段 | 采样内容 |
|---|---|---|---|---|---|
| H1 | `0xCEEE80` | `ff0318d1` | `sub sp,sp,#0x600`（`Isp_common_StatPas` 入口；x0=STATS_CTX、x30=调用者 LR） | `+0x000` 256B | LR、x0、`[x0+0x318]`=RECORD、record `+0xC98/CA4/CB0/CBC/+B64`、**PD_CTX 绝对**帧号/key/主数据、事件 A6658、`pdobj+0x98/0xC0/0x9C` |
| H2 | `0xCEF004` | `23b741f9` | `ldr x3,[x25,#0x368]`（已越过 record `+0xC98/+0xCA4` 两门的**门后**；x25=STATS_CTX） | `+0x100` 120B | 到达计数、`[x25+0x368]`=PAS_DESC、`desc+0xC`(strip)、`desc+0x114`(busy) |
| H3 | `0xCF0570` | `f081f797` | `bl #0x1_1D506D30`（AD0D30 = `CE_STAT_PAS_TOP_Ctrl` 下装器：pd_pixel/mode/pgain_mode；**全镜像唯一调用点**） | `+0x178` 108B | 到达计数、LR(现场 x30)、`x1=&pastop_ctrl`、`pd_pixel`、strip idx；cave 内**重放 bl** |
| H4 | `0x389ACC` | `f4ecff34` | `cbz w20,#0x389868`（视频期已验证 AF/PD 活跃站点） | `+0x1E4` 200B | w20(PD 门)、**PD_CTX 绝对**帧号/key/主数据、`pdobj+0x98/0xC0/0x9C`；cave 重放 cbz 语义 |
| H5 | `0x8AE478` | `814a4079` | `ldrh w1,[x20,#0x24]`（模式身份：x20=SDM 结构） | `+0x2AC` 180B | SDM 结构指针（离线指针表→SDM id）、h、v、`[x22+4]`、**eSM Request**（PA `0x4_16E602C0`） |
| H6 | `0x8CB1B0` | `78021214` | `b #0xD4BB90`（fill thunk） | `+0x360` 56B | **视频 LR 卫星**：LR=0x89E930 视频 / 0x8B4984 静照 |
| H7 | `0x89B050` | `020080d2` | `mov x2,#0`（G2 入口） | `+0x398` 60B | **视频 LR 卫星**：LR=0x89C43C 视频 / 0x8ABECC 其它 |

- **CE 写点依据**：选 `0xCF0570`（`AD0D30` 的唯一调用点，◆ 静态字面量）而非 `0xCF0380`：
  `0xCF0380` 是 per-strip `mov w0,w25`（供 `AD2660`），`0xCF0570` 才是 TOP ctrl
  `pd_pixel/mode/pgain_mode` 的真实下装（`deep_ce_isp.md` §3.3）。二者都属 CE 写点，
  本包取语义最硬的 TOP ctrl。
- **H6/H7 是 LR 身份卫星**（审计 §3.3 要求视频 LR 参与判读）：只提供视频/静照 LR 计数，
  **不驱动** H1–H5 的结论；fill 命中不是正对照存活条件（审计 §3.7）。

## 2. 关键地址（强制，CANONICAL-OBJECTS）

```text
PD_CTX            VA 0x1_15C0C1E0 / PA 0x4_15C0C1E0
PD 帧序号          PA 0x4_15C0C1E8   (= PD_CTX+0x08)   ★ 禁止 STATS_CTX+8 = 0x4_17CDA700
PD 环 key          PA 0x4_15C0C24C   (= PD_CTX+0x6C)
PD 主数据          PA 0x4_15C1708C   (= PD_CTX+0xAEAC) ★ 禁止 STATS_CTX+0xAEAC
STATS_CTX[ch]     VA 0x1_17CDA6F8 + ch*0xA18（只用于 x0/[+0x318]/[+0x368]，不用于 PD 数据）
PD 环 base        PA 0x4_0FD61E18，stride 0x96B8，16 槽；valid=u8[slot+0]==1 且 u32[slot+4]==u32[PD_CTX+0x6C]
pdobj             PA 0x4_15C893D8（+0x98 状态 / +0xC0 PD 记录指针 / +0x9C）
事件 A6658        VA 0x1_160B6658
eSM Request       PA 0x4_16E602C0（辅助模式身份；stock/h1v3 均 46，仅记录不下判）
lastSDM           PA 0x4_0FA66970（read 直读，辅助）
几何发布块        PA 0x4_17053F00（+0x18 Hact*h / +0x1C Vact*v，辅助）
```

AEAC 必须与**明确哨兵**比较：`0x00000000/0xFFFFFFFF/0xFFFF0000/0x0000FFFF/0xDEADBEEF`；
只判 `!=0` 一律无效（审计 §3.8）。

## 3. 洞布局（`VA 0x1_1A000000` / `PA 0x4_1A000000`；每站点区独立 64B cache line，互不共享）

| 区间 | 站点 | 内容 |
|---|---|---|
| `0x2000..0x2180` | H1 | 单字头 `magic<<16|count`（`0x1001`）+ 4 槽×`0x50` |
| `0x2200..0x2280` | H2 | `0x1002` + 4 槽×`0x10`（desc/strip/busy） |
| `0x2400..0x2480` | H3 | `0x1003` + 4 槽×`0x18`（LR/&params/pd_pixel/idx） |
| `0x2600..0x26C0` | H4 | `0x1004` + 4 槽×`0x28`（w20 + PD_CTX 绝对三字段 + pdobj 三字段） |
| `0x2800..0x28C0` | H5 | `0x1005` + 4 槽×`0x28`（SDM 指针/h/v/[x22+4]/eSM） |
| `0x2A00..0x2A40` | H6 | `0x1006` + LR ring[4]（u64） |
| `0x2C00..0x2C40` | H7 | `0x1007` + LR ring[4]（u64） |
| cave payload 尾部 | — | **boot nonce 8B**（stage 生成；不在任何洞行内；read 回读进 JSON） |

- 每站点 4 槽 + `count&3` 轮转；`count` 为 16-bit（单字头），**溢出会使 magic 进位** ⇒
  read 报 `PROBE_BLIND`（可区分、非静默）；单轮建议 ≤ 60s。
- **`build_v71.json` 的 `hole.slots` 是唯一布局源**：read_v71 只按它解码（不再在 read 侧另写偏移）；json 另存人读 `hole.layout`。曾出现的 `0x2220+idx*0x40` 类脏文本已删除（asm 实际 = H2 `0x2208+idx*0x10`）。
- 写面与 `dc civac` 行严格落在本站点区；**每站点 dc 行数必须覆盖本区全部 64B 行**（构建期断言 + self-test 21）。
- 交错测试是**单线程 Unicorn**（验证写面/行不重叠），**不等于**真跨核并发；真并发只能靠“每站点独占 64B 行 + dc 覆盖”这个结构约束兜底。H2 槽3 `+0x2238..0x2247` 跨 `0x2240` 行，已补第二条 `dc civac`（否则末槽 strip/busy 可能停在缓存里、读侧看不到）。

## 4. 包形态与文件

```
build_v71.py      # 离线构建（clang 汇编 cave → 补丁占位 → 静态审计 → 落盘 json）
stage_v71.py      # 上机 staging：--plan-only/--min/--out/--raw/--boot-nonce/--wait-done
read_v71.py       # 读洞/状态向量/判读；--out/--raw/--role/--patch-state/--compare/--self-test
sess71.py         # 真机会话包装：每 150 次事务按 fd 重开（240/385 的会话预算对策）
dryrun71.py       # 只读预算演练（--words 300/700/--full；上机前先验 0x48+CamBox）
unicorn_test.py   # 离线验证（Unicorn 机械执行 + 交叉写面 + 语义判读，93 断言）
cave_merged.bin   # cave payload（代码 + pad + 8B nonce 占位）
cave_code_only.bin, payload_new.bin, payload_desc.bin, build_v71.json
SELFTEST.log / unicorn_test.log
```

- **8 desc**（= 引擎上限：1 cave + 7 hook）；**NEW = 1020B ≤ 0x400**（cave 代码 980B + pad 4 + nonce 8 = payload 992）；**MB_FLAGS = 1**；
  cave file `0x2000`（stock 零区 `0x1B78..0x3168` 内），PA `0x4_1CA38000`。
- 窗0 `0x4_10000000..0x4_30000000`（8 desc 全在此）；窗1(洞) `0x4_1A000000..0x4_1A004000`。
- `probe_hash = sha256(cave + NEW + DESC)`，见 `build_v71.json`；JSON 与 stage/read 一致。

## 4.5 真机会话预算（2026-12-10 21:2x 补，重要）

- **0x5C 的地址字段只有 32 位**（240 §①：`0x5C` 读 1 KiB，地址 `[4:8]` 4 B）⇒ **它读不了 `0x4_` 开头的 DRAM**。
  DRAM（cave/洞/PD_CTX/pdobj/环）只能走 **`0x48`（8 B 地址，4 B/帧）**。
- 服务 handler 的事务额度：240 §⑤ 实测 **190–200 次/会话**（按 fd 重开可续）；385 §⑥ 汇总 **≈450 请求 wedge**；
  298 实测 `0x9C` 半字写 **≈256 B 累计后挂起，16 B/块 + 0.5 s 暂停 + 断点续写可稳定装完 604 B**。
- 本包因此：
  - `read_v71.py`：cave 992 B → 248 帧 `0x48`，洞 3136 B → 784 帧，环 16 槽 32 帧，hook 7 帧，aux ≈5 帧；
    **sess71.CamBox 每 150 次事务 close/reopen**（不动相机内存，服务模式不变）⇒ 约 8 次重开读完。
  - `stage_v71.py`：cave live 门禁走 `0x48`（248 帧，CamBox 重开）；**SRAM 邮箱（0x08405xxx）回读走 `0x5C`**（1–2 帧）；
    `0x9C` 写 NEW/EXP/DESC 共 2168 B ≈ 1084 半字，**默认 16 B/块 + 0.5 s 暂停**（约 70 s），CamBox 每 150 次重开。
    `--fast` 保留旧的无分块写（仅离线/应急）。
- **边界（未真机验证）**：fd 重开是否重置相机侧额度，240 说"按 fd 重开而不是断电"（◇，非本项目实测）；
  若单会话/单轮仍 wedge，电源周期后**重跑 stage 即可**（ARM 前失败不会写 app；只是浪费一轮）。
  不建议在未验证前把 `--pause` 调小或去掉。

## 5. 判读（read_v71.py；只按审计 §4.4 矩阵）

| 观测 | 判读码 |
|---|---|
| magic/count 不一致 / live 门禁失败 | `PROBE_BLIND`（本份作废） |
| 视频 LR 计数 = 0（fill 0x89E930 + G2 0x89C43C） | `VIDEO_PATH_UNCONFIRMED`（INCONCLUSIVE；静照/其它 LR 不计） |
| 目标 SDM/h/v ≠ SDM10/h1/v3（对照 ≠ SDM13/h1） | `MODE_MISMATCH`（h1v3/对照口径未成立，只修应用流程） |
| 视频确认后 StatPas 入口 = 0 | `STATPAS_ENTRY_ZERO`（查 Begin/End、stats type；**不是**改 P+0xE64） |
| 入口>0、门后=0、record `+0xC98/+0xCA4`=0 | `STATPAS_EARLY_RETURN`（**不是 B4**） |
| 入口>0、门后=0（record 非全 0） | `STATPAS_GATE_BLOCKED` |
| 门后>0、CE 写点 = 0 | `STATPAS_GATE_CE_BLOCKED`（**verdict 不含 CE_WRITES**） |
| CE 写点>0、PD_CTX+8 不增、AEAC 停哨兵 | `B4_CE_WRITES_NO_PD_DATA` |
| PD_CTX+8 递增、环不可读（读取失败） | `INCONCLUSIVE_RING_UNREADABLE`（**不得**判环无效） |
| PD_CTX+8 递增、环无 valid+key 匹配槽 | `PD_SEQ_ADVANCE_RING_INVALID` |
| 环匹配、`pdobj+0xC0` 仍 NULL | `RING_KEY_AF_LIFECYCLE` |
| `pdobj+0xC0` 非 NULL、AF 站点 w20!=0 计数=0 | `AF_CONSUME_PRECONDITION` |
| 以上全活 | `PD_CHAIN_ALIVE_REVIEW`（仍需行为验证） |
| 正对照未活（`CONTROL_NOT_ALIVE`） | **目标结论 `INCONCLUSIVE`**（`--compare` 强制） |

`--compare` 元数据校验：`probe_hash` 必须两份相同且等于本包；A 必须 `--role control` 且
`patch_state=stock`、运行期 mode 必须 **SDM13/h1**；B 必须 `--role target`、`patch_state≠stock`、
mode 必须 **SDM10/h1/v3**；A/B 的 **boot nonce 必须不同**（同一 boot 拒比）；缺 `mode/patch_state/
boot_nonce/raw` 任一即**拒比**（rc=2）。

## 6. 如何跑（对照 → 目标）

```bash
# 0) 离线自测（必须全 PASS 才允许上机）
.venv-mac/bin/python work/s9port/probe/v71/build_v71.py
.venv-mac/bin/python work/s9port/probe/v71/unicorn_test.py        # 93 断言
.venv-mac/bin/python work/s9port/probe/v71/read_v71.py --self-test # 44 断言

# 1) 每轮：装桩 PASS（服务模式 04DA:2370）→ stage（8 desc，回读后 ARM）
.venv-mac/bin/python work/s9port/probe/v71/stage_v71.py --plan-only
.venv-mac/bin/python work/s9port/probe/v71/stage_v71.py --out /tmp/stage71.json --wait-done 120
#    同 boot 触发一次写桩（拍照/录 10s 落卡）→ DONE=0x5A5AA5A5

# 2) 正对照先跑：APS-C 1080p59.94（SDM13/h=1），patch_state=stock
#    warm power cycle → 正常模式录 ≥30s（同镜头、光圈≤F2.8、AF-C、录制中持续半按）
#    → warm power cycle → 服务模式只读
.venv-mac/bin/python work/s9port/probe/v71/read_v71.py \
    --role control --patch-state stock --label apsc60 --out /tmp/apsc60.json --raw

# 3) 目标：FF 1080p59.94 h1v3（+E1/E2 按 S3 状态），patch_state 如实填
.venv-mac/bin/python work/s9port/probe/v71/read_v71.py \
    --role target --patch-state h1v3+E1+E2 --label ff60 --out /tmp/ff60.json

# 4) 对比（A=正对照，B=目标；元数据不符拒比；对照不活 ⇒ INCONCLUSIVE）
.venv-mac/bin/python work/s9port/probe/v71/read_v71.py \
    --compare /tmp/apsc60.json /tmp/ff60.json
```

术语统一（审计 §2.6）：**warm power cycle**（不拔电池，DRAM/补丁保留，可读洞）/
**battery reset**（清 DRAM/补丁）/ **app reload**（只重载 app，探针失效）。文档禁止只写“电源周期”。

## 7. 边界与未闭环（如实）

- **纯离线**：未连相机、未写 NAND、未跑写桩；`stage/read` 的 live 门禁与 USB 路径未真机验证
  （沿用 v3.30/v7.0 的 `el3warm` 框架，逐字节门禁离线可验）。
- `count` 为 16-bit：单轮录制约 ≤60s；溢出 = magic 进位 = `PROBE_BLIND`（可识别，非静默）。
- H2/H3/H5 的 cave 使用 x9–x17 scratch：已从镜像核对这三处**最近一次 BL 已 clobber x0–x18**
  （等于站点处 caller-saved 已死）；H1 是函数入口同样安全；H4 用 v3.30 已验证的
  保存/恢复框架（x9/x11–x15/x30/NZCV 入栈还原 + 重放 cbz 语义）；H5 同法保存 x9–x15。
- H4 的 `w20` 与 `x20` 是同一物理寄存器：H5 处 `w20` 实际是 SDM 指针低 32（现场物理现实），
  eSM 身份改由 PA `0x4_16E602C0` 绝对读补足（序列化里命名为 `esm`）。
- PD 环 / lastSDM / 几何块：read 侧直读（已验证 PA），不进 cave；环读失败会给
  `PD_SEQ_ADVANCE_RING_INVALID` 判据打 `ring` 不可用标记（JSON `ring` 为空）。
- **denylist 一致性说明（不改 denylist 本身）**：本包显式禁止 `P+0xE64`、T0/全局 SDM 指针改动、
  “入口计数推导 CE 已配置”；建议台账把 v7.0 三个语义错误登记为
  `v70-stats-pd-ctx-confusion` / `statpas-entry-implies-ce-write` / `count-without-video-lr-in-verdict`
  （见 `build_v71.json` `sem.denylist`）。
- 未做：真机 A/B（按用户 2026-12-09 决定暂缓）、NAND/持久化、PD 环第一包大扫描
  （环读取已按已验证 PA 实现，16 槽×8B）。
