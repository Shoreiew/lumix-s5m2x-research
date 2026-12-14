# 在服务器上执行一条命令（SSH 密码认证）。
# 凭据全部来自环境变量，本文件不存储任何主机/账号/口令：
#   OH_SSH_HOST / OH_SSH_USER / OH_SSH_PASS / OH_SSH_PORT(默认1022)
# 用法: python scripts/ssh_run.py "<remote command>"
#       python scripts/ssh_run.py -f <本地命令文件>   （整文件内容作为远程命令，
#         规避 PowerShell 向外部程序传参时的嵌套引号问题）
import os, sys, paramiko

host = os.environ["OH_SSH_HOST"]
user = os.environ["OH_SSH_USER"]
pw   = os.environ["OH_SSH_PASS"]
port = int(os.environ.get("OH_SSH_PORT", "1022"))

if len(sys.argv) >= 3 and sys.argv[1] == "-f":
    with open(sys.argv[2], "r", encoding="utf-8-sig") as fh:
        cmd = fh.read()
else:
    cmd = sys.argv[1]

cli = paramiko.SSHClient()
cli.set_missing_host_key_policy(paramiko.AutoAddPolicy())
cli.connect(host, port=port, username=user, password=pw,
            look_for_keys=False, allow_agent=False, timeout=15)
stdin, stdout, stderr = cli.exec_command(cmd, timeout=120)
out = stdout.read().decode("utf-8", "replace")
err = stderr.read().decode("utf-8", "replace")
rc  = stdout.channel.recv_exit_status()
if out:
    print(out, end="" if out.endswith("\n") else "\n")
if err:
    print("[stderr]", err, end="" if err.endswith("\n") else "\n", file=sys.stderr)
cli.close()
sys.exit(rc)
