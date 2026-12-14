# ARRI LogC3 安装学习指南（S5M2X / S5M2）

> 对象：`额外学习文档/arrilog-extract/`（S1M2 的两条 208 B Gamma 记录 + CSV）
> 目标：搞清楚“安装 ARRI LogC3”到底有哪几种做法、各自改什么、风险多大、怎么验证。
> 结论先行：**arrilog-extract 不是安装包**，它只是两条从 S1M2 固件切出来的 Gamma 曲线记录。
> 真正“安装”有三条路：**LUT（零风险）／运行期写记录或寄存器（易失）／改 compress_pr 重打 UPD（永久，高风险）**。

---

## 0. 先看懂 arrilog-extract 里有什么

| 文件 | 内容 |
|---|---|
| `LogC3-EI800-DR-Boost-off.bin` | 208 B：12 B 头 + 49×u16 X + 49×u16 Y；S1M2 的 ARRI LogC3 EI800、DR Boost 关 |
| `LogC3-EI800-DR-Boost-on.bin` | 208 B：同结构；DR Boost 开（输入比例放大 1.583×，整体约 +0.66 档） |
| `LogC3-EI800-gamma-knots.csv` | 两条曲线的 49 个节点逐项对照 |
| `README.md` | 来源、偏移、SHA-256、与 ARRI 公式的拟合误差 |

两条记录的 SHA-256：

```
off: 7c0845dd803e58fa83ae8aa15724bb36c0637fdfd2752ff727defbc5d0afc779
on : 6aebc38bd9e0368853cdfc99fc053e90bb71e190df35920f43daff7bf1c5fa85
```

**它们不是 3D LUT，也不是“风格文件”**：只包含“录制 Gamma”的 14 bit→10 bit 曲线，
不包含 ARRI Wide Gamut 色域、不包含 ARRI 709 监看 LUT。把它塞进 V-Log 槽，
文件会变成“LogC3 形状的 Gamma”，但颜色仍是 V-Gamut，黑位仍按松下。
所以“装完就是 ARRI 观感”是错的；要 ARRI 观感，走第 1 条 LUT 路更直接。

---

## 1. 三条“安装”路线总表

| 路线 | 改什么 | 生效 | 可逆 | 风险 | 适合谁 |
|---|---|---|---|---|---|
| **A. LUT（推荐先学）** | SD 卡放 `.cube`，机内 REAL TIME LUT 载入 | 立即 | 删 LUT/换风格即恢复 | **零**（不碰固件） | 所有人；先拿它做参照 |
| **B. 运行期 Gamma 记录 / GMAL** | 服务模式写 DRAM 的 9 条 V-Log 记录，或写 `0x16302400/0x16302480` | 记录需触发重建；GMAL 下一帧 | 断电即恢复 | 中（服务模式；写错可能死机） | 有服务模式、能承担死机的人 |
| **C. 永久改 compress_pr** | 改 `0x1D12A30` 的 1872 B → LZ4 → 重打 UPD → policy=1 → 刷机 | 重启后永久 | 只能再刷回官方包 | **高，可能变砖** | 有编程器/第二台机身的人 |

> 本机当前 **loader1=s3、无软件救援**（AGENTS 红线）。在没有编程器/第二台机身之前，
> **只做 A；B 仅限“已知可拔电池恢复”的短实验；C 不做。**

---

## 2. 路线 A：LUT（零风险，先学这条）

### 2.1 你要装的是哪个文件

**首选：从 S1M2 原生 49 节点记录生成的精确版**（见 543）：

| 文件（`work/arrigap/native/`） | 用途 |
|---|---|
| `S5M2X_VLog_to_S1M2_ARRI_LogC3_DRoff_full_65.cube` | **后期推荐**：65³，DR Boost 关，full range |
| `S5M2X_VLog_to_S1M2_ARRI_LogC3_DRoff_full_33.cube` / `_video_33.cube` | 33³，后期 full/video |
| `sd_card/` | **SD 卡直用包**（17³ cube + README + SHA256SUMS） |
| `S5M2X_VLog_to_S1M2_ARRI_LogC3_DRoff_full_17.cube` / `_video_17.cube` | 机内 REAL TIME LUT（17³） |
| `S5M2X_VLog_to_S1M2_ARRI_LogC3_DRon_full_*.cube` | DR Boost 开（V-Log 899 只到 880.66，不是 928） |
| `S5M2X_VLog_to_S1M2_ARRI_LogC3_DRoff_exact.dctl` / `_DRon_exact.dctl` | 49 节点逐段线性，最精确 |
| `S5M2X_VLog_to_S1M2_ARRI_LogC3_DRoff_full_33_nogamut.cube` | **故意不做色域**，用于对照误差 |

早期 `work/arrigap/` 下的解析版也还能用：

| 文件 | 用途 |
|---|---|
| `VLog_to_ARRI709_FilmA_17.cube` | V-Log → ARRI 709（Film-A look）；机内 17³，直接看 |
| `VLog_to_LogC3_AWG3_full_17.cube` | V-Log → LogC3/AWG3；full range（0–1023） |
| `VLog_to_LogC3_AWG3_video_17.cube` | 同上；video range（64–940） |
| `VLog_to_LogC3_AWG3_full_33.cube` / `_video_33.cube` | 33³，后期 Resolve 用，质量更好 |
| `VLog_to_LogC3_AWG3.dctl` | 后期 DCTL，放在节点链第一个 |

> 原生记录版与解析版在图像上只差 0.2 dE00 左右；原生版的优势是**高光裁切和黑位锚点**
> 与 S1M2 完全一致（95 / 400 / 877 或 928），不是另有一条曲线。

### 2.2 机内步骤（官方 REAL TIME LUT 通道）

1. 把 `.cube` 放到 SD 卡根目录（或相机要求的 LUT 目录；以机身菜单提示为准）。
2. 相机：**Photo Style → REAL TIME LUT → 载入/导入**，选那个 `.cube`。
3. 基础风格必须是 **V-Log**；否则输入不是 V-Log，曲线对不上。
4. 拍 18% 灰卡校准：
   - LogC3 full：灰卡应在 **400** 左右；video：**407** 左右；
   - 黑位：full **95** / video **145**。
5. 如果整体差一个常数：换 full/video 版本，或改 DCTL 的 `INPUT_VIDEO_RANGE`。

### 2.3 这条路的边界

- 它装的是 **LUT**，不是 S1M2 的 208 B Gamma 记录；
- 它不会把 V-Gamut 变成 AWG3 的“原生”色域，只是数学转换；
- 优点：**零固件风险、随时可删、可重复**。想先看“ARRI 观感”就用它。

---

## 3. 路线 B：运行期写 Gamma 记录 / GMAL（易失）

### 3.1 先搞清楚“视频用哪条记录”

S5M2X 固件里有 **9 条内容相同的 V-Log 记录**（记录 109–117），但视频实际走
**gamma set 65 = 记录 k8（117）**，不是 k0（109）。只改 k0 的已知实验**没有任何效果**。

| 记录 | 文件偏移 | 头 | 说明 |
|---|---:|---|---|
| k0（109） | `0x1D12A30` | `31 0E 0A 00 00 00 00 00 2B FF 00 00` | set 26；照片可能用 |
| k7（116） | `0x1D12FE0` | `... 55 FD 00 00` | 视频候选 |
| k8（117） | `0x1D130B0` | `... 55 FD 00 00` | **视频实际用** |

每条 208 B：`+0x0C` 起 49×u16 X，`+0x6E` 起 49×u16 Y。
现成补丁块：`work/arrilogport/patch/block_after_0x1D12A30.bin`（1872 B，
保留 9 条各自 12 B 头，只换 196 B X/Y；与当前 V2.7 `compress_pr_app.bin`
`0x1D12A30` 的 before 块逐字节一致，已复核）。

### 3.2 路线 B1：写 9 条记录（需要 36 位地址）

- 目标 PA：记录 117 的 Y 段在 `0x4_1E749...`；服务模式 `0x9C` 的地址字段只有 32 位，够不到。
- 可行路径 = 外部团队验证过的 **EL3 stub**：
  1. `0x9C` 把一小段 stub 写进 EL3/ISP SRAM `0x0820C140`；
  2. 把 `0x0820CC2C` 处的 BL 改指向 stub；
  3. stub 把 4 KiB 缓冲 `0x08401000` 里的镜像按校验和写入目标 PA；
  4. `0x9C` 只写 stub 半字、BL 低半字、mailbox 和缓冲。
- 写完**不会立即生效**：记录只在 `cam_menu` 重建曲线槽时被读取。触发候选：
  切一次 Photo Style 再切回来、Playback 往返、改录制质量。
- 外部团队在 2.7 机身上跑通过 stage 3p；**stage 3v 的 gamma 记录版是
  “prepared, not run”**——也就是说这条路“机制通过”，但“记录版”没有实证。
- 风险：写错 stub/地址会死机；断电可恢复（不写 flash），但本机无软件救援，
  不建议在没把握时做。

### 3.3 路线 B2：写 GMAL 寄存器（32 位地址，最简单）

反汇编确认（◆）Gamma 表写在这些寄存器：

| 寄存器 | 32 位地址 | 长度 | 写入函数（file） |
|---|---|---:|---|
| `GMAL` X | `0x16302400` | 98 B（49×u16） | `0x10A6F90` |
| `GMAL` Y | `0x16302480` | 98 B | `0x10A7120` |
| `GMCTL` | `0x16302220` | 4 B | `0x10A6EA0` |

- 当前 `GMCTL=0xD1`（en=1, field=13, Yb 独立=0），且 `eep_fix+0x144AC=32`
  ⇒ Yb 跟随 GMAL，**只写 GMAL 就够**。
- 用 `0x9C` 逐半字写 98+98 字节即可，**不需要 EL3、不需要 36 位**。
- 生效：**下一帧**（硬件直接读），但换 ISO/风格/录制质量会触发 gamma setter，
  **立刻被覆盖**。拍一张测试照够用，不适合长时间拍摄。
- 风险：`0x9C` 能否写 `0x16xxxxxx` 这段 MMIO **未验证**；写错地址可能死机，
  但断电即恢复（不写 flash）。

### 3.4 路线 B 的验证

1. 先只读 `0x16302220`（GMCTL）确认 `0xD1`；读 `0x16302400/0x16302480`，
   与固件里 V-Log 记录的 X/Y 对比——若一致，说明“硬件表 = 记录内容”。
2. 写完后拍 10-bit V-Log 照片/视频，按第 5 节判据看曲线。
3. 断电重启，确认恢复原样。

---

## 4. 路线 C：永久改 compress_pr（高风险，不建议现在做）

### 4.1 改哪里

| 位置 | 文件偏移 | 长度 | 内容 |
|---|---|---:|---|
| 记录 109–117 的 9 个块 | `0x1D12A30` | 0x750（1872 B） | 9 条 V-Log 记录；保留每条 12 B 头，换 `+0x0C…+0xCF` |
| 单条版（只 k0，视频无效） | X `0x1D12A3C` / Y `0x1D12A9E` | 各 98 B | 只改 set 26，**不要只改这个** |
| 单条版（k8，视频在用） | X `0x1D130BC` / Y `0x1D1311E` | 各 98 B | 至少改 k8，或整块 9 条 |

### 4.2 步骤

1. 用 `work/arrilogport/patch/block_after_0x1D12A30.bin` 覆盖 `compress_pr_app.bin`
   的 `0x1D12A30`（1872 B；当前 V2.7 的 before 块已逐字节匹配）。
2. `compress_pr` 是 raw LZ4 block；改完要 **LZ4HC 重压、补 `0xFF` 到 16 MiB**
   （报告 141 已验证可逐字节复现）。
3. **重打 UPD**：TOC 的 SHA-256、CRC32、5 轮 AES（工具链 `work/upd_tools/`）。
4. **`eep_fix` 的 unsigned-policy 必须是 1**（`eep_fix+0x1801A`；报告 63 已验证）。
5. 走 SD 菜单刷入；USB 拔掉、版本递增。

### 4.3 为什么现在不建议做

- 改 `compress_pr` 一个字节错就会导致应用校验失败；写坏 `program` 就没有回滚；
- 本机 loader1=s3，组合键 PLAY+半快门 = 黑屏陷阱，软件救援判死；
- 没有编程器/第二台机身时，这是**单程票**。

> 如果只是想在机内看 ARRI 观感，走路线 A 的 `.cube`；
> 如果要做“原生 LogC3 录制 Gamma”的长期实验，等有第二台机身/编程器再走 C。

---

## 5. 三条路共用的验证判据

### 5.1 曲线形状

- 同场景、同曝光、V-Log 10-bit，拍 18% 灰卡 + 高光渐变；
- 按 LogC3 解码后，灰卡应在 **400（full）/407（video）** 左右；
- 黑位 **95（full）/145（video）**；
- 与“V-Log 原样 + 后期 LogC3 转换”对比，节点差应在一个小常数内。

### 5.2 区分“没生效”的三种情况

| 现象 | 可能原因 |
|---|---|
| 画面完全没变 | 只改了 k0（set 26），视频用 k8；或记录没触发重建 |
| 变了又变回去 | GMAL 被 gamma setter 覆盖；或换风格/ISO 触发重算 |
| 画面异常/死机 | 地址写错（尤其 36 位 PA / MMIO）；立刻断电 |

### 5.3 回滚

| 路线 | 回滚 |
|---|---|
| A. LUT | 删 LUT / 换回原 Photo Style；零残留 |
| B. 记录/GMAL | 断电重启；记录版可重新写回原 9 条（`block_before_0x1D12A30.bin`） |
| C. 永久 | 再刷官方 V2.7 整包；若写坏 program/compress_pr，只能编程器/第二台 |

---

## 6. 学习顺序建议

1. **先做 A**：把 `work/arrigap/native/S5M2X_VLog_to_S1M2_ARRI_LogC3_DRoff_full_17.cube`
   放 SD 卡，机内 REAL TIME LUT 载入；想要“ARRI 709 观感”也可以用
   `VLog_to_ARRI709_FilmA_17.cube`。拍灰卡看 400/407。这一步零风险，先建立参照。
2. **再读 B2**：理解 `GMAL 0x16302400/0x16302480` 与 Gamma 记录 `+0x0C/+0x6E` 的对应关系；
   如果以后有服务模式窗口，先做“只读比对”，再考虑写。
3. **C 只做纸面**：把 `block_after_0x1D12A30.bin`、LZ4 重压、UPD 重打、policy=1
   的流程走通（离线），等有第二台机身再上机。

---

## 7. 关键文件索引

| 内容 | 位置 |
|---|---|
| 208 B 记录与 CSV | `额外学习文档/arrilog-extract/`（与 `work/arrilog/arrilog-extract/` 相同） |
| 9 条记录补丁块 | `work/arrilogport/patch/block_after_0x1D12A30.bin`（1872 B） |
| 原始 9 条块（回滚/校验） | `work/arrilogport/patch/block_before_0x1D12A30.bin` |
| 单条 208 B | `work/arrilogport/patch/vlog_record_arrilog_off.bin` / `_on.bin` |
| LUT/DCTL | `work/arrigap/` |
| **原生记录版 LUT/DCTL/CSV** | `work/arrigap/native/`（65³/33³/17³ `.cube`、exact DCTL、49 节点 CSV） |
| 可行性报告 | `analysis/164-ARRI-LogC3移植可行性.md` |
| LUT 与原生差异 | `analysis/176-外部LUT与原生ARRI差异分析.md` |
| **原生曲线/标定/色域/付费边界** | `analysis/543-ARRI-LogC3原生曲线与标定-20261210.md` |
| 固件格式/UPD | `analysis/141`、`work/upd_tools/` |

> 本指南是学习/离线文档，不包含任何相机写操作；上机前先读
> `HANDOVER/真机测试标准流程-SOP.md` 与 AGENTS 的红线。
