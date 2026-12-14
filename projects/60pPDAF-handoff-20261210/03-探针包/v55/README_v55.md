# v5.5「End 侧 record 描述符探针」README（2 desc：cave2 + hook2）

> 纯离线构建：未连相机、未碰 USB、未调用 `lumix_test_gate`。写入面 = app 代码 2 处
> （cave2 file `0x1E90` / hook2 file `0xD40758`），全部掉电失效；不写 NAND/启动区。
> **上机前必读**：`HANDOVER/真机测试标准流程-SOP.md`（§3 小包 / §4 触发顺序 / §9 hook 风险）。

## 0. 一句话

v5.4 证明"E2 后 plan 侧 pas=1、但事件 A6658 仍 0"⇒ 唯一剩余缺口 = Begin memcpy 之后
`record+0x1C68/+0x1C6C`（PAS 描述符，跨组件 RTOS 回填）。本包在 **End 函数 `0xD3F920`
判定 PAS 描述符的现场**（`file 0xD40758`，x24=record）hook 采样这两个字段写洞：
`+0x1C6C!=0` ⇒ 描述符已回填（跨组件假设成立）；全 0 ⇒ app 侧不可达（固件级边界）。

## 1. 静态依据（◆）

```
End 函数 file 0xD3F920 @ file 0xD40758：
  0xD40758 mov x9, #0x1c68          ; <- hook 站点（原字 0xD2838D09 / LE 098d83d2）
  0xD4075C add x0, x24, x9          ; x24 = record 指针
  0xD40760 ldr w2, [x24, #0x1c6c]   ; 描述符门
  0xD40764 cmp w2, #0
  0xD40768 csel x0, x0, xzr, ne
  0xD4076C str x0, [x1, #0x90]      ; param+0x90 = record+0x1C68（仅当门!=0）
```
- record = 池记录 `0x22B8B`，来自 Begin `0xD3B080` 的 memcpy 目标；Begin 只拷 plan 的 `0xD20`
  字节 ⇒ `+0x1C68/+0x1C6C` 在 `0xD20` 之外、app 内无写者 ⇒ 跨组件回填假设（534/537）。
- 下游：`param+0x90 → ctx+0x368 → Isp_common_StatPas 0xCEEE80 → CE`；
  `+0x1C6C!=0` ⇒ 描述符存在，否则 `param+0x90=NULL`，StatPas 空描述符静默失败。

## 2. 地址（file→VA/PA 全部由 app base 计算）

app base：VA `0x1_1CA36000` / PA `0x4_1CA36000`（镜像 sha256 `75a4946f…b333`）。

| 对象 | file | VA | PA |
|---|---|---|---|
| hook2（End 站点） | `0xD40758` | `0x1_1D776758` | `0x4_1D776758` |
| cave2 | `0x1E90` | `0x1_1CA37E90` | `0x4_1CA37E90` |
| 洞 | — | `0x1_1A000000` | `0x4_1A000000` |
| 事件 A6658（只读） | — | `0x1_160B6658` | `0x4_160B6658` |

> **勘误**：任务行文写 next/cave 返回 `0x1_1D3075C`，按 file `0xD4075C` 实际应为
> `0x1_1D77675C`（`0x1_1CA36000 + 0xD4075C`）。本包一律由 file 偏移计算并已用 Unicorn 验证。

## 3. cave（220B = 55 条 ≤ 0x100，file 0x1E90..0x1F6C）

| 阶段 | 内容 |
|---|---|
| 0 | `stp x10,x11,[sp,#-0x40]!; stp x12,x13,[sp,#0x10]; stp x14,x15,[sp,#0x20]; stp x16,x17,[sp,#0x30]`（只保存 8 个 scratch） |
| 1 | **最先落盘**：洞 `0x300` magic=`0xB9B9`、`0x304` count++，立刻 `dc civac`（0x300 行）+ `dsb ish` |
| 2 | `idx=count&7`；`0x340+idx*8 = x24`（record 指针，无条件） |
| 3 | x24 ∈ `[0x1_0F000000, 0x1_40000000)` 才 deref：`0x380/0x3A0/0x3C0/0x3E0/0x400 +idx*4` = u32[rec+0x1C68]/[+0x1C6C]/[+0xC98]/[+0xCA4]/[+0x22B0] |
| 4 | `0x420+idx*4 = u32[VA 0x1_160B6658]`（事件 A6658，bit1=J1，无条件） |
| 5 | flush 洞 `0x300..0x43F`（5 行 × 0x40，`dc civac` 循环）+ `dsb ish` |
| 6 | 恢复 x10-x17/SP → `mov x9,#0x1c68`（原指令语义）→ `b 0x1_1D77675C`（尾 b，不动 x30） |

- 保持：`x0-x8 / x10-x17 / x20-x24 / x30 / SP`（Unicorn 逐寄存器断言；x24 只读不写）；
- `x9` 由 cave 末尾置 `0x1C68`（与 stock 原指令一致）；
- NZCV 不保存，**安全**：返回点 `0xD4075C add`、`0xD40760 ldr` 不读标志，`0xD40764 cmp` 重新置标志后 `csel` 才使用；
- 范围检查区间语义 = 下界含（`0x1_0F000000`）/上界开（`0x1_40000000`），Unicorn 边界用例已验证；
- 无效 record（0/0xDEADBEEF/低于/高于）**不 deref、不 fault**，仅 record 槽+事件落洞。

## 4. staging（`stage_v55.py`，NDESC=2，NEW=224B，FLAGS=1）

| # | 段 | dst PA | len | src_off | 门禁 / EXP |
|---|---|---|---|---|---|
| 0 | cave2 | `0x4_1CA37E90` | 220 | 0 | live ∈ {全零 stock, cave_v55.bin}；EXP=live |
| 1 | hook2 | `0x4_1D776758` | 4 | 220 | live ∈ {stock `098d83d2`, 本包 `ce05cb17`}；EXP=live |

- 窗0 `0x4_10000000..0x4_30000000`（cave2+hook2 均在窗内），窗1 洞 `0x4_1A000000..+0x1000`；
- 回读 NEW/EXP/DESC 一致后才 ARM；`--plan-only`（离线打印）/`--wait-done N`（ARM 后轮询 DONE）；
- **上机顺序（SOP §4.1）**：装桩 PASS → stage+ARM → 同 boot 拍照/录 10s 落卡触发 SMC →
  先读 `DONE=0x5A5AA5A5/STATUS=0` → 电源周期 → 正常模式录 60p ≥30s（End 站点命中）→
  电源周期 → 服务模式 `read_v55.py`。禁止 ARM 后先电源周期；禁止触发后不读 DONE 就关机。

## 5. 判读（`read_v55.py`）

- live 门禁（全只读）：`cave2==cave_v55.bin` / `hook2∈{stock,本包}` /
  `h1v3`（SDM10 192B 且 `+0x8E=1` + map/TG/VdOut/T0 四段）/ `E1∈{stock,NOP}` / `E2∈{stock,mov w2,#1}`；
- 洞解码：`0x300 magic/0x304 count`、8 组 {record、rec+0x1C68、+0x1C6C、+0xC98、+0xCA4、+0x22B0、eventA6658}；
  只判 count 覆盖到的槽（第 k 次写组 `k&7`，首次写组 1）；
- 自动判读（互斥主判 + `EVENT_ON` 标志）：
  - `HOOK_NOT_RUN`：magic/count 无效 ⇒ cave 未执行（hook 未装/End 未调用/未录制）；
  - `REC_NULL`：count>0 但 record 全 0/越界 ⇒ End 现场拿不到 record 指针；
  - `DESC_PRESENT`：任一有效 record 的 `+0x1C6C != 0` ⇒ **PAS 描述符已被跨组件回填**（★决定性）；
  - `DESC_NULL`：`+0x1C68/+0x1C6C` 全 0（或仅 1C68 非 0 而门=0）⇒ End 侧 `param+0x90=NULL`；
  - `EVENT_ON`：任一组 A6658 bit1=1 ⇒ J1（PAS/PD 使能事件）已产生；
- `--self-test`：离线合成洞数据自测 6 种状态 + 槽映射（不连相机）。

## 6. 离线验证（本包已跑）

- `.venv-mac/bin/python work/s9port/probe/v55/build_v55.py`：镜像 sha/站点 7 条原字节/零区断言 +
  clang 汇编 + capstone 审计（2 adrp / record deref 在范围检查后 / 洞写白名单 0x300..0x43F /
  2 dc + 2 dsb / 重放字=原指令 / 尾 b 目标）；
- `.venv-mac/bin/python work/s9port/probe/v55/unicorn_test.py`：**103 PASS / 0 FAIL**
  （有效 record 全字段+寄存器保持/无效 record 不 deref/双边界/fault-location magic 先落盘/槽轮转）；
- `.venv-mac/bin/python work/s9port/probe/v55/read_v55.py --self-test`：**7/7 PASS**；
- `.venv-mac/bin/python work/s9port/probe/v55/stage_v55.py --plan-only`：NDESC=2 / NEW=224B / 窗口打印。

## 7. 回滚 / 边界

- 回滚：电源周期/拔电池（DRAM 补丁与洞全部失效）；
- 本包只读 record，不写 record/plan；hook 失败模式 = End 路径异常（cave 寄存器保持已 Unicorn 验证）；
- cave 未保存 NZCV 属有意取舍（见 §3）；若上机发现 End 路径对标志敏感（理论无，`cmp` 在 `csel` 前重设），
  回滚电源周期即可；
- 洞 `0x300..0x43F` 首次使用（v5.4 只占 0x100..0x260），本包**不清洞**：stage 只读打印
  `洞0x300 magic/count` 现状；若 count 起点非 0（旧残留），read 以 magic=`0xB9B9` 认包、
  槽仍按 `count&7` 覆盖（→ count≥8 时 8 组全被本 cave 重写）；
- 若 count=0：先查 hook2/cave2 门禁与"录制触发是否真的落卡"，再查 End 是否在该录制模式执行；
- 若 record 恒 0：End 现场 x24 口径与 Begin 假设不符 ⇒ 改采 Begin 返回/`param+0x40` 的 record 指针。
