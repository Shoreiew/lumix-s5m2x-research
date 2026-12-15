# 642 · S1M2E 整机：模型 doorbell 桥分析 + RTOS 活跃态确认

2026-12-14 · 续 [641](641-S1M2E整机-模型env支持S1M2E基址并重建-20261214.md)。模型源码阅读 + QMP。未连接相机、未写固件/NAND。

**一句话结论。** 模型的 S5M2X doorbell 桥（写 `0xD154024` bit0 → 触发 SPI + 清等待标志 `0x117D26A98`）读源码后确认：**清标志分支实际是死代码**——`0x117D26A98` 低于 `S5M2_RAM_BASE = 0x403700000`，范围检查永远失败，所以基线也从未清过它 ⇒ **它不是基线到首屏的关键**。S1M2E 侧 RTOS 三核都在跑（cpu1 `0x10F9FB040`，cpu2/3 `0x11E04F208`，`X1=0x1189FBA24`），卡点更可能在 **Linux 侧 finit 服务启动**。

---

## 1. 模型 doorbell 桥（源码直读，◆）

```c
if (off == S5M2_DOORBELL_OFF && (val & 1) && ...) {
    qemu_irq_pulse(... SPI n ...);            /* 默认 26，可 env 覆盖 */
}
if (off == S5M2_DOORBELL_OFF && (val & 1) && ...) {
    if (S5M2_RTOS_WAITFLAG >= S5M2_RAM_BASE &&
        S5M2_RTOS_WAITFLAG < S5M2_RAM_BASE + S5M2_RAM_SIZE) {
        *(uint32_t *)(r + (WAITFLAG - RAM_BASE)) = 0;
    }
}
```

| 常量 | 值 | 结果 |
|---|---|---|
| `S5M2_DOORBELL_OFF` | `0x4024`（+`0xD150000` = `0xD154024`） | S1M2E 镜像 `[0x12010]` 也是 `0xD150000` ⇒ **门铃地址相同** |
| `S5M2_RTOS_WAITFLAG` | `0x117D26A98` | **小于** `S5M2_RAM_BASE(0x403700000)` ⇒ 检查失败、**从不执行** |

## 2. S1M2E RTOS 活跃态（◆ QMP 55 s，env 方案）

| CPU | PC | 备注 |
|---|---|---|
| cpu1 | `0x10F9FB040` | RTOS 代码 |
| cpu2 | `0x11E04F208` | RAM 内代码（搬运副本） |
| cpu3 | `0x11E04F208` | 同 cpu2，`X1=0x1189FBA24` |

13 s 异常画像：SVC 77,565 / IRQ 21,536 / Undefined 24 / 无风暴，**与基线同构**。

## 3. 当前判断

```text
RTOS：干净运行（ELR 全在代码段、无风暴）✅
Linux：init 完成、icc/icsm 加载后无 NWA/dfs/PSM ❌
```

⇒ 卡点更可能在 **Linux 侧 finit 服务启动**（不是 RTOS 停死）。

| 候选 | 下一步 |
|---|---|
| A | 对比 S1M2E 与 S5M2X 的 `/sbin/finit` 行为/配置，看它启动哪些服务、在哪一步等待 |
| B | 用 `/proc` 采样 Linux 侧进程阻塞点（`/dev/icc*`、`/dev/dfs*`） |
| C | 在 rfs2 覆盖层放替换脚本（需重做 rfs2，成本高） |

## 4. 复跑

```sh
RTOS_FILE=/home/<user>/emus1m2e/rtos_s1m2e.bin S5M2_RTOS_BASE=0x40F9C6000 \
  S5M2_RTOS_VAHI=0x10F9C6000 S5M2_PAYLOAD_SOURCE_ADDR=0x432760000 \
  timeout 200 python3 ~/emus1m2e/emu_probe2.py 55
```

## 5. 边界

- 「清标志是死代码」由常量范围计算得出，未验证 S5M2X 是否另有清标志路径。
- RTOS 三核在跑 ≠ RTOS 服务就绪。
- 仍未到首屏；631 两项边界仍不可做。
- 全部离线；相机与固件未动。
