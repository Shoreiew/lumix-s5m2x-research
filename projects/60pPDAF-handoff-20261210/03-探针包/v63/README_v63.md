# v6.3 · End 读取前重填 PAS 描述符（适配 v6.x 洞环境）

> 子代理 `build-v63-final`，2026-12-10（**纯离线**：只读 `work/compress_pr_app.bin`
> （S5M2X V2.7 / MC8223X，36,160,000 B，sha256 `75a4946f…`）与 v5.9 已验证 cave 二进制；
> **未连相机、未碰 USB/写桩、未写任何固件/NAND/DRAM**）。
> 换算：**file = VA − `0x1_1CA36000`；PA = VA + `0x3_00000000`**。
> 等级：**◆ 指令/字节直读可复核｜◇ 强推断｜○ 未闭环**。

---

## 〇、本包回答什么

◆ 真机裁决（`analysis/537` §十九，v6.2 + E1 补装后 60s 录制）：
60p 链路（h1v3 含 `+0x8E` + E1 + E2）下 **fill 函数正确**把 PAS 描述符写进 cmd2 池记录
（fill 后 `+0x1C6C` 非 0，实测 70 次/60s），但 **Begin 的 `memset(record,0,0x22B8)`
（file `0xD3B518`）在 fill 之后、End 之前把描述符清掉**（Begin 前与 End 时门均 0）。

本包修复 = **End 读取描述符前重填**（v5.9 route B 设计，已过 Unicorn 67 PASS，本包直接复用其
cave 二进制），并按当前探针环境把「fill thunk hook」一并打进本包、**替换 v6.1 H6 End hook**：

```
fill thunk 0x8CB1B0 ──b──► cave_fill(file 0x1B80)  : msg→洞0xF00, fill_count++, b 写者 0xD4BB90
End 0xD40758 ──b──► cave_end(file 0x2400)          : gate==0 ⇒ memcpy(record+0x1C68, msg, 0x120)
                                                    → END_GATE_OPEN → PAS 事件 → PD 环有效槽
```

---

## 一、包结构（4 desc / NEW=376B ≤ 0x400 / FLAGS=1 / 窗1 洞 0x4_1A000000..0x4_1A002000）

| # | desc | dst PA | len | src_off | 站点/file | 说明 |
|---|---|---|---|---|---|---|
| 0 | `cave_fill` | `0x4_1CA37B80` | 36 | 0 | file `0x1B80` | 复用 v59 `cave_fill.bin`（sha `ad7a37f5…`） |
| 1 | `hook_fill` | `0x4_1D30D1B0` | 4 | 36 | file `0x8CB1B0` | `78021214`(b 0xD4BB90) → `74dadc17`(b 0x1_1CA37B80) |
| 2 | `cave_end` | `0x4_1CA38400` | 332 | 40 | file `0x2400` | 复用 v59 `cave_end.bin`（sha `1c04d4ae…`） |
| 3 | `hook_end` | `0x4_1D776758` | 4 | 372 | file `0xD40758` | `098d83d2`(mov x9,#0x1c68) / v6.1 `5e08cb17` → 本包 `2a07cb17`(b 0x1_1CA38400) |

- `DESC` = `807ba31c040000002400000000000000 b011301d040000000400000024000000
  0084a31c040000004c01000028000000 5867771d040000000400000074010000`
- 窗0 `0x4_10000000..0x4_30000000`；窗1（洞）`0x4_1A000000..0x4_1A002000`；
- `payload_new.bin` sha256 = `4110d4c72f62f0ab…`。
- v6.2 的 H8（`0xD4BCD0` fill-post）/ H9（`0xD3B514` begin-pre）与本包站点**不冲突**，保持原样。

### 复用依据（◆ 字节直读）

- 两段 cave 与 v5.9 产物**逐字节相同**（build 期 sha256 门禁 + 与 `v59/*.bin` 直接比对）；
- v5.9 设计已过 Unicorn **67 PASS**（本包复用同一 `unicorn_test.py` 断言集，仅改包级 desc/填充 hook 断言）；
- cave 落点均为**镜像 stock 零区**断言：file `0x1B80`（前 0x40B 全零）、file `0x2400..0x254C`；
- 站点原字节全部从镜像断言（见 json `hooks.*.context` / `sites_ctx` 等价物）。

### 两个 hook 的性质

- `hook_fill`（`0x8CB1B0`）：fill thunk 入口原 `b 写者 0xD4BB90`。改成先落 msg 到洞、再
  **尾 b 回写者**（cave_fill 不动 x0/x1/x2/x30），对 fill 语义透明。
- `hook_end`（`0xD40758`）：**替换现有 v6.1 H6 hook**。End 门判定现场原指令
  `mov x9,#0x1c68`；cave_end 末尾以**同语义 `mov x9,#0x1c68` + `b 0x1D77675C`** 等价重放。
  ⇒ **End 采样改由 cave_end 洞记录**（旧 H6 洞 `0x1500` 本 boot 不再更新，read 会标注）。

---

## 二、cave 行为（复用 v5.9，◆ Unicorn 断言）

### cave_fill（36B / 9 insn）

`adrp x10 洞页` → `str x0,[x10,#0xF00]`（msg 全局槽） → `ldr/add/str w11,[x10,#0xF14]`
（fill_count++） → `dc civac` + `dsb ish` → `b 写者 0x1_1D781B90`。
不碰 SP，不动 x0/x1/x2/x30（Unicorn B 组断言）。

### cave_end（332B / 83 insn）

1. 0xA0 栈帧保存 x0-x8/x10-x18/x30 + NZCV；
2. 洞采样头：magic=`0xC9C9`、count++、idx=count&7（**先落盘再 dc civac+dsb**）；
3. 无条件样本：`rec[idx]=x24`、`flags[idx]=0`、`msg_used[idx]=msg(0xF00)`；
4. 守卫：msg 在 app VA 段（`>>28==0x11`）、x24 在 app VA 段、`u32[msg+4] != 0`；
5. `gate_before[idx] = u32[x24+0x1C6C]`；**非 0 ⇒ 跳过（END_GATE_OPEN）**；
6. `gate==0` ⇒ `memcpy(x24+0x1C68, msg, 0x120)`（与写者 file `0xD4BCCC` 同一 memcpy veneer
   `0x1_1CA370A4`）→ flags bit0=1 → `gate_after[idx]=u32[x24+0x1C6C]`；
7. flush 洞 0xF00..0xFFF（4 行 dc）→ 恢复寄存器/NZCV → `mov x9,#0x1c68` → `b 0x1_1D77675C`。

⇒ **End 采样完整保留**：count / rec / gate_before / gate_after / flags / msg_used 全在 0xF00 洞。

---

## 三、洞布局（PA `0x4_1A000000`）

### 本包写（cave_end/cave_fill 写，read_v63 解码）

| 区 | 字段 | 宽度 | 写入者 | 含义 |
|---|---|---|---|---|
| `0xF00` | msg 全局槽 | u64 | cave_fill | 最新 fill 消息指针 |
| `0xF08` | magic=`0xC9C9` / count / idx | u32×3 | cave_end | End cave 命中次数；`idx=count&7` |
| `0xF14` | fill_count | u32 | cave_fill | fill thunk 本轮次数 |
| `0xF20+idx*4` | flags[8] | u32 | cave_end | bit0=本样本执行 memcpy |
| `0xF40+idx*8` | rec[8] | u64 | cave_end | x24 = End record |
| `0xF80+idx*4` | gate_before[8] | u32 | cave_end | 重填前 `u32[rec+0x1C6C]` |
| `0xFA0+idx*4` | gate_after[8] | u32 | cave_end | 重填后 `u32[rec+0x1C6C]` |
| `0xFC0+idx*8` | msg_used[8] | u64 | cave_end | 本样本取到的 msg |

计数语义：**先 ++ 再取槽**（第 k 次写槽 `k&7`，首次写槽 1；>8 次只留最近 8 次）。

### v6.x 复用洞（只读；本包不重装这些 hook，不写它们的洞）

| 区 | 字段 | 写入者 | read_v63 用法 |
|---|---|---|---|
| `0x1100` | H2 CE 配置写 magic=0xD2D2/count/idx/x30/x8/x20 | v6.0/v6.1 H2（`0xCF0380`） | 打印 count（可对基线算增量） |
| `0x1400` | H5 PD 发布 magic=0xD5D5/count/idx/x30/x0 | v6.0/v6.1 H5（`0x37DCD0`） | 打印 count（可对基线算增量） |
| `0x1500` | H6 旧 End 采样 magic=0xD6D6 | v6.1 H6（本 boot 已被本包 hook 替换） | **不再更新**，只作历史对照 |

⚠ 洞在 DRAM：电源周期（不拔电池）后仍可读；拔电池会清。

---

## 四、read_v63.py 输出与判读

### live 门禁（全部只读）

`cave_fill`==本包、`hook_fill`∈{stock 78021214, 本包 74dadc17}、`cave_end`==本包、
`hook_end`∈{stock 098d83d2, v6.1 5e08cb17, 本包 2a07cb17}、E1（`0x89F834`∈{stock,NOP}）、
E2（`0x89BFF0`∈{stock,mov w2,#1}）、h1v3 五段（`work/mode7/m7_payload.bin` 存在时只读核对）。

### 采样/计数

- 0xF00 区逐槽：flags / rec / **gate_before / gate_after 分布** / msg_used / count / fill_count / msg；
- H2(0x1100)/H5(0x1400) count；`--baseline read_v63_*.json`（或同 label 的旧结果）打印**增量**；
- H6 旧洞 0x1500 count（标注不再更新）；
- PD 数据面 live：A6654 / A6658（bit1）/ `pdobj+0x98` / `pdobj+0xC0` / `ctx+0x6C`(key) /
  `ctx+8` / DEDUPE / 环基址（优先读 `[0x4_1CDB3EC8]`，否则静态 `0x4_0FD61E18`）/
  **u8 写索引 `0x4_15C8898C` + 前 4 槽 `valid_u8@+0`、`seq_u8@+1`、`key_u32@+4`**。

### 判读码（互斥主判 + 组合 flag）

| 码 | 条件 | 含义 |
|---|---|---|
| **END_GATE_OPEN** | 任一有效样本 `gate_before != 0` | End 时描述符**本轮存活**（无需重填）⇒ param+0x90 非 NULL |
| **REFILL_RAN** | 任一有效样本 `flags bit0=1 且 gate_after != 0` | **End 前重填生效** ⇒ End 输出非 NULL |
| **REFILL_NOT_RUN** | cave_end 跑过但无重填（或 cave_end 未执行） | 看子因：fill_count=0 / msg_used 全 0 / rec 全 0 / 守卫拦截 / memcpy 后门仍 0（异常） |
| **EVENT_ON** | `A6658 bit1=1` 或 `A6654 != 0` | PAS/PD 使能事件已产生 |
| **PD_RING_VALID** | PD 环前 4 槽任一 `valid_u8==1` | 环有有效槽 |
| （PD_DATA） | `PD_RING_VALID` 且 `key == u32[ctx+0x6C]` | **唯一硬判据**（禁止用 u32/u64≠0 判 valid，`0xFFFF0000` 陷阱） |

判据链：`END_GATE_OPEN → EVENT_ON → PD_RING_VALID/PD_DATA`。
`--raw` 打印原始洞字节；`--label 60p` 落 `read_v63_60p.json`；`--self-test` 离线 23 断言。

---

## 五、上机顺序（必须按此顺序）

```
1) 装桩 PASS：服务模式 04DA:2370，EL3 写桩 PASS（先跑 harness/自检，见 SOP）
2) stage + ARM：
   默认（推荐）：.venv-mac/bin/python work/s9port/probe/v63/stage_v63.py --wait-done 120
    门禁：cave 两段 ∈ {stock 全零, 本包}；hook_fill ∈ {stock, 本包}；
          hook_end ∈ {stock, v6.1 5e08cb17, 本包}；EXP=live；回读 NEW/EXP/DESC 一致 → ARM
   USB 不稳：加 --min（cave EXP=全零、只读 2 个 hook 现场；**仅首次安装/新电源周期可用**）
3) 同一 boot 内触发一次拍照 / 录 10s 落卡（SMC 写桩执行；DONE=0x5A5AA5A5，APPLIED=4）
4) 读 DONE/STATUS/APPLIED/SKIPPED
5) 电源周期 → 正常模式录 60p ≥30s（普通视频路径）
6) 电源周期 → 回服务模式 → read_v63.py（可 --label 60p --raw）
```

⚠ **回滚**：全部是易失 DRAM 补丁，**电源周期即回滚**；不改 UPD/NAND/EEPROM。
⚠ 若洞已有本包 magic（同 boot 二次 stage）⇒ stage 默认提示；先电源周期。
⚠ `--min` 的 cave EXP=全零：若同 boot 已 stage 过（cave 已是本包）请用默认模式，否则 EXP 门禁会失败。

---

## 六、构建 / 离线验证（`SELFTEST.log` 有原始输出）

```bash
.venv-mac/bin/python work/s9port/probe/v63/build_v63.py        # 重建 desc/json（断言镜像原字）
.venv-mac/bin/python work/s9port/probe/v63/unicorn_test.py     # 行为验收 PASS 67 / FAIL 0
.venv-mac/bin/python work/s9port/probe/v63/stage_v63.py --plan-only   # staging 计划（零写入）
.venv-mac/bin/python work/s9port/probe/v63/read_v63.py --self-test    # 判读器自测 PASS 23 / FAIL 0
```

本包离线验收：
- `build_v63.py`：PASS（cave 两段与 v59 sha256 逐字节一致 + 站点原字/上下文镜像断言 +
  两段 stock 零区断言 + 复用 cave capstone 复核：adrp→洞页、尾 b 目标、cave_end 唯一 bl→memcpy veneer）；
- `unicorn_test.py`：**PASS 67 / FAIL 0**（包级 25 + fill 10 + end 有效现场 18 + 门/异常 6 + 集成 7
  + 其余；含 4 desc 结构、fill→end 同槽集成、9 次轮转、坏指针不 fault、NZCV/SP/寄存器保持）；
- `read_v63.py --self-test`：**PASS 23 / FAIL 0**（主判 4 状态 + EVENT_ON/PD 环 + 常量/洞解码 + 增量）；
- `stage_v63.py --plan-only`：PASS（4 desc / NEW=376B / DESC 回读 hex / 两窗 / FLAGS=1）。

文件 sha256（本轮离线构建产物；原始输出见 `SELFTEST.log`）：

| 文件 | sha256 |
|---|---|
| `cave_fill.bin` (36B) | `ad7a37f504e3fa4390ee834a8e5af64be4c60458d2799f68ef5a493c9a1c1fe1` |
| `cave_end.bin` (332B) | `1c04d4ae0eff07afa9fec71109b65b5c116f3d14b63c9d0aad6e96dfa226bbda` |
| `payload_new.bin` (376B) | 见 `build_v63.json` `stage.new_sha256` |

---

## 七、边界与风险

- **本包只修「End 前重填」**：若 END_GATE_OPEN/REFILL_RAN 后仍无 EVENT_ON / PD_DATA，
  缺口在更下游（StatPas→CE 配置→PAS 事件→发布链），与 537 §18.3 的链一致，不在本包范围。
- **End 采样链路变化**：v6.1 H6 hook 被替换后旧 H6 洞 `0x1500` 不再更新；End 采样看本包 0xF00 洞。
  H2/H5 洞（0x1100/0x1400）由已安装的 v6.0/v6.1 hook 继续更新，可用于「fill 活但环空」对照。
- `cave_end` 重填的 memcpy 发生在 End 现场（cmd2 池记录内，与 stock 写者同一语义与长度），
  写 `+0x1C68..+0x1D87`；若 record 指针守卫失败（非 app VA 段）则不写、只记样本。
- PD 环基址优先读静态指针槽，读不到时用 `0x4_0FD61E18` 静态值；两者不一致时以指针槽为准并打印。
- 未闭环（沿用 537/deep_ring_format）：`+2/+3` 残留来源、生产者 C/D 的上级 gate、60p 下 PAS 事件
  是否真正产生；本包只提供判据与采样，不改变这些结论。
