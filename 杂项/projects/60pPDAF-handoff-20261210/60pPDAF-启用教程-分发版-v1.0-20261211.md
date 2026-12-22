# S5M2X 60p (FULL 1080p59.94) 启用 PDAF —— 实验性修改教程 v1.0

> 适用：LUMIX DC-S5M2X（MC8223X），固件 V2.7（app 镜像 36,160,000 B，sha256 前 16 `75a4946f2b762f0b`）
> 状态：**实验性（仅 DRAM 易失修改）**。数据链已由真机计数验证；AF 主观行为与重复性仍待补充验证。
> 性质：**不修改固件、不写 NAND**；所有修改在内存中生效，**拔电池即完全恢复**。
> 日期：2026-12-11 · 作者：LUMIX 逆向项目组

---

## 0. 一页摘要

原厂 S5M2X 的 FULL 1080p60 没有 PDAF（传感器 h=2 读出破坏相位对）。本方案在内存中做 **5 组补丁**，使 60p 走 h1v3（h=1,v=3）并在 PAS/CE 链上打开 PD 数据：

| # | 补丁 | 作用 |
|---|---|---|
| 1 | **h1v3 五件套**（SDM10/映射表/TG/VdOut/T0，含 P-A 几何） | 60p 传感器模式改为 h1v3，并让描述符几何自洽 |
| 2 | **E1**（`0x89F834` NOP） | 跳过 eep 站前置判断，保证 flags 写入 |
| 3 | **E2**（`0x89BFF0`，`mov w2,#1`） | 强制视频请求的 PAS 输出使能 |
| 4 | **G2 NOP**（`0x89B068` NOP） | **关键**：阻止 G2 把 PAS flags 清 0，使 fill 真正触发 |
| 5 | 验证探针（可选） | 计数 gateB/fill/CE/PD，确认链路打开 |

**回滚：拔电池 10 秒。**（普通开关机可能保留内存补丁，必须以拔电池为准）

---

## 1. 前置条件

1. **相机**：S5M2X，固件 V2.7（其它版本地址可能不同，不可套用）；
2. **工具链**（本项目仓库，已在本机 macOS 验证）：
   - Python 环境：`source work/mac/env.sh`（.venv-mac）；
   - 服务模式 USB 工具：`work/el3warm/`、`work/ctl/install_resume.py`；
   - EL3 写桩：`work/el3warm/stub_write_0820c300.bin`（SMC 写桩，需先安装）；
   - h1v3 补丁数据：`work/mode7/m7_payload_pA.bin`（P-A 几何版）；
   - 步骤脚本：`work/s9port/probe/v75/stage_target_h1v3_pA.py`、`work/s9port/probe/v75/stage_g2_nop.py`；
   - 可选验证探针：`work/s9port/probe/v722/`（轻量计数）。
3. **安全底线**：
   - 不改 NAND、不写 loader1/program#0；
   - 不拔电池以外的方式"清 DRAM"都不彻底（普通开关机可能保留补丁）；
   - 操作中相机可能重启/黑屏（本方案实验中发生过），**拔电池即恢复**。

---

## 2. 进入服务模式与 USB

1. 相机装电池，**电源关**；
2. **按住 PLAY + AF-ON 不放，再拨电源开** → 进入**服务模式**（屏幕显示服务模式界面）；
3. USB-C 线连接电脑；
4. 确认枚举：`04da:2370`（macOS：`python -c "import usb.core;print([hex(d.idProduct) for d in usb.core.find(find_all=True,idVendor=0x04da)])"`）。
   - 若枚举为空/掉线：重新插拔 USB；仍不行则重进服务模式。

---

## 3. 安装 EL3 写桩（每次冷启动后需重装）

```bash
source work/mac/env.sh
python work/ctl/install_resume.py --stub work/el3warm/stub_write_0820c300.bin
# 必须看到：RESULT: PASS
```

---

## 4. 应用 h1v3(P-A) + E1 + E2（7 个描述符，一次快门）

```bash
python work/s9port/probe/v75/stage_target_h1v3_pA.py
# 必须看到：REQ=0xa5a55a5a -> ARMED（且"回读: OK"）
```

1. **按一次快门**（SMC 触发写桩执行）；
2. 等 2 秒；
3. 验证：读 MB（`0x08404F00`）：`APPLIED=7`、`DONE=0x5A5AA5A5`；
   或直接确认：SDM10 `PA 0x4_1EAF9F60` 的 `+0x8E=1`、`+0xA2=4`、`+0xB0=4`、`+0xB2=4`；
   `file 0x89F834`=`1f2003d5`（E1）、`file 0x89BFF0`=`22008052`（E2）。

> 若 `APPLIED<7`：多数是 DRAM 状态不匹配（例如未拔电池导致旧补丁残留）——
> **拔电池 10 秒重来**。

---

## 5. 应用 G2 NOP（1 个描述符，再一次快门）

```bash
python work/s9port/probe/v75/stage_g2_nop.py
# 必须看到：REQ=0xa5a55a5a -> ARMED
```

1. **按一次快门**；
2. 等 2 秒；
3. 验证：`file 0x89B068`（PA `0x4_1D2D1068`）= `1f2003d5`（NOP），`APPLIED=1`；
4. **在服务模式静止 30 秒**，确认无重启/黑屏（若有 → 拔电池，重来或放弃）。

---

## 6. 验证 60p PDAF

### 6.1 主观验证（无需探针）
1. 电源关 → 正常开机；
2. 视频模式：**FULL 画幅 / FHD 1080p59.94 / AF-C / 光圈 F≤2.8**；
3. 对准移动目标，观察**追焦响应**是否比原厂更快/更"咬住"；
4. 确认录制正常、无花屏/异常。

### 6.2 计数验证（推荐，客观）
```bash
# 装轻量探针（5 desc）
python work/s9port/probe/v722/stage_v722.py --min
# ARMED 后按快门，验证 APPLIED=5
# 电源关→正常开机→录 60p 60s→停止→电源关→服务模式→USB
python work/s9port/probe/v722/read_v722.py --mode 60p --out /tmp/success60.json
```
成功判据：`gateB_pass>0 ∧ fill>0 ∧ CE>0 ∧ PD>0`（四项增量均 >0）。
本轮实测参考：gateB_pass +5368、fill +5369、CE +648、PD +49。

> 注意：v7.22 探针会替换 fill/CE 计数点；若之前已装同一位置探针，用 `--replace-old`。

---

## 7. 回滚（完全恢复原厂行为）

1. **拔电池，等 10 秒**，装回；
2. 正常开机即可（固件/EEPROM 均未改动）；
3. 如需彻底确认：进服务模式检查 `SDM10 +0x8E=0`（原厂值）、`0x89B068=7ff00039`（原厂）。

---

## 8. 补丁明细表（供审计/手工核对）

> 地址规则：`file = VA − 0x1_1CA36000`；`PA = VA + 0x3_00000000`

| 段 | file 偏移 | 宽度 | 内容/原值 → 新值 | PA |
|---|---|---|---|---|
| h1v3 SDM10 | `0x20C3F60` | 192 B | 见 `m7_payload_pA.bin[0:192]`；h=1,v=3,Hact 6064,Vact 1136；`+0x8E=1` | `0x4_1EAF9F60` |
| h1v3 map[10] | `0x20BADD2` | 1 B | `0x23 → 0x03` | `0x4_1EAF0DD2` |
| h1v3 TG(10,5994) | `0x20BDB4C` | 4 B | `0x00000140 → 0x000000C8` | `0x4_1EAF3B4C` |
| h1v3 VdOut[10] | `0x20BB438` | 44 B | 见 payload 段（44B） | `0x4_1EAF1438` |
| h1v3 T0[46] | `0x209E8C8` | 4 B | `7 → 10` | `0x4_1EAD48C8` |
| **P-A 几何** | `0x20C4002` / `0x20C4010` / `0x20C4012` | 2 B ×3 | `08 00→04 00`；`0D 00→04 00`；`08 00→04 00` | SDM10 `+0xA2/+0xB0/+0xB2` |
| **E1** | `0x89F834` | 4 B | `60260034 → 1f2003d5` | `0x4_1D2D5834` |
| **E2** | `0x89BFF0` | 4 B | `22144038 → 22008052` | `0x4_1D2D1FF0` |
| **G2 NOP** | `0x89B068` | 4 B | `7ff00039 → 1f2003d5` | `0x4_1D2D1068` |

> 表中 h1v3 段偏移以 `stage_target_h1v3_pA.py` 的 SEG 列表与 `m7_payload_pA.bin` 为准（脚本内已逐一断言原值）。

---

## 9. 已知限制、风险与免责

1. **本方案为内存补丁**：重启/拔电池即失效，不能"刷一次永久启用"；长期启用需固件级修改（本项目未做，也不建议无恢复手段时进行）。
2. **G2 NOP 是全局改动**：它关闭了 G2 对所有模式/调用的 flags 清理逻辑，**可能影响其它模式的 AF/统计行为**（未全量验证）；建议只在实验机上使用。
3. **P-A 几何**改变 h1v3 描述符数值（4/4/4），与原生 h1v3 模式 SDM23 同值；对画质/输出几何的影响未做全面评估。
4. **稳定性**：实验期间出现过相机重启/黑屏（拔电池恢复）；若你遇到，先拔电池。
5. **兼容性**：仅针对 V2.7/MC8223X 的 app 镜像；其它版本地址/上下文不同，**不要套用**。
6. **无保修/无担保**：本项目为研究用途，风险自负；请确保有第二台可恢复设备或可接受"拔电池回滚"。
7. **合规**：本教程不包含任何固件、密钥或 EEPROM 内容；不得用于绕过法律/保修限制或破解版权保护。

---

## 10. 参考（本仓库）

- 结论链：`analysis/546`（A/B 断点）、`analysis/550`（fill 触发链）、`analysis/552`（G2 数值门与 P-A）、`analysis/553`（打通记录）
- 深挖：`work/s9port/open/deep_fill_trigger.md`、`deep_g2_desc_source.md`、`deep_statpas_cepath.md`、`deep_g2_desc_values.md`、`deep_eep_flag_copy.md`、`deep_30p_pd_source.md`
- 探针/工具：`work/s9port/probe/v722/`（成功判据计数）、`v718`（交付链）、`work/mode7/`（h1v3 payload/stage）
- 图解：`60pPDAF-交接-20261210/图解-30p正常与60p卡点.html`

---
*v1.0 2026-12-11 —— 实验性首次打通记录；后续版本会补充 AF 行为验证与重复性数据。*
