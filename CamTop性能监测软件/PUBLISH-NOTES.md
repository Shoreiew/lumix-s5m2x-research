# PUBLISH-NOTES · CamTop性能监测软件

- 版本：CamTop 2.4（build 16），arm64 macOS 14+；`软件/CamTop-Mac.zip` 与 `软件/CamTop.app` 同源，zip SHA-256 `d969f134f128a57dadac259addf5f15069fc590238b17d9fabc34f666e686cfa`。
- v2.4 新增：加速器任务代理 9 类（GPU/NPU-AI/AF/ISP/postboot3/postboot1/postboot5/Sensor/Audio）+ `readmem mem` ACC / 采样 CSV 9 列 / 图表面板；只读硬件状态探测 `readmem hw`（GPU2D/CNN/XM6）；等待/就绪分析 `readmem states`（20 Hz 状态采样 + 非CPU%）；任务身份复核（NPU/AF 分列，postboot3/1 不再过度归因）；`文档/task-identity-wait-audit-20261219.md`。
- 来源：内部开发目录的 CamTop 工作副本；本文件夹为公开副本。
- 收录：应用 Swift 源码（Source/CamTop/Tests/RealCheck）、构建脚本、相机端只读工具源码与必要预编二进制（`tools/readmem.elf`、`tools/camrec.elf`）、可运行 `.app` 与 zip、四份分析/核对文档（含 20261219 任务身份与等待分析）、6 张预览图（含 accelerator-panel / freq-chart-accelerators）。
- **未收录**：固件/内存 dump、`sd-fixture` 测试夹具、开发期日志/截图/旧版本 App、`__pycache__`/`.o`/中间构建产物、内部开发 README（已改写成对外版）。
- 合规：无密钥、无公网地址、无构建机用户名、无私有仓库名；文档中的内部报告编号仅作来源标注；443 交付包引用的路径以仓库内 `S5M2X_V27_字节级全量交付包/` 为准（本文件夹文档内为简写）。
- 签名：App 为 ad-hoc 签名（`codesign --sign -`），未做 Apple 公证；首次打开如被 Gatekeeper 拦截，请右键打开或清除 quarantine。
- 说明：`Tests.swift` 保留作参考；其依赖的部分夹具/dump 不随公开包发布。
- **v2.4 真机验证状态**：离线测试与 `--offline-check` PASS；`readmem hw`（GPU2D/CNN/XM6 只读 MMIO 状态）与 `readmem states`（等待/就绪状态采样）尚未在真机运行期验证（构建时相机离线），文档/UI 已标实验性/推断；首次上机请先跑 `/tmp/readmem hw` 与 `/tmp/readmem states 5000 20` 并对照审计文档。
- 产物安全：`readmem.elf`/`camrec.elf` 在相机 `/tmp`（tmpfs）运行；只读 `/dev/exmem`；`readmem mem` 状态文件 `/tmp/.camtop_tcbprev.bin` 仅存在 tmpfs。
