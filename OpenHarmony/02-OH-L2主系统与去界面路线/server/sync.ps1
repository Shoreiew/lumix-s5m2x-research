# 把服务器上的 ~/oh-l2 镜像拉回本地
#
# 用法：
#   .\sync.ps1 -SshHost <主机> -SshUser <账号> -KeyPath <私钥路径>
#
# 说明：
#   本脚本**不写死**任何主机名、账号、口令 —— 全部通过参数传入，
#   避免凭据落到文件里（见 OH-L2\README.md §八 合规）。
#
#   默认拉到 .\mirror\ ；只拉数据，不动服务器上的任何东西。

param(
    [Parameter(Mandatory = $true)][string]$SshHost,
    [Parameter(Mandatory = $true)][string]$SshUser,
    [Parameter(Mandatory = $true)][string]$KeyPath,
    [int]$Port = 1022,
    [string]$RemotePath = '~/oh-l2/',
    [string]$LocalPath  = (Join-Path $PSScriptRoot 'mirror')
)

$ErrorActionPreference = 'Stop'

if (-not (Test-Path -LiteralPath $KeyPath)) {
    throw "私钥不存在：$KeyPath"
}

New-Item -ItemType Directory -Force -Path $LocalPath | Out-Null

Write-Host "==> 从 ${SshUser}@${SshHost}:${RemotePath} 拉取到 $LocalPath"
scp -i $KeyPath -P $Port -r -o StrictHostKeyChecking=no -o IdentitiesOnly=yes `
    "${SshUser}@${SshHost}:${RemotePath}." "$LocalPath\"

if ($LASTEXITCODE -ne 0) { throw "scp 失败，退出码 $LASTEXITCODE" }

# 打印一份清单，方便核对
Write-Host "`n==> 本地镜像内容："
Get-ChildItem -LiteralPath $LocalPath -Recurse -File |
    ForEach-Object { "{0,12:N0}  {1}" -f $_.Length, $_.FullName.Substring($LocalPath.Length + 1) } |
    Sort-Object
Write-Host "`n完成。"
