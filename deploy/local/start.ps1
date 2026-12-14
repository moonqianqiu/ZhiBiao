<#
一条命令起本地环境：PostgreSQL 没跑就拉起来并等就绪，升到最新迁移，然后前台起 API + 内置 worker。
Ctrl+C 停服务；PostgreSQL 用 `pwsh deploy/local/pg.ps1 stop` 单独停。

用法：
  pwsh deploy/local/start.ps1
  pwsh deploy/local/start.ps1 -Port 8010
  pwsh deploy/local/start.ps1 -SkipMigrate

首次使用前（见 README 第 5 节）：pg.ps1 init / createdb，并从 .env.example 复制 .env。
可覆盖的环境变量：
  ZHIBIAO_PG_HOME   PostgreSQL 安装目录（默认复用 bidding-qa-system-next/services/postgresql）
  ZHIBIAO_PG_PORT   监听端口（默认 5433）
#>
param(
    [int]$Port = 8000,
    [switch]$SkipMigrate
)

$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $root

$pgScript = Join-Path $PSScriptRoot 'pg.ps1'
$pgHome = if ($env:ZHIBIAO_PG_HOME) {
    $env:ZHIBIAO_PG_HOME
} elseif (Test-Path -LiteralPath (Join-Path $root 'services\postgresql\bin\pg_ctl.exe')) {
    Join-Path $root 'services\postgresql'
} else {
    'D:\WindLight\Documents\Code\DeepBlue\bidding-qa-system-next\services\postgresql'
}
$pgPort = if ($env:ZHIBIAO_PG_PORT) { $env:ZHIBIAO_PG_PORT } else { '5433' }

if (-not (Test-Path -LiteralPath (Join-Path $root 'data\pgdata\PG_VERSION'))) {
    throw '还没有本地集群：先跑 pwsh deploy/local/pg.ps1 init && pwsh deploy/local/pg.ps1 createdb'
}

if (-not (Test-Path -LiteralPath (Join-Path $root '.env'))) {
    throw '缺少 .env：先把 .env.example 复制成 .env，并填 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL'
}

& $pgScript status | Out-Host
if ($LASTEXITCODE -ne 0) {
    'PostgreSQL 未运行，正在启动……'
    & $pgScript start | Out-Host
}

$ready = $false
for ($i = 0; $i -lt 30; $i++) {
    & (Join-Path $pgHome "bin\pg_isready.exe") -h localhost -p $pgPort | Out-Null
    if ($LASTEXITCODE -eq 0) { $ready = $true; break }
    Start-Sleep -Seconds 2
}
if (-not $ready) { throw "PostgreSQL 没有在 30 次探测内就绪（端口 $pgPort），看 data\pg.log" }

if (-not $SkipMigrate) {
    uv run python -m app.cli migrate
}

"服务启动：http://127.0.0.1:$Port  （Ctrl+C 停止）"
uv run python -m app.cli serve --port $Port
