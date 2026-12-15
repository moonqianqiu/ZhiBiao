<#
提交前自检：ruff 静态检查 → 全量单测 → 前端类型检查与构建。

与云端 CI（.github/workflows/ci.yml）跑的是同一套检查，区别是这里跑在本机：
提交前几十秒就能看到结果，不用等 runner 排队。CI 因为仓库是 SHA-256 对象格式，
不能用 actions/checkout，走 `git init --object-format=sha256` + fetch 取代码。

用法：
  pwsh deploy/local/check.ps1                  # 三项全跑
  pwsh deploy/local/check.ps1 -SkipFrontend    # 只跑后端
#>
param([switch]$SkipFrontend)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $root

function Invoke-Step {
    param([string]$Name, [scriptblock]$Block)
    Write-Host "`n== $Name ==" -ForegroundColor Cyan
    & $Block
    if ($LASTEXITCODE -ne 0) { throw "$Name 失败（exit $LASTEXITCODE）" }
}

Invoke-Step 'ruff（未用 import、重复键、裸 except 等）' {
    uv run --with ruff ruff check app tests --select F401,F841,E711,F811,F821,F823,B006,B904,B007
}

Invoke-Step 'pytest（全量单测，PG 相关用例需要 PostgreSQL 在跑）' {
    uv run pytest -q
}

if (-not $SkipFrontend) {
    Push-Location frontend
    try {
        Invoke-Step '前端 build（tsc --noEmit + vite build）' { npm run build }
    } finally {
        Pop-Location
    }
}

Write-Host "`n全部通过。" -ForegroundColor Green
