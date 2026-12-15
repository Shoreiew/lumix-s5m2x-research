# 公开仓库副本说明（2026-12-15）

本目录是工作区 `work/lumix-core/` 的公开副本：**S5M2X 功能底座 v0.1**——离线原型、
中文菜单单文件网页（`menu/Lumix-Core.html`）与设备端菜单实验代码。

## 内容

- `core.c` / `lumix.h` / `plugins/` / `Makefile` / `demo.c` / `test.c` / `replay.py`：插件宿主、三分线与录制红框原型
- `menu/`：`Lumix-Core.html`（单文件离线菜单）、`template.html`、8 套主题（`themes/*.css`）、`native.json`（原厂 1140 项菜单定义）、构建与验证脚本、`shots/` 截图
- `device/`：设备端菜单 C 源码（`src/`）、工具（`tools/`）、字体许可与角色图（`assets/`）
- `images/overlay6|7|8/`：相机界面模式 OSD 安全区实验截图（取自本地 `device/build/run/`）

## 未发布（留本地）

- `device/build/`（约 536 MB）：编译产物（`.elf`/`.img`/`sd.raw`/日志/`run/*` 等）
- `device/assets/NotoSansSC_*.ttf`（约 20 MB，Noto Sans SC 字体，OFL 许可；许可文件 `LICENSE_FONT` 已发布）
- 根目录编译产物 `test-core`、`test-sanitize`、`demo`（ELF/二进制）

## 合规说明

- 文本类文件已脱敏（本机路径等）。离线原型未连接真机、未写 NAND。
