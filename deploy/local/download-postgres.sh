#!/usr/bin/env bash
# 下载并安装 PostgreSQL 17.5 便携版（EDB binaries）→ services/postgresql
#
# 来源：裁剪自 bidding-qa-system-next/deploy/download-services.sh，只保留 PostgreSQL 一段。
# 保留的核心是「多源 + 分段并行 + 已存在跳过」：本机单连接被限速到几十 KB/s，
# 单线程下 300MB 的包要下几十分钟；12 段并行通常 1~3 分钟。
#
# 运行环境：Git Bash（Windows 自带 curl / unzip 不一定有，Git Bash 两者都有）
# 用法：bash deploy/local/download-postgres.sh
# 说明：只在换机器或 services/postgresql 丢失时用一次，日常开发不碰。
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 1
unset http_proxy https_proxy all_proxy HTTP_PROXY HTTPS_PROXY ALL_PROXY

DL="services/downloads"
OUT="postgresql-17.5-1-binaries.zip"
URL="https://get.enterprisedb.com/postgresql/postgresql-17.5-1-windows-x64-binaries.zip"
SEGS=12

mkdir -p "$DL"

if [ -f services/postgresql/bin/pg_ctl.exe ]; then
  echo "services/postgresql 已存在，跳过。"
  exit 0
fi

# pdownload <输出文件名> <段数> <url...>
pdownload() {
  local out="$DL/$1"; shift
  local segs="$1"; shift
  local urls=("$@")
  if [ -s "$out" ]; then echo "已存在，跳过: $1"; return 0; fi

  local total="" u cr
  for u in "${urls[@]}"; do
    total=$(curl --noproxy '*' -sIL --connect-timeout 10 --max-time 30 "$u" | grep -i '^content-length' | tail -1 | tr -dc 0-9)
    [ -n "$total" ] && break
  done
  if [ -z "$total" ]; then
    for u in "${urls[@]}"; do
      cr=$(curl --noproxy '*' -sL -D - -o /dev/null -r 0-0 --connect-timeout 10 --max-time 30 "$u" | grep -i '^content-range' | tail -1)
      total=$(printf '%s' "$cr" | sed -E 's#.*/##' | tr -dc 0-9)
      [ -n "$total" ] && break
    done
  fi
  if [ -z "$total" ]; then echo "错误：源不可用 $out" >&2; return 1; fi

  local chunk=$(( (total + segs - 1) / segs ))
  local i start end
  echo "下载 $(basename "$out")（$((total / 1048576))MB，${#urls[@]} 源 × $segs 段）"
  for i in $(seq 0 $((segs - 1))); do
    start=$(( i * chunk )); end=$(( start + chunk - 1 ))
    [ "$end" -ge "$total" ] && end=$(( total - 1 ))
    [ "$start" -ge "$total" ] && continue
    (
      local want=$(( end - start + 1 )) a s ok=0 sz
      for a in 1 2 3 4 5 6; do
        s=$(( (a - 1) % ${#urls[@]} ))
        curl --noproxy '*' -sL --connect-timeout 15 --max-time 900 -r "$start-$end" -o "$out.p$i" "${urls[$s]}" || { sleep 3; continue; }
        sz=$(stat -c %s "$out.p$i" 2>/dev/null || echo 0)
        [ "$sz" = "$want" ] && { ok=1; break; }
        sleep 3
      done
      [ "$ok" = 1 ] || echo "段失败: $(basename "$out") 段$i" >&2
    ) &
  done
  wait

  local got=0
  for i in $(seq 0 $((segs - 1))); do
    [ -f "$out.p$i" ] && got=$(( got + $(stat -c %s "$out.p$i" 2>/dev/null || echo 0) ))
  done
  if [ "$got" != "$total" ]; then
    echo "错误：分段不完整（$got/$total），已清理，可重跑" >&2
    rm -f "$out".p*
    return 1
  fi
  cat $(for i in $(seq 0 $((segs - 1))); do [ -f "$out.p$i" ] && echo "$out.p$i"; done) > "$out"
  rm -f "$out".p*
  echo "完成: $(basename "$out")"
}

pdownload "$OUT" "$SEGS" "$URL" || exit 1

echo "== 解压到 services/postgresql =="
rm -rf services/pg_x && mkdir -p services/pg_x
unzip -q "$DL/$OUT" -d services/pg_x || { echo "解压失败，删除 zip 后重跑" >&2; exit 1; }
[ -d services/pg_x/pgsql ] || { echo "zip 结构异常：预期顶层 pgsql/" >&2; exit 1; }
rm -rf services/postgresql 2>/dev/null || true
# 若 services/postgresql 是指向别处的目录链接，先删链接再解压
[ -L services/postgresql ] && rm -f services/postgresql
mv services/pg_x/pgsql services/postgresql && rm -rf services/pg_x

services/postgresql/bin/pg_ctl.exe --version
echo "安装完成。下一步：pwsh deploy/local/pg.ps1 init"
