#!/bin/bash
# 이 맥에서 분석, 실주문, 기록 푸시, 모니터 배포를 한 번에 한다.
# 키는 BFut/.env 만 읽고, 이 스크립트는 그 값을 찍지 않는다.
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:${PATH:-}"

LOGDIR="${HOME}/Library/Logs/dream-etf"
mkdir -p "$LOGDIR"
LOCK="$LOGDIR/run.lock"
if ! mkdir "$LOCK" 2>/dev/null; then
  echo "already running"
  exit 0
fi
trap 'rmdir "$LOCK"' EXIT

echo "start $(date '+%Y-%m-%d %H:%M:%S %Z')"
python3 pipeline/run_auto.py
status=$?

git add data site/data
if ! git diff --cached --quiet; then
  git commit -m "data: daily dream-etf review" || true
  git push || true
fi
if command -v vercel >/dev/null 2>&1; then
  (cd site && vercel deploy --prod --yes) || true
fi
echo "end status=$status"
exit "$status"
