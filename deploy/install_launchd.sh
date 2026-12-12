#!/bin/bash
# 로그인 중인 사용자 세션에 두 작업을 등록한다. 맥이 그 시각에 깨어 있어야 한다.
#   com.jkyook.dream-etf         매일 16:00 분석·주문·기록·배포
#   com.jkyook.dream-etf-report  매시 05분 실계좌 손익만 갱신·배포(주문 없음)
#   com.jkyook.dream-etf-review  매일 07:00 독립 종합 판단(클로드, 실패 시 커서, 키 없음)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DOMAIN="gui/$(id -u)"
mkdir -p "${HOME}/Library/LaunchAgents" "${HOME}/Library/Logs/dream-etf"
chmod +x "${ROOT}/deploy/run_daily_local.sh" "${ROOT}/deploy/run_live_report.sh" "${ROOT}/deploy/run_review.sh"
for LABEL in com.jkyook.dream-etf com.jkyook.dream-etf-report com.jkyook.dream-etf-review; do
  DEST="${HOME}/Library/LaunchAgents/${LABEL}.plist"
  sed -e "s#__ROOT__#${ROOT}#g" -e "s#__HOME__#${HOME}#g" "${ROOT}/deploy/${LABEL}.plist" > "$DEST"
  chmod 644 "$DEST"
  launchctl bootout "${DOMAIN}/${LABEL}" 2>/dev/null || true
  launchctl bootstrap "$DOMAIN" "$DEST"
  launchctl enable "${DOMAIN}/${LABEL}"
  echo "registered ${DEST}"
done
echo "review 07:00, daily 16:00, report every hour at :05, logs ${HOME}/Library/Logs/dream-etf/"
