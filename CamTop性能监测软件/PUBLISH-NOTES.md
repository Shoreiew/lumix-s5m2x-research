# PUBLISH-NOTES · CamTop性能监测软件

- 版本：CamTop 2.3（build 15），arm64 macOS 14+；`软件/CamTop-Mac.zip` 与 `软件/CamTop.app` 同源，zip SHA-256 `9627962e5274e0b8bcfa99c76137c31898fa910758045b5703ed019bbf6be10f`。
- 来源：内部开发目录的 CamTop 工作副本；本文件夹为公开副本。
- 收录：应用 Swift 源码（Source/CamTop/Tests/RealCheck）、构建脚本、相机端只读工具源码与必要预编二进制（`tools/readmem.elf`、`tools/camrec.elf`）、可运行 `.app` 与 zip、三份分析/核对文档、4 张预览图。
- **未收录**：固件/内存 dump、`sd-fixture` 测试夹具、开发期日志/截图/旧版本 App、`__pycache__`/`.o`/中间构建产物、内部开发 README（已改写成对外版）。
- 合规：无密钥、无公网地址、无构建机用户名、无私有仓库名；文档中的内部报告编号仅作来源标注；443 交付包引用的路径以仓库内 `delivery/443-S5M2X_V27-20261215/` 为准（本文件夹文档内为简写）。
- 签名：App 为 ad-hoc 签名（`codesign --sign -`），未做 Apple 公证；首次打开如被 Gatekeeper 拦截，请右键打开或清除 quarantine。
- 说明：`Tests.swift` 保留作参考；其依赖的部分夹具/dump 不随公开包发布。
- 产物安全：`readmem.elf`/`camrec.elf` 在相机 `/tmp`（tmpfs）运行；只读 `/dev/exmem`；`readmem mem` 状态文件 `/tmp/.camtop_tcbprev.bin` 仅存在 tmpfs。
