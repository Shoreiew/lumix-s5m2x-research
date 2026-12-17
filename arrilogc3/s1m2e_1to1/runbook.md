# S5M2X V2.7 · ARRI LogC3（S1M2E 原生 1:1）· RAM-only 上机 Runbook

> 适用：LUMIX DC-S5M2X V2.7，**USB-C 控制台模式 04da:2380**（root shell `/dev/cu.usbmodem*`）。
> ⚠ 红线：只写 RAM；**禁止写 NAND**（`/dev/nvmd0`、`/dev/mtd*`、`/dev/mtdblock*`）；不碰 loader1 / program#0 / compress_pr / 内核；不 PLAY+半快门；不刷机。**回滚 = 断电/重启**。
> 不要用服务模式 04da:2370（没有这个串口）。当前脚本按西语/英语标题自动识别；其它 locale 未适配。

## 0. 数据（先重建一次）

```bash
cd arrilogc3/s1m2e_1to1
python3 prepare_data.py
```
期望 5 个 `OK …` 与 `ALL OK`。`.bin` 由 `data/*.csv` 重建（见 `README.md`）。

## 1. 只读预检

```bash
python3 apply_camera.py --probe
```
必须看到 `PROBE OK`：
- pred `0x41CB45400=0x11CFA8D10`、`0x41CB45408=0x11CFA8AE0`
- title insn `0x39787000F947B681`
- title 串识别（西语 `0x4239F4C98` / 英语 `0x423A11688`）= `Like2100(HLG)`
- T1/T2 原 codes（T1: 15=0x0a,16=0x23,17=0x0c,18=0x22,19=0x24,22=0x27,23=0x28,24=0x29,28=0x2d；T2: 15=0x0a,16=0x0c,17=0x22）
- rec27/28 原厂 sha16 `fda6ed98c15188a2`、CC10 `e828e570d5cadee1`、TDL head/tail

**任何一项 BAD → 立刻停手，不写。** 相机若残留上次补丁，先断电重启回原厂再 probe。

## 2. Stage A — UI 20 项

```bash
python3 apply_camera.py --apply-ui
```
期望 `STAGE A READBACK PASS`。屏幕确认 Photo Style 20 项：
`MY4 → MY3 → MY2 → MY1 → ARRI LogC3`（从 Standard 左移 5 次）。
菜单错乱/黑屏→立即断电。

## 3. Stage B — 数据层

```bash
python3 apply_camera.py --apply-data
```
期望 `STAGE B READBACK PASS`（约 2–5 分钟；含 rec27/28 全 208B、CC10 全 1060B、TDL 对齐采样 7/7）。
- 写：rec27/rec28（set54 variantC）、CC record10 overlay、TDL id9 原生表（58960 B 对齐合并包）。
- **不要改** rec0/1/103/104，也不要重复运行 apply-data（预检会拒）。
- 中途失败（串口掉线等）→ 断电重启回原厂后重来。该场景在 QEMU 与真机都出现过一次串口 EAGAIN，现已修 write-all。

## 4. 选择（E0C 辅助）

另开终端保持：
```bash
python3 apply_camera.py --arm-select
```
相机：进入 Photo Style，Standard 左移 5 次 → 停在 **ARRI LogC3** 上（先别按 SET），等终端出现
`wrote E0C=0x0c`（约 2 s）→ **按 SET** → 退出菜单回实时。

- 不写 E0C 直接 SET 会回 STD（t143）。
- 成功后读回应为 `E0C=0x0c, E1A=0x10, E17=0x0c, E4FF=0x00`（`python3 apply_camera.py --verify` 或 devmem3 读）。
- 图标仍显示 **HLG 2100**（复用旧 Like2100(HLG) 槽的标签；已知 UI 边界，不是没选上）。

## 5. 验收 / 拍照

- 只能靠**拍照/录像输出**验收色彩；LCD 预览直通，不能用于判 LogC3。
- 同曝光对照（**M 档关 Auto ISO**，所有参数一致、最好三脚架）：
  - 已记录（2026-12-17 13:23，ISO400、1/250、f1.8、WB=1）：Standard→ARRI，
    meanY 39.8→83.4；p5 3.0→48.1；相对反差 2.05→0.64；chroma 8.9→4.8；无 255 裁剪 → 符合 LogC3 log 观感。
  - **无 S1M2E 实拍参照**，所以目前只能说“参数/表级 + 仿真 + 本机 log 响应已验”，不能说“与 S1M2E 成品逐像素 1:1”。
  - 以前两轮（09:29/09:42）因自动曝光/ISO 不同（+1EV/+2EV）不用于定量结论（`arrilogc3/666` §0.1）。

## 6. 回滚

**断电/重启**即可。不要写 NAND。Preflight 的原始值与阶段 A 读回已录在 `apply_camera.py` / `666`。

## 7. 常见问题

- **图标为何还是 HLG 2100？** 我们复用的是隐藏 `code12=Like2100(HLG)` 槽；标题串已改成 ARRI LogC3，但图标/文字来源未定位（t127/t129 对 abbrev 表无效，37复核 PS-0060）。不影响数据。
- **为什么改 set54 的 rec27/28，而不改 rec0/1？** rdwatch 验证：ARRI 高亮时只读 set54；rec27/28 指针全 app 各只被 set54 引用一次；其它 14 个内置项 + MY1–4 不用 set54（t152/t153/t155）。改 rec103/104 会误伤多个风格。
- **为什么 Y+95？** S5M2X compact10 分支 `+0x13E4=0`（无 95 分支）；variantC 用 Y+95 与官方 `rec89+black95` 输出逐值等价（16384 输入穷举 maxdiff 0）。
