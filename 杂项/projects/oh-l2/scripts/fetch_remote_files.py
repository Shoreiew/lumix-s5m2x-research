# 用 SFTP 批量拉取 s5m2-emulator 研究所需文件到本地快照目录。
# 凭据全部来自环境变量（OH_SSH_HOST/USER/PASS/PORT），本文件不存储任何主机/账号/口令。
# 用法: python scripts/fetch_remote_files.py
import os, sys, pathlib, paramiko

REMOTE_BASE = "/home/<user>/s5m2-emulator"
FILES = [
    "emulator/qemu/s5m2.c",
    "emulator/qemu/arm-board-smc.patch",
    "emulator/qemu/arm-gic-sgi1r.patch",
    "emulator/README.md",
    "emulator/run.sh",
    "docs/firmware-testing.md",
    "docs/development-notes.md",
    "docs/stock-loader1-boot.md",
    "emulator/tools/prepare-nand-boot.py",
    "emulator/tools/prepare-runtime.py",
    "work/qemu-s5m2/qemu-9.2.4/hw/arm/s5m2.c:qemu-build-tree__s5m2.c",
]

host = os.environ["OH_SSH_HOST"]
user = os.environ["OH_SSH_USER"]
pw = os.environ["OH_SSH_PASS"]
port = int(os.environ.get("OH_SSH_PORT", "1022"))

out_root = pathlib.Path(__file__).resolve().parent.parent / ".zwork" / "derived" / "s5m2-emulator-snapshot"
out_root.mkdir(parents=True, exist_ok=True)

cli = paramiko.SSHClient()
cli.set_missing_host_key_policy(paramiko.AutoAddPolicy())
cli.connect(host, port=port, username=user, password=pw,
            look_for_keys=False, allow_agent=False, timeout=15)
sftp = cli.open_sftp()

for spec in FILES:
    if ":" in spec:
        remote_rel, local_name = spec.rsplit(":", 1)
    else:
        remote_rel, local_name = spec, pathlib.PurePosixPath(spec).name
    # 保留相对路径结构，重名时用指定名
    local_dir = out_root / pathlib.PurePosixPath(remote_rel).parent
    local_dir.mkdir(parents=True, exist_ok=True)
    local_path = local_dir / local_name
    remote_path = f"{REMOTE_BASE}/{remote_rel}"
    try:
        sftp.get(remote_path, str(local_path))
        print(f"OK  {remote_rel} -> {local_path.relative_to(out_root.parent.parent)} ({local_path.stat().st_size} bytes)")
    except FileNotFoundError:
        print(f"MISS {remote_rel}")
    except Exception as e:
        print(f"ERR  {remote_rel}: {e}")

sftp.close()
cli.close()
print("done:", out_root)
