<#
本地服务管理：复用同级项目 services 下的便携版 PostgreSQL，本项目独立集群与端口。

用法：
  pwsh deploy/local/pg.ps1 init      # 首次：建集群（data/pgdata）
  pwsh deploy/local/pg.ps1 start     # 启动，端口 5433
  pwsh deploy/local/pg.ps1 status
  pwsh deploy/local/pg.ps1 stop
  pwsh deploy/local/pg.ps1 createdb  # 建库 zhibiao

可覆盖的环境变量：
  ZHIBIAO_PG_HOME   PostgreSQL 安装目录（默认复用 bidding-qa-system-next/services/postgresql）
  ZHIBIAO_PG_PORT   监听端口（默认 5433，避开另一项目的 5432）
#>
param([ValidateSet('init', 'start', 'stop', 'status', 'createdb')][string]$Action = 'status')

$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
# 解析顺序：显式环境变量 → 项目内 services\postgresql（目录链接） → 同级项目的便携版
$pgHome = if ($env:ZHIBIAO_PG_HOME) {
    $env:ZHIBIAO_PG_HOME
} elseif (Test-Path -LiteralPath (Join-Path $root 'services\postgresql\bin\pg_ctl.exe')) {
    Join-Path $root 'services\postgresql'
} else {
    'D:\WindLight\Documents\Code\DeepBlue\bidding-qa-system-next\services\postgresql'
}
$bin = Join-Path $pgHome 'bin'
$data = Join-Path $root 'data\pgdata'
$log = Join-Path $root 'data\pg.log'
$port = if ($env:ZHIBIAO_PG_PORT) { $env:ZHIBIAO_PG_PORT } else { '5433' }
$user = 'zhibiao'
$db = 'zhibiao'

if (-not (Test-Path -LiteralPath (Join-Path $bin 'pg_ctl.exe'))) {
    throw "找不到 PostgreSQL 可执行文件：$bin。请设置 ZHIBIAO_PG_HOME 指向安装目录。"
}

switch ($Action) {
    'init' {
        if (Test-Path -LiteralPath (Join-Path $data 'PG_VERSION')) { "已存在集群：$data"; break }
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $data) | Out-Null
        & (Join-Path $bin 'initdb.exe') -D $data -U $user -A trust -E UTF8 --locale=C
        if ($LASTEXITCODE -ne 0) {
            throw @'
initdb 失败。若报 “could not create shared memory segment: error code 1314”，
说明当前进程令牌无法创建全局共享内存（常见于受限/沙箱终端）。
请在普通 PowerShell 窗口或 Windows 终端里重跑本脚本的 init。
'@
        }
        "集群已创建：$data"
    }
    'start' {
        & (Join-Path $bin 'pg_ctl.exe') -D $data -l $log -o "-p $port" -w start
        if ($LASTEXITCODE -ne 0) { throw "启动失败，日志：$log" }
        "PostgreSQL 已启动：localhost:$port"
    }
    'stop' {
        & (Join-Path $bin 'pg_ctl.exe') -D $data -m fast -w stop
    }
    'status' {
        & (Join-Path $bin 'pg_ctl.exe') -D $data status
    }
    'createdb' {
        & (Join-Path $bin 'psql.exe') -h localhost -p $port -U $user -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='$db'" | Out-Null
        $exists = & (Join-Path $bin 'psql.exe') -h localhost -p $port -U $user -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='$db'"
        if ($exists -eq '1') { "数据库已存在：$db"; break }
        & (Join-Path $bin 'createdb.exe') -h localhost -p $port -U $user $db
        if ($LASTEXITCODE -ne 0) { throw 'createdb 失败' }
        "数据库已创建：$db"
    }
}
