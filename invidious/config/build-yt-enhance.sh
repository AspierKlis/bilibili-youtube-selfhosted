#!/bin/sh
set -eu
base=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
out="$base/yt-enhance.js"
tmp="$out.tmp"
{
  printf '%s\n' '(() => {' '  "use strict";'
  for part in "$base"/yt-enhance-src/*.js; do
    cat "$part"
    printf '\n'
  done
  printf '%s\n' '})();'
} > "$tmp"
mv "$tmp" "$out"
