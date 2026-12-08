#!/bin/bash
# 客户端网络探针（macOS / Linux 通用）
# 每 5 秒探测一次站点，记录 DNS / TCP / TLS / 首字节各阶段耗时和 curl 退出码。
# 连不上时把记录攒在本地，一旦恢复自动回传到服务器。

HOST=$YT_PROBE_HOST
[ -z "$HOST" ] && HOST=youtube.example.com
LOG=$YT_PROBE_LOG
[ -z "$LOG" ] && LOG=$HOME/yt_probe.csv
INTERVAL=$YT_PROBE_INTERVAL
[ -z "$INTERVAL" ] && INTERVAL=5
PEND="$LOG.pending"

[ -f "$LOG" ] || echo "time,rc,http,dns_s,connect_s,tls_s,ttfb_s,total_s" > "$LOG"

# 前缀 probe_ 是为了和浏览器埋点区分：yt-boot.js 的会话 id 是 Date.now()（13 位纯数字），
# 这里若也用纯数字，两者在 /yt-telemetry 日志里就分不开，统计会把探针算进真实用户。
SID=probe_$(date +%s)

upload() {
  [ -s "$PEND" ] || return 0
  b64=$(base64 < "$PEND" 2>/dev/null | tr -d '\n')
  : > "$PEND"
  i=0
  while [ -n "$b64" ]; do
    chunk=$(printf '%s' "$b64" | cut -c1-1200)
    b64=$(printf '%s' "$b64" | cut -c1201-)
    i=$((i + 1))
    curl -s -o /dev/null -m 10 -X POST "https://$HOST/yt-telemetry?s=$SID&i=$i&d=$chunk" || return 0
  done
  echo "[$(date '+%T')] 已回传 $i 段数据"
}

echo "目标 $HOST  间隔 $INTERVAL 秒  日志 $LOG"
echo "退出码：6=DNS失败 7=连不上 28=超时 35=TLS失败 0=正常"

while :; do
  ts=$(date '+%F %T')
  res=$(curl -s -o /dev/null -m 8 \
        -w '%{http_code},%{time_namelookup},%{time_connect},%{time_appconnect},%{time_starttransfer},%{time_total}' \
        "https://$HOST/gate" 2>/dev/null)
  rc=$?
  if [ "$rc" -eq 0 ]; then
    echo "$ts,0,$res" >> "$LOG"
    upload
  else
    echo "$ts,rc$rc,,$res" >> "$LOG"
    echo "$ts,rc$rc,,$res" >> "$PEND"
  fi
  if [ "$(wc -l < "$PEND" 2>/dev/null || echo 0)" -gt 500 ]; then
    tail -n 500 "$PEND" > "$PEND.tmp" 2>/dev/null && mv "$PEND.tmp" "$PEND"
  fi
  sleep "$INTERVAL"
done
