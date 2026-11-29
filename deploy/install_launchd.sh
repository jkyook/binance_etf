#!/bin/bash
# 로그인 중인 사용자 세션에 19:30 작업을 등록한다. 맥이 그 시각에 깨어 있어야 한다.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LABEL="com.jkyook.dream-etf"
DEST="${HOME}/Library/LaunchAgents/${LABEL}.plist"
DOMAIN="gui/$(id -u)"
mkdir -p "${HOME}/Library/LaunchAgents" "${HOME}/Library/Logs/dream-etf"
sed -e "s#__ROOT__#${ROOT}#g" -e "s#__HOME__#${HOME}#g" "${ROOT}/deploy/com.jkyook.dream-etf.plist" > "$DEST"
chmod 644 "$DEST"
chmod +x "${ROOT}/deploy/run_daily_local.sh"
launchctl bootout "${DOMAIN}/${LABEL}" 2>/dev/null || true
launchctl bootstrap "$DOMAIN" "$DEST"
launchctl enable "${DOMAIN}/${LABEL}"
echo "registered ${DEST}"
echo "next run 19:30 local, log ${HOME}/Library/Logs/dream-etf/daily.log"
