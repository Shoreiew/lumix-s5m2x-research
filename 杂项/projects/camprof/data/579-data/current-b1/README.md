# current-b1 产物说明

> 2026-12-12，B=`0x1_17D295A0` active/current 单变量对照。

- 运行器：服务器 `~/cpuaff/camprof_current.py current-b1`
- 统一 QEMU：`6da54c30c20d72b576801b97f3f831e02e704dd999a8f9a3ca8281f41878f7e2`
- 插件源 SHA-256：`33a07b9f3bfae2ecc4bb113a87bc4f89a68451fe65cafcbeb29d938fc7492056`
- 插件 `.so` SHA-256：`6318f1c1e89c78b3f2bce7f84119e3cdc7cad9336dccbfb9264c94cf517323ff`
- 原始 B 日志：服务器 `~/cpuaff/current_switch.log`，约 26 MiB，SHA-256 `f482f16218a36e895f6b0d1d11c227f21420763dd26365def167c6ff6ac47752`
- 审计窗口：t1=`257401153025786`，t2=`257447371914701`

## 本地文件

- `current_audit.json`：按时间顺序、写入 vCPU 属主、负差、TB 指令份额和 host 事件时间重新审计的主结果。
- `meta.json`：运行器生成的原始窗口/QEMU 元数据。
- `linux_summary.json`、`linux_threads.csv`：原 shell 两次快照的 Linux 数据（高干扰，只作方法复核）。
- `rtos/`：原 `parse_plugin.py` 对 B 日志生成的结果；数值可作 TB 份额参考，但仍缺 v1 schema 字段，不是 v2 正式输出。
- `rtos_parse_stdout.txt`、`uart7.log`：原始辅助输出。

## 主判据

| 核 | 写入者 | 错位 | 跨 vCPU | 负差 | insn 跨度 |
|---|---|---:|---:|---:|---:|
| CPU0 | 仅 vCPU1 | 0 | 0 | 0 | 750,860,281 |
| CPU1 | 仅 vCPU2 | 0 | 0 | 0 | 243,706,354 |
| CPU2 | 仅 vCPU3 | 0 | 0 | 0 | 237,036,764 |

窗口共 94,582 行，全部 TCB 有效；同一 TID 重复写 0.51%/0.07%/0.04%，切换计数须去重。

详细解释见 579 主报告。
