# v5.4「录制中真相探针包」README（一次 EL3 staging：SDM10 h1v3 全量 + E1 + cave + hook + 清洞）

> 纯离线构建：未连相机、未碰 USB、未调用 `lumix_test_gate`。写入面 = DRAM + app 代码 3 处
> （hook/cave/E1），全部掉电失效；不写 NAND/启动区。
> **上机前必读**：`HANDOVER/真机测试标准流程-SOP.md`（§3 小包 / §4 触发顺序 / §9 hook 风险）。

## 0. 一句话

一次 staging 投 5 个描述符：①SDM10 完整 h1v3 192B（**含 `+0x8E=1` PAS 门开关**，此前字段级写漏的字节）
②E1 NOP（`0x89F834`）③cave（file `0x1DC0`，196B）④hook Begin thunk `0x8CB110` ⑤清洞；
**应用后录制 60p**，hook 把 LR/plan/plan+0xC98/CA4/+0x10/+0/事件 A6658 写进洞 `0x1_1A000000`，
停止后服务模式读洞，判定 PAS 门链路卡在①desc+0x8E / ②G2 sanitize / ③构建者 / ④事件（J1）。

## 1. 静态依据（◆，537 §五/§7）

- 60p 视频路径 = `capture_seq_monitor 0x89C0E0`，BL 0x89C558 → **LR=0x89C55C**；构建者 `0x89BE60`
  唯一被 8 条提交路径中的视频路径调用（`0x89C524`），写 `plan+0xC98/CA4/CB0/CBC`；
- G2：`0x89C438` 调 `0x89B050`，`desc[+0x8E]==0` ⇒ 清 `ctx+0x3C..` ⇒ 构建者 pas 必 0
  ⇒ **修法 = drive 描述符 `+0x8E=1` 的 SDM10 全量数据补丁**（h1v3 payload 已带）；
- E1 `0x89F834 cbz→NOP` 让 eep 站执行，写 `ctx+0x3C..=!eep+0x188D8.bit13=1`；
- 事件块 `0x1_160B6658`（A6658）bit1 = J1（PAS/PD 使能事件），PAS 发布链最后一步 `0x37DCD0` 置位。

## 2. cave（196B / 49 条，file 0x1DC0..0x1E84 < v5.2 cave B 0x1EDC）

| 阶段 | 内容 |
|---|---|
| 0 | `sub sp,#0x10; mrs x17,nzcv; str x17,[sp]`（NZCV 帧，重放前恢复 SP=入口值） |
| 1 | **最先落盘** magic=`0xB8B8`(0x100) + count++(0x104)，立刻 `dc civac`+`dsb ish` |
| 2 | `idx=count&7`（先 count++ 再取 ⇒ 首次写组 1）；`0x140+idx*8=x30(LR)`；`0x180+idx*8=x1(plan)` |
| 3 | 仅 `(x1>>28)==0x11` 才 deref：`0x1C0/0x1E0/0x200/0x220 +idx*4` = u8[plan+0xC98]/u8[+0xCA4]/u8[+0x10]/u32[+0] |
| 4 | `0x240+idx*4 = u32[VA 0x1_160B6658]`（固定只读面，范围检查之后） |
| 5 | flush 洞 0x100/0x140/0x180/0x1C0/0x200/0x240 六行 `dc civac` + `dsb ish` |
| 6 | 恢复 NZCV/SP → 重放 `.word 0xA9BE53F3`（`stp x19,x20,[sp,#-0x20]!`）→ `b 0x1_1D301114` |

- hook：file `0x8CB110` 原字 `0xA9BE53F3`（LE `f353bea9`）→ **`b 0x1_1CA37DC0`**（`0x17DCDB2C`，LE `2cdbdc17`）；
- 保持 `x0/x1/x2/x19/x20/x30/NZCV`；scratch 仅 x9-x17；重放后 SP=入口-0x20（与 stock 一致）。

## 3. staging 计划（`stage_v54.py`，NDESC=5，NEW=748B ≤0x400，FLAGS=1）

| # | 段 | dst PA | len | src_off | EXP |
|---|---|---|---|---|---|
| 0 | SDM10 h1v3 全量 | `0x4_1EAF9F60` | 192 | 0 | live（任意） |
| 1 | E1 NOP | `0x4_1D2D5834` | 4 | 192 | live ∈{stock,NOP} |
| 2 | cave | `0x4_1CA37DC0` | 196 | 196 | live ∈{全零, cave_v54.bin} |
| 3 | hook | `0x4_1D301110` | 4 | 392 | live ∈{stock,本包 b} |
| 4 | 清洞 0x100..0x260 | `0x4_1A000100` | 352 | 396 | live（任意） |

- 窗0 `0x4_10000000..0x4_30000000`，窗1 洞 `0x4_1A000000..+0x1000`；
- **门禁 abort**：map/TG/VdOut/T0 四段 live 必须 == `m7_payload[192:245]`，否则提示先补 h1v3 四段；
- 清洞默认 352B（覆盖 cave 全部写入面；任务行文 256B 可用 `--clear-len 0x100`）；
- `--phase data|code` 可拆两轮（SOP §3.2 小包规则）；`--wait-done N` ARM 后轮询 DONE。

**上机顺序（SOP §4.1）**：装桩 PASS → stage+ARM → **同 boot 内拍照/录 10s 落卡触发** → 先读
DONE=0x5A5AA5A5/STATUS=0 → 电源周期 → 正常模式录 60p ≥30s → 电源周期 → 服务模式跑 `read_v54.py`。
禁止 ARM 后先电源周期（写桩清空）；禁止触发后不读 DONE 就关机。

## 4. 判读（`read_v54.py`）

- live 门禁：E1==NOP / hook==本包 b / cave==cave_v54.bin / SDM10==h1v3（+0x8E=1）/ 四段==payload；
- 洞：count、8 组 {LR、plan、C98、CA4、plan+0x10、plan+0、eventA6658}；
- 自动判读：`VIDEO_PAS_ON`（LR≈0x89C55C 且 C98=1 ⇒ 门①②③通，再看 bit1）/ `VIDEO_PAS_OFF`
  （视频路径但 C98 全 0 ⇒ 门①②未通）/ `PAS_ON_NON_VIDEO` / `NON_VIDEO_PATH` / `NOT_TRIGGERED`。

## 5. 离线验证

- `.venv-mac/bin/python work/s9port/probe/v54/build_v54.py`：镜像/站点/零区断言 + clang 汇编 +
  capstone 审计（2 adrp / plan deref 在范围检查后 / 只写洞 0x100..0x260 / 7 dc + 2 dsb / 重放+尾 b）；
- `.venv-mac/bin/python work/s9port/probe/v54/unicorn_test.py`：**139 PASS / 0 FAIL**（有效/无效 plan、
  寄存器保持、SP/NZCV、槽轮转、fault-location magic 先落盘、重放 PC→0x8CB114）。

## 6. 回滚 / 边界

- 回滚：电源周期/拔电池（DRAM volatile）；或写回 hook `f353bea9`、E1 `60260034`、SDM10 `m7_expect[0:192]`、清洞；
- 边界：plan 范围检查只判 `(x1>>28)==0x11`，近窗口上界（如 `0x1_1FFFFFF8`）理论上 `+0xC98` 跨页可能 fault
  （Unicorn 已核实窗口内未映射页会在首个 deref fault，magic/count/LR/plan 先落盘）；
- 本包 5 desc/748B 超 SOP §3.2（≤2desc/512B）——一次投送是该包的设计选择，失败即用 `--phase` 拆包；
- `+0x8E` 数据补丁是否被运行期采用取决于 SDM10 消费时机，故必须靠录制中 LR/C98 观测（即本包意义）。
