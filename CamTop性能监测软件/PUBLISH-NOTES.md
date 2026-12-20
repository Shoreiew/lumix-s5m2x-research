# PUBLISH-NOTES · CamTop性能监测软件

- 版本：CamTop 2.5（build 17），arm64 macOS 14+；`软件/CamTop-Mac.zip` 与 `软件/CamTop.app` 同源，zip SHA-256 `1684743516b2d5c02fec3e7a27b9ac7cc43bf0540ebe21ea41824302b693bcb6`。
- v2.5 新增（2026-12-20，逻辑修正）：等待旧 ready→**Q2（旧称就绪）**（`readmem states` 输出 q2，旧 ready 兼容解析；UI 增加活跃/休眠列、删“等CPU”文案）；等待/Q2 采样导出 CSV+JSON（508 行 + 元数据）；串口健壮性（open 20×150ms 重试、连接 2.5s echo 探针、无响应明确提示并自动重试；修 live→scan 竞态）；`readmem` 加 `v2.5-q2` 版本标记自动重传；逐核任务补亲和掩码/核分工说明。真机验证（21:59–22:00，全显示 ON）：扫描 508/508（CPU0 63.9/CPU1 55.3/CPU2 82.6%），等待/Q2 100 样本 运行 3.0/Q2 177.6/等待 311.6/其它 15.8，活跃 112/休眠 396；导出 508 行 CSV/JSON 通过；16 项测试全 PASS。
- v2.4 新增（历史）：加速器任务代理 9 类（GPU/NPU-AI/AF/ISP/postboot3/postboot1/postboot5/Sensor/Audio）+ `readmem mem` ACC / 采样 CSV 9 列 / 图表面板；只读硬件状态探测 `readmem hw`（GPU2D/CNN/XM6）；等待/就绪分析 `readmem states`（20 Hz 状态采样 + 非CPU%）；任务身份复核（NPU/AF 分列，postboot3/1 不再过度归因）；`文档/task-identity-wait-audit-20261219.md`。
- 来源：内部开发目录的 CamTop 工作副本；本文件夹为公开副本。
- 收录：应用 Swift 源码（Source/CamTop/Tests/RealCheck）、构建脚本、相机端只读工具源码与必要预编二进制（`tools/readmem.elf`、`tools/camrec.elf`）、可运行 `.app` 与 zip、七份分析/核对文档（含 20261219 任务身份与等待分析、20261220 直方图 A/B、直接指标测量方案、20261220 wait 口径勘误/CPU 占用复核）、7 张预览图（含 accelerator-panel / freq-chart-accelerators / freq-chart-real-20261220）。
- **未收录**：固件/内存 dump、`sd-fixture` 测试夹具、开发期日志/截图/旧版本 App、`__pycache__`/`.o`/中间构建产物、内部开发 README（已改写成对外版）。
- 合规：无密钥、无公网地址、无构建机用户名、无私有仓库名；文档中的内部报告编号仅作来源标注；443 交付包引用的路径以仓库内 `S5M2X_V27_字节级全量交付包/` 为准（本文件夹文档内为简写）。
- 签名：App 为 ad-hoc 签名（`codesign --sign -`），未做 Apple 公证；首次打开如被 Gatekeeper 拦截，请右键打开或清除 quarantine。
- 说明：`Tests.swift` 保留作参考；其依赖的部分夹具/dump 不随公开包发布。
- **v2.4/v2.5 真机验证状态（2026-12-20）**：离线测试与 `--offline-check` PASS；真机通过：5 s 深度扫描 508/508、`readmem hw`（GPU2D idle=0x7FFFFFFF/model=0x355、CNN_CTRL1=0x0000F411 CACTIVE=1、PSUMON0=0x00030003）、`readmem states`（100 样本/20 Hz/5 s，平均每采样 运行 3.0/Q2(旧称就绪) 194.7/等待 304.8/其它 5.5；**Q2 非就绪，2026-12-20 勘误**）、5 Hz 采样 51 样本/10 s、29 列 CSV、2400×2500 图表。状态分类仍为 TCB 队列链推断；**旧 ready/Q2 已勘误为未定等待、不作 CPU 排队指标（`文档/cpu-wait-recheck-20261220.md`）**；追加 1008 个 1 s 实时样本的 CPU 峰值/多核复核：CPU2 max 82.1%（18 次 >60%）、CPU1 常驻最低（1005/1008；亲和 242/141/120/5），峰值时 CPU1 也升至 28–49%（§6）。**直方图 ON/OFF A/B 已于 2026-12-20 完成**：未发现关直方图降低 AF 等待/CPU 负载的证据（全机状态几乎一致；IAFPTSK ON 均值略高但 ON 组内不一致）；详见 `文档/ab-histogram-20261220.md`。
- 产物安全：`readmem.elf`/`camrec.elf` 在相机 `/tmp`（tmpfs）运行；只读 `/dev/exmem`；`readmem mem` 状态文件 `/tmp/.camtop_tcbprev.bin` 仅存在 tmpfs。
