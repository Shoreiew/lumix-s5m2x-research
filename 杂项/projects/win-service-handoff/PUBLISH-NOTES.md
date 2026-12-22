# Windows 服务模式只读工具链交接（2026-11-30）

本目录是公开仓库副本（2026-12-14），来源：工作区 `handoff_win/`。

本地 `handoff_win/` 的公开副本：Windows 服务模式只读探针（`win_service_probe.py`、`usb_link_win.py`）、只读工具（`fw_verify`/`lumix_upd`/`upd_diff`）、驱动 INF/安装脚本、报告、MANIFEST。

## 合规说明

- 文本类文件已按发布规则脱敏（本机盘符、服务器家目录、构建机用户名、外部来源标识、公网地址）。
- 未发布：`driver/zadig-2.9.exe`（第三方工具本体，5.3 MB）；`analysis/keys/`（固件公开密钥材料，保持“零密钥材料”口径，不发布）。
