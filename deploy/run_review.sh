#!/bin/bash
# 매일 18:30: 독립 종합 판단(클로드). 바이낸스 키를 읽지 않고 주문하지 않는다.
# 결과 data/review/<날짜>.json 은 19:30 장부(run_daily_local.sh)가 읽어 반영하고 커밋한다.
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:${PATH:-}"

LOGDIR="${HOME}/Library/Logs/dream-etf"
mkdir -p "$LOGDIR"
LOCK="$LOGDIR/review.lock"
if ! mkdir "$LOCK" 2>/dev/null; then
  echo "review already running"
  exit 0
fi
trap 'rmdir "$LOCK"' EXIT

DAY="$(TZ=Asia/Seoul date +%F)"
OUT="$LOGDIR/review_claude_$DAY.out"
echo "review start $(date '+%F %T %Z')"

# 맥이 막 깨어나 DNS 가 안 잡히면 잠시 기다린다.
for i in $(seq 1 60); do
  /usr/bin/curl -s -o /dev/null -m 8 https://dream-dram.vercel.app/ && break
  sleep 10
done

python3 -m pipeline.review prepare "$DAY" || { echo "입력 준비 실패"; exit 1; }

run_claude() {
  PROMPT="$(sed "s/{{DATE}}/$DAY/g" prompts/review.md)"
  perl -e 'alarm shift; exec @ARGV' 1800 claude -p "$PROMPT" \
    --allowedTools "WebSearch" "WebFetch" "Read" "Glob" "Grep" "Edit(/${ROOT}/data/review/**)" "Bash(python3 -m pipeline.review check:*)" \
    --permission-mode dontAsk --output-format text 2>&1 | tee "$OUT"
}

run_claude
if python3 -m pipeline.review check "$DAY"; then
  echo "review ok $(date '+%T')"
  exit 0
fi

# 사용 한도에 막혔고 19:20 전에 풀리면 한 번 더. 아니면 오늘은 판단 없이(배수 1) 장부가 돈다.
if grep -qiE "hit your .*limit|usage limit|limit reached|resets [0-9]" "$OUT"; then
  WAIT="$(python3 - "$OUT" <<'PYEOF'
import datetime as dt, re, sys
text = open(sys.argv[1], encoding="utf-8", errors="ignore").read()
now = dt.datetime.utcnow() + dt.timedelta(hours=9)
m = re.search(r"resets\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)", text, re.I)
if not m:
    print(-1); sys.exit()
hour = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "pm" else 0)
at = now.replace(hour=hour, minute=int(m.group(2) or 0), second=0, microsecond=0) + dt.timedelta(minutes=2)
deadline = now.replace(hour=19, minute=20, second=0, microsecond=0)
print(int((at - now).total_seconds()) if now < at <= deadline else -1)
PYEOF
)"
  if [[ "$WAIT" -gt 0 ]]; then
    echo "사용 한도 — ${WAIT}초 뒤 재시도"
    sleep "$WAIT"
    run_claude
    python3 -m pipeline.review check "$DAY" && { echo "review ok (재시도)"; exit 0; }
  fi
fi
echo "오늘 종합 판단 없음 — 장부는 배수 1(반영 없음)로 진행"
exit 1
