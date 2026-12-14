# 453 — 如果能接 UART，哪些事变可行？（对开机动画目标的实际价值）

> 日期：2026-12-07　｜　性质：静态证据核对 + 目标匹配
> 起因：用户问"如果能接 UART 是不是可行了"
> 口径：◆ = 报告实证；◇ = 推断；○ = 未验证

---

## ⓘ 一句话结论

**接 UART 能解锁的是"调试与救援"，不是"开机动画渲染"。** 它能让 U-Boot CLI、Linux root shell、boot 过程可视化变成现实（这些现在都是 C 级"需硬件"），但**开机动画出不来画面**的根因是 OH 图形栈的显示 HDI 没就绪（`HdfDrmPanelEntryInit manager is null`）+ 硬件只有 2D GPU——跟有没有串口无关。

不过 UART 有一个**间接但重要的价值**：它能让你**直接看到 U-Boot 命令行**，从而在 U-Boot 里手动验证 `mmc dev 0` / `fatload` / `booti` 是否真能工作——**这是 S0（SD 启动链）验证的最后一块拼图**，不用写 NAND 就能验证 min2 补丁的核心假设。

---

## ① UART7 的硬约束（◆，439 报告 §C 级）

| 项 | 事实 |
|---|---|
| 端口 | UART7 `0xE700070`，115200，1.8 V，需 pinmux |
| 当前状态 | **无焊盘、无 pinmux、TSK1119 console 未绑** |
| 只接 RX 的效果 | 只能看 **U-Boot 横幅**（启动日志），**没有 CLI** |
| 为什么没 CLI | `bootdelay=-2`（U-Boot 编译期回退常量 `0xDABC` 的 `mov w2,#-2`，PAT-0038）——没有按键窗口 |
| 结论级别 | **C 级（需硬件/写 NAND，单机不建议）** |

⇒ 关键：**接 UART ≠ 自动有 shell**。当前 `bootdelay=-2` 意味着 U-Boot 根本不等按键，串口只有输出没有输入。要拿到 CLI，必须**先把 PAT-0038 的 `0xDABC` 改成 `mov w2,#3`**（bootdelay=3 秒），那是一次 L2 写 NAND。

**例外**：如果同时改了 PAT-0040（mmc 节点 okay）+ PAT-0038（bootdelay=3），就有 3 秒窗口手动敲 `mmc dev 0` 等命令——但那已经是写 NAND 之后的事了。

### 1.1 Linux 侧的 root shell（PAT-0041）

- DTB `usio_uart@e700070` 的 `status` 在 `devicetree.dtb 0x2920`，`disabled\0` → `okay\0\0\0\0` + `index=<1>`（尾部 232 B 余量）；
- **模拟器端到端验过**：`ttyUSI1` 注册、finit fork `sh`、`id`=uid 0（R177 §⑤）；
- 真机前提：UART 物理可达 + 写 program#4 DTB（L2）。

⇒ 真接上 UART 后，这条能给你一个 **Linux root shell**——对调试极有价值，但仍然要先写一次 NAND（DTB）。

---

## ② 对四个目标的影响（逐条判断）

| 目标 | 接 UART 后 | 是否需要写 NAND | 判断 |
|---|---|---|---|
| **S0：SD 启动链验证**（kernel/DTB 从 SD 起来） | ✅ **大幅改善**：能看到 U-Boot 命令行，手动敲 `mmc dev 0`/`fatload`/`booti`，直接验证 min2 的核心假设 | ⚠️ 若只验证不持久化，仍需 DRAM 投桩改 FDT + bootdelay（Z 路，零 NAND）；若持久化，要写 program#2 | **UART 最有价值的地方** |
| **S1：OH 开机动画出画面** | ❌ **无帮助**：根因是 OH 的 HDI/DISP 驱动没就绪 + 只有 2D GPU，串口改变不了渲染 | — | 跟 UART 无关 |
| **进入命令行（用户新验收线）** | ✅ **可行**：PAT-0038 开 bootdelay + PAT-0041 开 ttyUSI1，都能拿到 shell | ✅ 需要（两处 L2） | 但"进命令行"本身在 virt 上已经能实现（串口 ttyAMA0） |
| **救砖能力** | 🟡 **边缘改善**：能看到 U-Boot 横幅判断死在哪一级，但盲刷通道本身不依赖 UART | 否 | 辅助诊断，不是必需 |

---

## ③ 关键洞察：UART 帮的是"验证"，不是"渲染"

用户这一路的真实目标是"**能看到开机动画**"。这个目标的瓶颈链条是：

```
bootanimation 进程活着 ✅（452：238 秒，打开动画资源目录）
        ↓
RenderService 就绪 ✅（bootevent.renderservice.ready）
        ↓
composer_host 合成 ❌（反复 exit 255）
        ↓
DISP/HDI 输出 ❌（HdfDrmPanelEntryInit manager is null）
        ↓
屏幕出像素 ❌
```

**UART 能做的是把这条链每一步的日志实时打出来**——如果你接上 UART + 开了 ttyUSI1，就能看到 composer 为什么 exit 255、HDI 为什么 init 失败。**它是诊断工具，不是修复工具**。

⇒ 所以接 UART 的正确用法：**先诊断 composer/HDI 的死因，再决定修不修**。这比我们 A1 那四轮 hilog 盲目试错靠谱得多——UART 是可靠的输出通道，不像 hilog 那样被 socket 和 /dev/console 坑。

---

## ④ 但对你现在的目标，更快的路

你刚说"开机动画以后进入命令行也行"——**这个验收线在 virt 路线上已经能实现**：

- virt 的 `-serial mon:stdio` 就是串口控制台，OH 启动日志全在上面（`oh-boot.log` 1.5 MB）；
- 有 `hdcd:5555` 端口转发，能连 hdc shell（README 说"用 launcher 进程 + hdcd:5555 判启动成功"）；
- 所以"动画 + 命令行"在 **virt 上不需要 UART**，也不需要写 NAND。

**唯一没解决的是"画面"**——而画面问题跟 UART 无关，跟显示后端/HDI 有关。

---

## ⑤ 结论表

| 结论 | 等级 |
|---|---|
| UART7 无焊盘/无 pinmux/TSK1119 未绑，只接 RX 只有 U-Boot 横幅无 CLI | ◆ 439 §C |
| `bootdelay=-2` 是 CLI 缺失的直接原因，要改 PAT-0038 `0xDABC` 才有窗口 | ◆ 交付包 PAT-0038 |
| Linux root shell（PAT-0041 ttyUSI1）模拟器端到端验过，真机需写 DTB L2 | ◆ R177 + 交付包 |
| 接 UART 对 S0（SD 启动链验证）价值最大：能手动敲 mmc/fatload/booti | ◇ |
| 接 UART 对开机动画出画面无帮助：根因在 HDI/DISP + 2D GPU | ◇（基于 451/452） |
| UART 的正确用法是诊断 composer/HDI 死因，不是修复 | ◇ |
| "动画+命令行"验收线在 virt 上已可达成（串口 + hdc），不需要 UART | ◆ |

---

## ⑥ 建议

1. **如果目标只是"动画 + 命令行"的展示**：走 virt 路线，不接 UART，但**画面仍要先解决**——这是唯一剩下的卡点；
2. **如果目标是真机 SD 启动（S0）**：UART 非常值得接，它能让你在 U-Boot 里手动验证 SD 读 kernel/DTB，避免写 NAND 赌运气；
3. **如果目标是修好开机动画**：UART 接上后第一件事是看 composer/HDI 的日志死因——这比 hilog 取证靠谱。

---

*453 完。一句话：UART 是诊断与验证的利器，能解锁 U-Boot CLI 和 Linux root shell，但治不了"画面出不来"——那是 HDI/DISP 的问题。对 SD 启动验证价值最大，对开机动画本身无直接帮助。*
