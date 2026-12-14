# mode7 · 354 七件套：SDM10 16:9 h=1（两轮投送）

> 来源报告：`analysis\354-七件套_借空闲id造16比9h1模式.md`
> 真机：DC-S5M2X V2.7，服务模式 `04DA:2370`，EL3 DRAM 补丁（零 NAND 写，拔电池即回原厂）
> 状态：**2026-12-04 真机实测完成**（报告 `analysis\361-1080p60录制成功_七件套与天然开门.md`）
> - round1（241 B / 4 desc）：mailbox `DONE=0x5A5AA5A5 / STATUS=0 / APPLIED=4 / SKIPPED=0`；warm boot 后四段全 == NEW
> - round2（4 B / 1 desc）：`T0[46]=0x0A`；warm boot 后仍 0x0A，四段仍 == NEW
> - 普通模式 FHD 8bit 59.94p / FULL：录制 10+ 秒不报错，文件 **1920×1080**（原厂 1072）、播放左右都全
> - 唯一残留：**取景左半 + 中间水平线**（显示路；录制不受影响）

## 1. 两轮补丁

| 轮 | desc | 件 | file | PA | len | old -> new |
|---:|---:|---|---|---:|---:|---|
| 1 | 0 | SDM10 结构体 16:9 h1v3 | `0x20C3F60` | `0x4_1EAF9F60` | 192 | h1v1 4070 窗口 -> h1v3 1138 窗口 |
| 1 | 1 | map[10] | `0x20BADD2` | `0x4_1EAF0DD2` | 1 | `23` -> `03`（preset25, MDSEL47） |
| 1 | 2 | TG(10,5994) linebase | `0x20BDB4C` | `0x4_1EAF3B4C` | 4 | `40 01 00 00` -> `C8 00 00 00` |
| 1 | 3 | VdOut[10] | `0x20BB438` | `0x4_1EAF1438` | 44 | +0x14 30->232, +0x18 4068->1136, +0x24 30->232 |
| 2 | 4 | T0[46] | `0x209E8C8` | `0x4_1EAD48C8` | 4 | `07 00 00 00` -> `0A 00 00 00` |

- 零改动（原厂已对）：descriptor[slot19] `0x4_1EAFA7A8`（+0x10/+0x18/+0x20 三指针）、bigcfg[slot19] `0x4_0FA6E340`。
- round1 = **241 B / 4 desc**；round2 = **4 B / 1 desc**（desc[4] 的 `src_off` 从 241 重写为 0）。
- 产物在 `round1/`、`round2/`（`patch_payload.bin` / `patch_expect.bin` / `patch_desc.bin`）。

### 校验（`check_split.py`）

```
round1 payload sha256 5abd25ac281662ffe6c0af960dc240507680b21516871a4e5a456f89e90ee6d2
round1 expect  sha256 b47b001511b7390c5a3c79e58ba8fa6ab309284523ecf71ae92101176e94ef2a
round1 desc    sha256 0511d57ea024de37cfa31277ce6aad953acc0e396f84c69a385985de83c16736
round2 payload sha256 075de2b906dbd7066da008cab735bee896370154603579a50122f9b88545bd45
round2 expect  sha256 e8613f5a5bc9f9feeda32a8e7c80b69dd4878e47b6a91723fb15eb84236b6a2b
round2 desc    sha256 ac88292dcdd3a5f0cde76bfa5ae14d5c45e0fcf11f7641eeaad1296e0f449772
```

`expect == 固件静态值`、`new != expect`、`round1||round2 == 245 B/5 desc`、所有 dst 在
`0x4_1CA36000 .. +36,160,000` 窗口内。

## 2. 执行顺序

```powershell
$py = '.venv/Scripts/python.exe'
$w  = 'work\mode7'

# (0) 可选：投前再确认（~75 帧）
& $py $w/recheck_m7.py

# 1) install 604 B（switch 0xFC64 -> 0xFDB5）
& $py $w/install_m7.py

# 2) stage round1（MB.NDESC=4）
& $py work/el3warm/el3warm.py --log $w/round1/stage.log stage --dir $w\round1 --kind patch

# 3) arm -> 用户按一次快门（USB 掉是预期）
& $py $w/arm_m7.py --dir $w\round1

# 4) warm boot 回服务模式（不拔电池）后：
& $py $w/verify_round1.py

# 5) 重装 stub（新会话 SRAM 清空）
& $py $w/install_m7.py
& $py work/el3warm/el3warm.py --log $w/round2/stage.log stage --dir $w\round2 --kind patch
& $py $w/arm_m7.py --dir $w\round2

# 6) 再 warm boot 回服务模式：
& $py $w/verify_round2.py
```

## 3. Preflight 实测（只读，169 个 0x48 帧）

```
anchor 0x08200000 = 0xAA1F03E0      switch = 0xFC64 / 0x97FF
stub 槽 0x0820C300 32 B = 全 0        lastSDM 0x4_0FA66970 = 5
T0[46] = 0x07                        map[10] = 0x23
TG10 linebase = 0x140                TG10 HD/HD2/VD = 616/616/2600
SDM10 = H_win 6084 / H_start 20 / V_start 30 / V_win 4070 /
        H_total 6104 / V_total 4082 / h1 v1 / Hact 6064 / Vact 4040 /
        class 11 / stride 3072
        ptrs +0x08 0x11EAFA7A8, +0x68/+0x70 0x11D3B7EB0
VdOut[10] u32 = A 0 0 17C4 12 1E FE4 0 17D8 1E 1A   (+0x14=30, +0x18=4068, +0x24=30)
descriptor[19] +0x10 0x10FA6E340 / +0x18 0x11EAF3140 / +0x20 0x11EAF3120
bigcfg10 +0x0A = 0x17D8 (6104)      +0x2A = 0x17D8 (6104)
ims type 0x4_172C8C84 = 0x10        shared A+8 gate = 3
SDM18 = 3042/10/26/1718, 3052/1730, h2v2, 3032/1708 (stock)
TG18 0x4_1EAF37D0 = 68026802280a
```

### 与 354 的两处更正

1. **bigcfg10 第二份 H_total 在 `+0x2A`，不是 `+0x2D`**。live 与 346 原文都是 +0x2A=0x17D8；
   +0x2D = 0x0700（落在 `...03 00 07 06` 的 `00 07`）。本补丁 zero-change，不影响写入。
2. **descriptor[slot19] PA = `0x4_1EAFA7A8`**（file 0x20C47A8 + 0x4_1CA36000），
   不是 `0x4_1EAF4BA8`。

另：G1 site `0x4_1D3B1118` 应看 **bytes `80 0c 00 54`**（指令 `0x54000C80`，原厂 b.eq），
不是 u32 `0x800C0054`。

## 4. 判读（投后）

| 现象 | 判读 |
|---|---|
| 取景满 + 录制正常 | 🎉 成功 |
| 取景满 + 录制左半 | 传感器通了、CE 是第二层 -> 查 bigcfg/area/packer |
| 取景半幅 | id 没变或门没开 |
| 花屏 | 窗口还有问题（3:2 vs 16:9、TG、packer） |
| 全黑 | 多次请求 -> CE/几何 -> 状态机 -> 最后才怀疑停流 |

## 5. 边界

- 只写 DRAM/SRAM；不写 NAND、flash、MMIO。全程不写密钥。
- 回滚：拔电池（DRAM 清空）或 warm boot。
- 触发后 USB 掉线是已知形态（345/346）：不要在同一个会话等 DONE，直接 warm boot 读 0x48。

---

## 2026-12-10 追加：devmem3 直写实验与"取景断层"症状（★ 上机前必读）

### 背景
- 串口调试控制台（`04da:2380`，冷启动出现）可经 `devmem3` 直接读写 app DRAM（PA=VA+0x3_00000000）。
- 为在保留控制台的同时使用 h1v3，尝试 **不用 EL3 写桩、直接 devmem3 写五件套**。

### 实测结果（◆）
1. **字段级写入 15 项**（SDM10 V_start/V_win/V_total/v=3/Vact/class、VdOut[10] 三字段、TG linebase、
   T0[46]、map[10]）→ 全部生效、切模式后保留、60p **录制正常**；
2. **整块写 192B/44B**（含运行期易变字节 +0x04..+0x07）→ 录制/其它模式**花屏**，相机随后自重启；
3. **新症状（用户报告）**：h1v3 字段写入后，**取景器图像出现"断层/几张图拼起来"**（录制正常）。
   ⇒ 显示路径与录制路径是**两套配置**；五件套只对齐了录制路径所需的 SDM/VdOut/TG 字段，
   **显示侧 VdOut/缓冲配置未同步** ⇒ 取景分区错乱（历史 361：取景左半；本次：拼接断层）。

### 上机检查清单（以后每次 h1v3 实验必须逐项）
- [ ] **先确认断电回原厂**（电源周期/拔电池）再开始；
- [ ] 写入只用 **字段级**（15 项），**禁止整块覆盖** 192B/44B（会踩运行期字节 → 花屏）；
- [ ] 优先用 **EL3 写桩**（带 `dc civac` 缓存维护）；devmem3 写无缓存维护，仅作临时实验；
- [ ] 写入后切一次视频模式（强制重载表），并**同时检查取景画面**（断层/拼接/左半 都算异常）；
- [ ] 录制 5–10 秒验证：录制画面正常 + 无重启；
- [ ] 实验结束立刻 **电源周期回原厂**（h1v3 为易失 DRAM 补丁）；
- [ ] 若出现取景异常：记录症状（左半/断层/颜色）→ 断电恢复 → 写进本文件与对应 analysis 报告。
