#!/bin/bash
# 매일 07:00 KST: 독립 종합 판단. 바이낸스 키를 읽지 않고 주문하지 않는다.
# 클로드가 판단 파일을 못 쓰면 커서 에이전트가 같은 프롬프트로 작성한다.
# 판단이 생기면 site/data/latest.json 카드에 반영하고 사이트를 배포한다.
# 16:00 장부(run_daily_local.sh)가 같은 파일을 다시 읽어 비중을 계산하고 커밋한다.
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

PROMPT="$(sed "s/{{DATE}}/$DAY/g" prompts/review.md)"

publish_site() {
  python3 -m pipeline.review publish "$DAY" || return 1
  bash "$ROOT/deploy/vercel_deploy.sh" "$ROOT/site"
}

run_claude() {
  perl -e 'alarm shift; exec @ARGV' 1800 claude -p "$PROMPT" \
    --allowedTools "WebSearch" "WebFetch" "Read" "Glob" "Grep" "Edit(/${ROOT}/data/review/**)" "Bash(python3 -m pipeline.review check:*)" \
    --permission-mode dontAsk --output-format text 2>&1 | tee "$OUT"
}

run_cursor() {
  if agent status 2>&1 | grep -q "Not logged in"; then
    echo "커서 CLI 로그인 없음. 터미널에서 agent login 한 번 하면 다음부터 자동으로 판단합니다."
    return 1
  fi
  local extra
  extra="$(cat <<EOF

클로드 자동 실행이 실패했다. 위 규칙 그대로 data/review/${DAY}.json 만 작성하고
python3 -m pipeline.review check ${DAY} 를 통과시킨 뒤 끝낸다. 다른 파일은 수정하지 않는다.
EOF
)"
  perl -e 'alarm shift; exec @ARGV' 1800 \
    agent -p --force --trust --workspace "$ROOT" --output-format text "${PROMPT}${extra}" \
    2>&1 | tee "$LOGDIR/review_cursor_$DAY.out"
}

finish_ok() {
  echo "review ok $(date '+%T') ($1)"
  publish_site
  exit $?
}

run_claude
if python3 -m pipeline.review check "$DAY"; then
  finish_ok claude
fi

echo "클로드 판단 없음 — 커서로 작성"
run_cursor || true
if python3 -m pipeline.review check "$DAY"; then
  finish_ok cursor
fi

# 사용 한도에 막혔고 16:00 장부 전(15:50)에 풀리면 한 번 더. 아니면 오늘은 판단 없이(배수 1) 장부가 돈다.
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
deadline = now.replace(hour=15, minute=50, second=0, microsecond=0)
print(int((at - now).total_seconds()) if now < at <= deadline else -1)
PYEOF
)"
  if [[ "$WAIT" -gt 0 ]]; then
    echo "사용 한도 — ${WAIT}초 뒤 재시도"
    sleep "$WAIT"
    run_claude
    python3 -m pipeline.review check "$DAY" && finish_ok "claude-retry"
  fi
fi
echo "오늘 종합 판단 없음 — 장부는 배수 1(반영 없음)로 진행"
exit 1
