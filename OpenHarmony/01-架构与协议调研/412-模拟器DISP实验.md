# 412 · 模拟器 DISP 实验：宿主能否喂屏、预览缓冲右半是否为零

> 对象：`<server>` 上的 s5m2 模拟器（QEMU 9.2.4，机器模型 `s5m2`，V3.7 固件，`--camera-ui`）｜2026-12-05｜只碰模拟器；未连真机、未改现有文件（新文件 `~/oh-emu/disp/`）、未上传。
> 证据：◆ 实测/直证｜◇ 强推断｜○ 未验证。合规：无密钥、序列号、公网 IP、口令。

## 〇、结论（先看 5 条）

1. ◆ **DISP ch1 主输入只在播放模式被配置**。直播待机 `+0x208/+0x210/+0x230` 全 0、`LTRG=2`；进播放后 `LISIZE=0x028003C0`（960×640）、`Y=0x4_57C52080`、`C=0x4_57D42080`、pitch `0x600`、`KICK=1`、`LTRG=1`。
2. ★ **H3＝未定**（模拟器不具备判定条件）：MONI 只有 4 组配置寄存器、无 DMA；TDNR 要外部 `.yc` 帧才回放；`--preview-rgb` 是 QEMU 侧合成底图，不写 guest 缓冲。⇒ 直播的"真实预览缓冲"不存在，没有右半可查。唯一被 DISP 扫描的播放缓冲**右半 100% 非零**；若把 H3 套到它，判"不成立"。
3. ◆ **宿主能改 DISP 内容**：往播放缓冲左半写 `Y=0xEB/C=0x80`，屏幕左半 301,215 像素变化、右半 0 像素变化；回滚后与基线逐像素相同（0 差异）。
4. ◆ **宿主能让 DISP 指向私有缓冲**：把 8 色彩条写到 `0x414000000/0x414100000`，改 `+0x210/+0x230` 后整屏彩条；直播模式强制全套 DISP 寄存器也能显示，RTOS OSD 原样叠在上层，5 s 内寄存器未被改写。
5. **P1＝可行（模拟器端到端已证），真机还差两件**：① Linux 侧访存 `0x16480000`（本轮 guest 未跑通，§6）；② 停 MONI 对同一 PA 的覆盖，或让 DISP 只指向私有 PA。410 的三项实证仍成立。

## 一、环境、命令与判据

启动（新 QMP + gdb 口，DISP 模型由 `--camera-ui` 自动置 `S5M2_DISP=1`）：

```sh
cd ~/s5m2-emulator && S5M2_DISP_TRACE=1 nohup ./emulator/run.sh --camera-ui \
  --qemu-args -qmp unix:/tmp/s5m2-disp.qmp,server=on,wait=off -s > ~/oh-emu/disp/console.log 2>&1 &
```

观测工具（新建；读走 QMP `pmemsave`，写走 gdb RSP 的 `Qqemu.PhyMemMode:1` 物理模式）：

```sh
python3 qmp.py /tmp/s5m2-disp.qmp regs|dump|screen
python3 rsp.py read 0x16484210 16
python3 exp34.py left|restore|bars|setregs|livedisp|liverestore
```

判据（动手前定）：① `+0x210/+0x230` 拼出的 PA 非零且在 `0x403700000..0x4FF900000` ⇒ 拿到缓冲；② 右半非零 >0 ⇒ H3 不成立，=0 且左半 >0 ⇒ 成立，全 0 ⇒ 不是当前帧；③ 写图后截图变化 ⇒ 宿主可改 DISP 内容。

## 二、实验 1：DISP 输入地址与格式（◆）

直播待机（OSD 页 `0x1001`、app 态 `0x5ac`）与播放（OSD 页 `0x3001`）对读：

| 偏移 | 名称 | 直播待机 | 播放 | 解释 |
|---|---|---|---|---|
| `+0x100` | LTRG | `0x2` | `0x1` | 模型只有 `(LTRG&3)==1` 才走主输入 |
| `+0x200/+0x204` | LIDT | 0/0 | 0/0 | 输入格式，不是描述符（410 已更正） |
| `+0x208` | LISIZE | 0 | `0x028003C0` | 高 16=640，低 16=960 |
| `+0x210/+0x214` | Y 地址 | 0/0 | `0x57C52080`/`4` | 拼成 `0x4_57C52080` |
| `+0x230/+0x234` | C 地址 | 0/0 | `0x57D42080`/`4` | 拼成 `0x4_57D42080` |
| `+0x250/+0x254` | Y/C pitch | 0/0 | `0x600`/`0x600` | 每行 1536 B |
| `+0x274` | HSTART | 0 | 0 | 源窗口起点 |
| `+0x2C0` | THSIZE | 0 | `0x028003C0` | 面板 960×640 |
| `+0x1224` | KICK | 1 | 1 | — |

- ◆ **直播下主输入未配置**：`LISIZE/地址/pitch/THSIZE` 全 0，`LTRG=2`，模型不叠加 DISP 画面。直播画面由 QEMU 侧 `--preview-rgb` 底图 + guest OSD 平面合成，与 DISP 主输入无关——这解释了为什么模拟器取景必须外挂固定 RGB。
- ◆ **播放下配置完整**：`+0x210/+0x230` 指向真实缓冲，Y/C 相差 `0xF0000`（=640×1536），两平面相邻。410 在真机直播读到 960×540（16:9）；模拟器播放是 3:2 照片，故 640，不矛盾。
- ◇ **模式切换改 LTRG**：播放→直播后地址/LISIZE/pitch 仍保留，但 `LTRG` 写回 2。RTOS 切模式时至少重写 LTRG；地址会不会一起重写取决于下一次显示 apply（真机上正是 P1 的风险）。

## 三、实验 2：H3 判定（最重要）

取实验 1 的 PA 按平面 dump（单平面 640×1536=983,040 B，Y+C 合计 1,966,080 B，超过任务要求的 1,228,800 B；另 dump 的 1,228,800 B 连续窗口切在 Y/C 交界，不能按行分析）：

```sh
python3 qmp.py /tmp/s5m2-disp.qmp dump 0x457c52080 983040 y.bin
python3 qmp.py /tmp/s5m2-disp.qmp dump 0x457d42080 983040 c.bin
```

| 缓冲 | 字节 | 非零 | 比例 | SHA-256 前 16 |
|---|---:|---:|---:|---|
| Y | 983,040 | 614,400 | 62.5% | `4cc05052d233d4ec` |
| C | 983,040 | 614,400 | 62.5% | `36e595ca5ff14faf` |

按 1536 B/行、640 行切：

- 每行**恰好 960 个非零字节**；列 `0..959` 有值、`960..1535` 全零（640×576=368,640 B 填充）。
- **左半 480 列 = 307,200 非零；右半 480 列 = 307,200 非零；两半都是 100%**。
- 若按 1920 B/行硬切得左 65%/右 60%，是行跨平面的假象；**实际行宽 1536**。

**判定：**

- **直播预览：未定。** 模拟器没有写侧：`s5m2.sensor-moni` 只是 4×0x100 配置寄存器（无 DMA）；TDNR 只有喂入 `S5M2_TDNR_FRAMES` 才 `memcpy` 像素；`--preview-rgb` 只填 `fb->preview`，不写 guest PA。直播下 DISP 又未配置，故不存在"当前预览缓冲"。
- **唯一的 DISP 帧（播放）：H3 不成立。** 右半 100% 非零，不是"写侧只写半幅"。
- **显示侧：没有半窗口。** §4 写左半只改左半、§5 私有缓冲整幅显示，证明模型按 960 列 1:1 扫描。
- 该模型是 QEMU 重实现，项目能力矩阵写明"模拟器不复现取景左半（没有 LV 源窗口模型）"；本判定只否定"模拟器里存在半幅写侧"，**不能外推真机**。真机 H3 仍靠 EL3 读桩在直播运行时抓 `+0x210` 后 dump。

## 四、实验 3：改播放缓冲左半（◆）

备份即 `y.bin/c.bin`。写 `Y=0xEB`、`C=0x80`（前 480 列，640 行），重截图：

```sh
python3 exp34.py left
python3 qmp.py /tmp/s5m2-disp.qmp cont   # gdb 断开后 QEMU 会暂停，必须 cont
python3 qmp.py /tmp/s5m2-disp.qmp screen exp3-left.ppm
```

像素差（阈值 8）：

```text
changed 301215 | left 301215 | right 0
left mean [232.4,233.1,232.4] | right mean [56.1,105.2,113.8]
```

左半变浅灰、右半仍是山体，边界正好 x=480；被 OSD 盖住的像素不计，故 301,215 < 480×640。回滚：

```sh
python3 exp34.py restore && python3 qmp.py /tmp/s5m2-disp.qmp cont
```

回滚后与基线 `playback.ppm` 逐像素差 **0**。⇒ **宿主可以直接改 DISP 正在扫描的缓冲，改动即时上屏；回滚可完全复原。**

## 五、实验 4：改 `+0x210/+0x230` 指向私有缓冲（◆）

1. 在连续 RAM 零区 `0x414000000`（写前 1,966,080 B 仅 4,080 B 非零，是自测残留）写 960×640 的 8 色彩条 + 左上白块 + 右下黑块，Y 在 `0x414000000`、C 在 `0x414100000`。
2. 备份 `+0x210=0x57C52080`、`+0x230=0x57D42080`，只改低 32 位：

```sh
python3 exp34.py bars 0x414000000
python3 exp34.py setregs 0x14000000 0x14100000
python3 qmp.py /tmp/s5m2-disp.qmp cont
```

3. 截图采样与目标色一致：`(224,224,224) (222,221,53) (48,214,214) (49,215,53) (216,53,219) (214,54,54) (47,50,215) (39,39,39)`，白块 235、黑块 16。整屏被私有缓冲替换，播放 OSD 仍在上层。

**直播模式再验一次**：回直播（页 `0x1001`）后 `LTRG` 已是 2，用 `livedisp` 写全套 `LTRG=1/LIDT=0/LISIZE=960×640/Y,C=私有/pitch=0x600/KICK=1`，截图出现同样的彩条，实时 OSD 原样叠加；等 5 s 再读寄存器不变、再截图与首张**0 像素差**。回滚 `liverestore` 后回到黑底直播 UI。

- 首次 C 地址误写为 `0x415000000`（缓冲在 `0x414100000`）时整屏变绿，反证重定向已生效；改正后彩条正确。
- ⇒ **寄存器指向我们的 PA，DISP 就扫我们的帧；OSD 独立叠加；直播下 5 s 内 RTOS 未重写寄存器**（◇ 切模式可能会）。

## 六、guest 侧 MMIO 访存：未跑通（○）

P1 真正要的是"Linux 用户态访问 `0x16480000`"，不是宿主 gdb。`init=/bin/sh` + `S5M2_DISP=1` 启动后：

```text
crw-r--r-- 1 0 0 1, 12 /dev/exmem
crw-r----- 1 0 3 1,  1 /dev/mem
chmod: command not found
sh: /tmp/m: Permission denied
```

- rfs1 无 `devmem2/busybox/dd/od/chmod`；rfs2 未找到 `/bin/chmod`。
- 交叉编译 4,608 B aarch64 测试程序（`mmap` 后用 `/dev/mem` 和 `/dev/exmem` 的 `offset=0x16484000`，读写 `+0x210`），用 `printf` 分 29 行经串口写进 `/tmp`（tmpfs），但无法置 +x，执行被拒。
- 结论：**guest 侧 MMIO 可达性本轮未验证**（缺工具，不是失败）。下一步：做带该静态程序的 initramfs/rootfs（需 mksquashfs 或内核 initramfs 支持），或在真机用 385 的 EL3 读桩。

## 七、P1 可行性结论

**可行（模拟器端到端已证）：** 只要宿主/上层能写 PA 与 MMIO，就能把一帧 Y/C 交给 DISP ch1 上屏，OSD 共存、可回滚。规格：Y/C 两个 64 位 PA、`LISIZE`、pitch、`HSTART`、`LTRG=1`、`KICK`；格式由 `LIDT` 决定（本模型只收 `LIDT=0` 的 8-bit Y + 交织 4:2:2）。

**真机还差：**

1. **Linux 访存**：guest 能否 mmap `0x16480000`（NoC/防火墙）。410 实证：`Set_Addr`（app `0x105D250`）两条 `str` 写 `+0x210/+0x230`（◆）；`pvc_mem_open`=`O_RDWR`、`pvc_mmap`=`PROT_READ|WRITE`，`mmap_exmem()` 按 `vm_pgoff` 重映射 PA 且 `CONFIG_STRICT_DEVMEM` 未置（◆）；若被拦，用 EL3 写桩/SMC `0x8200C001`（`0x820BDBC` 做 `*x1=(*x1&~x4)|(x2&x4)`，无范围检查，◆）作后手。
2. **MONI 覆盖**：真机预览缓冲由 `MONI+0x50` 逐帧写，Linux 写同一 PA 会被覆盖（385/386 ◆）。必须停 MONI 或改 `+0x210/+0x230` 指向私有 PA（§5 已证后者在模型里有效）。
3. **格式/几何**：`LIDT` 位域未解（○），4:2:2/pitch 要按真机现值抄；OSD 平面会盖上面；EVF 通道未验（○）；切模式可能重写地址（◇）。

## 八、未成功 / 未验证 / 下一步

- 直播 DISP 主输入在模拟器里从不配置 ⇒ 拿不到"预览缓冲真实 PA"；要拿只能上真机（385 的 EL3 读桩）或给模拟器补 MONI DMA 模型。
- guest 侧 MMIO 未验证（§6）。
- 真机 H3 判据不变：直播运行时读 `+0x210/+0x230`，dump 后按 DISP pitch 切左右半；右半全零 ⇒ H3 成立；两半有值 ⇒ 显示侧只取半窗口。
- 证据：服务器 `~/oh-emu/disp/{standby-live,playback,exp3-left,exp3-restored,exp4-bars3,exp4-live,exp4-live-5s,live-restored}.ppm`、`stats.json`、`guestmmio6.log`；本地 `<workdir>\work\disp412\*.png`。`.bin` 已删，目录约 36 MB（<200 MB），QEMU 已停。

## 九、合规

无密钥、指纹、序列号、公网 IP、口令、SSH 实参；未连真机、未改服务器现有文件、未上传。服务器一律写 `<server>`。
