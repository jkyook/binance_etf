#!/bin/bash
# 매시 정각: 실계좌 손익만 다시 읽어 모니터에 올린다. 주문하지 않고 커밋하지 않는다.
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:${PATH:-}"

LOGDIR="${HOME}/Library/Logs/dream-etf"
mkdir -p "$LOGDIR"
LOCK="$LOGDIR/run.lock"
if ! mkdir "$LOCK" 2>/dev/null; then
  echo "daily run in progress, skip"
  exit 0
fi
trap 'rmdir "$LOCK"' EXIT

echo "report $(date '+%Y-%m-%d %H:%M:%S %Z')"
python3 -m engine.live_report || exit 1
if command -v vercel >/dev/null 2>&1; then
  (cd site && vercel deploy --prod --yes >/dev/null) || true
fi
