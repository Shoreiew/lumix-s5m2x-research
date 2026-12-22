# OpenHarmony 项目发布说明（2026-12-22）

本目录是工作区 `OpenHarmony/` 的公开副本，并合并了原 `杂项/projects/openharmony/` 与 `杂项/projects/oh-l2/` 的全部有效内容（原 `oh-l2/svc.jsonl` 已迁入 `02-OH-L2主系统与去界面路线/svc.jsonl`；两个旧目录不再保留）。

## 保留与删除

- **未上传**：原独立 `.git/`；`02-OH-L2主系统与去界面路线/patch/06_compress_pr_noalloc.bin`（16,777,216 B，已打补丁的 `compress_pr` 固件组件，属厂商固件派生内容）；`work/re-ko/*.dis`（反汇编草稿，2 个文件）。后两项原 `.gitignore` 已排除，本公开副本不保留空 `work/`。
- **保留**：开源源码/脚本/文档，以及 `drivers-and-kernel/` 下的预编译产物（自编 Linux 4.19 / 6.6.166 内核 Image、设备树、重写的 GPL `.ko`、纯净 initramfs、用户态工具）。它们用于复现 `drivers-and-kernel/README.md` 的验证与 `tools/run-k66-emu-nas.sh` 的本地模拟器快速启动，**不是松下闭源固件镜像**。
- **二进制脱敏**：7 个 `.ko` 用 `llvm-strip --strip-debug` 去除调试信息（同时去掉内嵌构建源路径）；两个内核 Image 中 `Linux version` 的构建用户字符串替换为 `builder`。若需要逐字节复现原构建产物，请在本地用 `KBUILD_BUILD_USER` / `KBUILD_BUILD_HOST` 重新编译。
- **文本脱敏**：本机工作区路径、Windows 盘符路径、服务器家目录/账号与构建用户均替换为 `<workdir>` / `<home>` / `<user>` / `<builder>` 等占位符。

## 合规

- 不含任何 AES 密钥、签名私钥、服务器口令、公网地址明文或相机序列号；initramfs 只包含本地模拟器的**公钥** `authorized_keys` 条目，仓库内无私钥。
- 真机侧的所有操作仍遵循根 README 的安全红线：不写 NAND、不改 loader1 / program#0 / compress_pr；本项目只在本地 QEMU 模拟器验证。
