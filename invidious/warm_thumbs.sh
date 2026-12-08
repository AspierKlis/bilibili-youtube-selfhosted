#!/bin/bash
# 首页封面预热：把这批缩略图先灌进 nginx 缓存，用户打开时直接命中
# 由 cron 每 10 分钟执行；重复执行只会命中缓存，不产生额外流量
set -u

CONTAINER=invidious-nginx
LIMIT="${1:-40}"

IDS=$(docker exec "$CONTAINER" wget -qO- --timeout=15 http://invidious:3000/api/v1/popular 2>/dev/null \
  | grep -o '"videoId":"[^"]*"' | cut -d'"' -f4 | awk '!seen[$0]++' | head -n "$LIMIT")

if [ -z "$IDS" ]; then
  echo "$(date '+%F %T') popular 列表为空，跳过"
  exit 0
fi

LIST=$(mktemp)
for id in $IDS; do
  for q in maxres.jpg maxresdefault.jpg mqdefault.jpg; do
    printf 'http://127.0.0.1/vi/%s/%s\n' "$id" "$q"
  done
done > "$LIST"

n=$(wc -l < "$LIST")
xargs -P 8 -n 1 docker exec "$CONTAINER" wget -q -O /dev/null --timeout=10 < "$LIST" 2>/dev/null
rm -f "$LIST"

echo "$(date '+%F %T') 预热完成，$n 个请求"
