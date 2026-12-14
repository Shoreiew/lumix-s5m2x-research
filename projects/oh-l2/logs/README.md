# logs

本目录**本地留空**——串口日志体积大（6 份约 7.4 MB），全部留在服务器 `~/oh-l2/logs/`。

需要时用 `../server/sync.ps1` 拉回来（会落到 `server/mirror/logs/`）。

| 日志 | 对应实验 | 关键结论 |
|---|---|---|
| `oh-sel.log` | 首次开 SELinux | `setcon` 归零、`ServiceExec` 431 次、samgr 运行 |
| `oh-sc.log` | + samgr token 类型补丁 | `PERMISSION DENIED` 914 → 0 |
| `oh-sg.log` | + ServiceChecker 补丁 | `selinux permission denied` → 0 |
| `oh-sd.log` | + /data 骨架预建 | mkdir ENOENT 大幅下降；foundation 仍 exit 0 |
| `oh-ps.log` | 进程快照尝试（未成功） | — |
| `oh-big2.log` | OH 在大内存上跑 450 s | `Memory: 1526960K/1598464K` |

判断日志是否成功，看这几个关键字：

```
Memory:                       ← 内存是否拿到
failed to set secon           ← SELinux 是否生效（应为 0）
ServiceExec                   ← 服务是否真的被 exec
SAMGR: AddSystemAbilityInner PERMISSION DENIED   ← 权限校验是否还在拦
bootevent.launcher.ready not set                 ← launcher 是否起了
```
