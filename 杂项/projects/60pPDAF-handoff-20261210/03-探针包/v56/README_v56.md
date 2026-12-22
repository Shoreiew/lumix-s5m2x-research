# v5.6 · PAS 描述符填充链探针

> 子代理 `build-v56-fillprobe`，2026-12-10 16:09–16:5x（时间盒 55 min），**纯离线**：
> 只读 `work/compress_pr_app.bin`（S5M2X V2.7 / MC8223X，36,160,000B，sha256 `75a4946f…`，
> VA 基址 `0x1_1CA36000` / PA 基址 `0x4_1CA36000`）与既有报告；**未连相机、未碰 USB、未跑 gate**。
> 换算：**file = VA − `0x1_1CA36000`**；PA = VA + `0x3_00000000`。
> 等级：**◆ 指令/字节直读可复核｜◇ 多源自洽推断｜○ 未闭环**。

## 〇、目标

在 60p 录制中采样 PAS 描述符填充链，判定"填充块为何没执行"：
1. **填充 thunk 是否执行**（file `0x8CB1B0` → 写者实现 `0xD4BB90`）；
2. **门 A**（file `0x89D408` 区，值 `[[x20+0x198]+0x18000+0x854]` vs 1/2）；
3. **门 B**（file `0x89D458` 区，`cbnz w1,#0x89E8BC`，w1=旗标数组扫描结果）。

## 一、站点确认结果（◆ 原字节从镜像断言）

| hook | file | VA / PA | 原字（LE） | 原指令 | 处理 |
|---|---|---|---|---|---|
| A fill | `0x8CB1B0` | `0x1_1D3011B0` / `0x4_1D3011B0` | `78021214` | **`b #0xD4BB90`**（尾调用 thunk 入口） | 4B 替换 `b cave_fill`；cave 尾 **`b 0xD4BB90`**（原指令语义；`0x8CB1B4` 是 `udf #0`，不可达，故无 "next"） |
| B 门A | `0x89D408` | `0x1_1D2D3408` / `0x4_1D2D3408` | `00604091` | `add x0,x0,#0x18,lsl#12` | 替换 `b cave_gateA`；重放原 add 后 `b 0x89D40C`（next=`ldrh w0,[x0,#0x854]`） |
| C 门B | `0x89D458` | `0x1_1D2D3458` / `0x4_1D2D3458` | `21a30035` | **`cbnz w1,#0x89E8BC`** | 替换 `b cave_gateB`；CBZ 族 PC 相对，搬移后**按语义重编码**：`cbnz w1→本地`；未取 `b 0x89D45C`（原 next），取 `b 0x89E8BC`（原目标） |

站点上下文逐字断言见 `build_v56.py` 的 `HOOK_CTX`（build 时逐条比对，防镜像漂移）。
`x30` 在 hook A 入口 = **调用点返回地址**：`0x89E930` = 视频 capture monitor 的 `bl 0x8CB1B0`
返回点；`0x8B4984` = 静照侧调用点 —— 用于区分视频/静照路径（read 自动解析）。

## 二、cave 选址（◆ capstone 审计；**对任务选址的修正**）

任务给的 `file 0x1A00..0x1DB4` 经审计**不是空区**：`0x19BC..0x1B77` 是 28 条 16B 槽的
`adrp/add/br x16` 尾调用 **veneer 表**（stock 非零，禁止覆盖）。真正的 stock 零填充从
**`0x1B78` 起、到 `0x3000` 之后**（`0x1B78..0x3000` 共 5256B 全零，已断言）。
故三 cave 改放 `file 0x1B80 / 0x1C40 / 0x1CE0`，全部落在 `0x1B80..0x1DC0` 内，
**避开 v5.4 cave 0x1DC0..0x1E84、v5.5 cave 0x1E90..0x1F6C 与 veneer 表**：

| cave | file 区间 | VA | 长度/指令 | 内容 |
|---|---|---|---|---|
| `cave_fill.bin` | `0x1B80..0x1C34` | `0x1_1CA37B80` | 180B / 45 insn | 洞 0x500 区采样 |
| `cave_gateA.bin` | `0x1C40..0x1CDC` | `0x1_1CA37C40` | 156B / 39 insn | 洞 0x660 区采样 |
| `cave_gateB.bin` | `0x1CE0..0x1D5C` | `0x1_1CA37CE0` | 124B / 29 insn | 洞 0x740 区采样 |

约束（build 逐条断言）：只用 `x10-x17` scratch、**无栈帧**（不动 SP）、不写 `x0-x9/x18-x19/x20-x30`；
每条 cave 只 1 个 `adrp`（洞页）；magic/count 最先落盘并 `dc civac + dsb ish`；
每个 cave 自带 `dc civac` flush 覆盖自己的写入行；deref 全部在范围守卫（`高 32 位 == 1`）之后；
所有条件分支/cbnz 均落在 cave 内（capstone 逐指令断言）。

## 三、洞字段布局（PA `0x4_1A000000`，三 hook 共写 `0x500..0x83F`）

```
A 填充 thunk 入口（file 0x8CB1B0）
  0x500 magic=0xBABA          0x504 count（idx=count&7，首次写组 1）
  0x540+idx*8  LR(x30)        0x580+idx*8  x0(msg=ctx+0x5E8)      0x5C0+idx*8  x1
  0x600+idx*4  u32[x0]        0x620+idx*4  u32[x0+4]=req[4]       0x640+idx*4  u32[x1+4]
B 门 A 现场（file 0x89D408）
  0x660 magic=0xBBBB          0x664 count      0x668 idx
  0x680+idx*8  x20            0x6C0+idx*8  [x20+0x198]（add 前 x0）
  0x700+idx*4  门A 值 = u16[[x20+0x198]+0x18000+0x854]
C 门 B 现场（file 0x89D458）
  0x740 magic=0xBCBC          0x744 count      0x748 idx
  0x750+idx*4  w1（扫描结果）  0x780+idx*8  x20                0x7C0+idx*8  x22(扫描游标)
```

> 与任务字段锚点的差异（如实说明）：门 A 每个样本需存 x20(8B)+mid(8B)+门值(4B)=20B，
> 8 组=160B，无法塞进 `0x660..0x69F` 的 64B，故 B 区实际用 `0x660..0x71F`；
> 门 C 起点顺延到 `0x740`（不是行文的 `0x6A0`）。窗口 1 = 洞 `0x4_1A000000..+0x1000` 覆盖全部。

## 四、Unicorn 离线验证（159 断言全 PASS）

`.venv-mac/bin/python work/s9port/probe/v56/unicorn_test.py` → **PASS 159 / FAIL 0**
（含包级静态审计、三 cave 有效现场、参数范围、寄存器保持、重放/尾 b、deref 守卫、
fault-location、8 组槽轮转、三洞互不污染；`cave_fill` 验证 `PC→0x1_1D781B90`（写者入口）、
LR/x0/x1/msg0/msg4/f4 全部落洞；`cave_gateA` 验证重放后 `x0=mid+0x18000`、PC→`0x1_1D2D340C`、
门值 1/2/3；`cave_gateB` 验证 `w1!=0→PC=0x1_1D2D48BC`（填充块入口）、`w1==0→PC=0x1_1D2D345C`）。

## 五、staging 包（6 desc / NEW=472B / MB_FLAGS=1）

| desc | 目标 PA | 长度 | EXP |
|---|---|---|---|
| 0 cave_fill | `0x4_1CA37B80` | 180 | live 任意（EXP=live） |
| 1 cave_gateA | `0x4_1CA37C40` | 156 | live 任意（EXP=live） |
| 2 cave_gateB | `0x4_1CA37CE0` | 124 | live 任意（EXP=live） |
| 3 hook_fill | `0x4_1D3011B0` | 4 | ∈ {`78021214`, `74dadc17`} |
| 4 hook_gateA | `0x4_1D2D3408` | 4 | ∈ {`00604091`, `0e92dd17`} |
| 5 hook_gateB | `0x4_1D2D3458` | 4 | ∈ {`21a30035`, `2292dd17`} |

`MB_FLAGS=1`；窗0 `0x4_10000000..0x4_30000000`、窗1 洞 `0x4_1A000000..0x4_1A001000`；
`NEW=472B <= 0x400`；回读 NEW/EXP/DESC 一致后才 ARM。
上机：装桩 PASS → `stage_v56.py`（+ARM）→ 同 boot 拍照/录 10s 触发 → 读 DONE →
电源周期 → 正常模式 **录 60p ≥30s** → 电源周期 → 服务模式 `read_v56.py`。
回滚：电源周期/拔电池（DRAM 补丁与洞全部失效）。

## 六、read 判读逻辑（`read_v56.py`）

- live 门禁：3 cave == `cave_*.bin`；3 hook == 本包 b（==stock 记未装）；h1v3/E1/E2 只读核对（同 v5.5）。
- 解码三洞 0..7 组样本全部打印（供人工判读），LR 自动解析视频/静照调用点。
- 自动判读（主判 + 两门诊断）：
  - `FILL_RUN_MSG4_0`：hook A count>0 但 8 组 `u32[msg+4]` 全 0
    ⇒ 写者 `0xD4BBE4 ldr w5,[x19,#4]; cbz w5,0xD4BD80` **提前返回**，未 memcpy 到 `record+0x1C68`（★关键分支）；
  - `FILL_RUN`：count>0 且 msg+4 非 0 ⇒ 写者门通过，填充链应已执行；
  - `FILL_NOT_RUN`：hook A count=0 ⇒ 未进填充 thunk，再看门诊断；
  - `DOOR_B_BLOCK`：门 B count>0 且 w1 全 0 ⇒ 旗标数组扫描为空，`cbnz` 不取 ⇒ 跳过 `0x89E8BC` 填充块；
  - `DOOR_A_BLOCK`：门 A count>0 且门值出现 1/2 之外 ⇒ 走 `0x89D420` 旁路（`bl 0x89AD70`）。
- 静态说明（写进 `build_v56.json.judge.static_notes`）：门 A 三个分支最终都汇聚到 `0x89D43C`
  旗标扫描（1⇒`0x89D430` 预处理，2⇒扫描，其它⇒`0x89D420` 旁路），**真正决定是否进填充块的是门 B 的 w1**；
  `0x89D400 cbz w0⇒0x89D43C` 与 `0x89D3FC cbz⇒0x89D43C` 两条旁路会绕过 hook B，故 caveB count 可小于 caveC。
- 两分支（`0x89D45C` 起 / `0x89E8BC` 起）到首个置旗标指令前均无旗标消费者（capstone 静态扫描），
  故 cave 不保存 NZCV（避免 EL0 `msr nzcv` 可用性风险）。

## 七、自测命令

```
.venv-mac/bin/python work/s9port/probe/v56/build_v56.py        # 构建 + 镜像断言 + capstone 审计
.venv-mac/bin/python work/s9port/probe/v56/unicorn_test.py     # 159 断言
.venv-mac/bin/python work/s9port/probe/v56/read_v56.py --self-test   # 判读自测（10/10）
.venv-mac/bin/python work/s9port/probe/v56/stage_v56.py --plan-only  # 6 desc 计划（零写入）
```

## 八、边界（○）

- caveB 的 `[x20+0x198]` 守卫只查"高 32 位 == 1"，未映射页仍会 fault（测试覆盖 fault-location：
  magic/count/x20/mid 在 fault 前已落盘）——真机上若 x20 非法只丢该次样本，不影响其它 hook。
- caveA 的 `u32[x0]/u32[x0+4]` 守卫同上；msg 指针正常时应为 `ctx+0x5E8`（app 数据段）。
- Read 的 `DOOR_A_BLOCK` 是"走旁路"而非"直接阻断"（旁路仍汇聚到扫描），报告里按此语义解读。
- 本包只做 L0 采样，不改任何游戏数据；描述符"为何没执行"的最终判定需 read 回来的 8 组样本。
