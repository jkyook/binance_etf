#!/bin/bash
# site/ 를 Vercel 운영으로 배포. 실패하면(토큰 만료 등) 로그인 토큰을 새로 받아 최대 2번 더 시도한다.
# 사용: deploy/vercel_deploy.sh <site 경로>
SITE="${1:-site}"
command -v vercel >/dev/null 2>&1 || { echo "vercel CLI 없음"; exit 0; }
cd "$SITE" || exit 1
for try in 1 2 3; do
  if OUT="$(vercel deploy --prod --yes 2>&1)"; then
    echo "$OUT" | grep -E "Aliased|Production" | tail -2
    exit 0
  fi
  echo "$OUT" | tail -3
  echo "vercel 배포 실패($try/3) — 토큰 갱신 후 재시도"
  vercel whoami >/dev/null 2>&1   # 저장된 갱신 토큰으로 새 접근 토큰을 받는다
  sleep $((20 * try))
done
echo "vercel 배포 최종 실패 — 다음 정시에 다시 배포됨"
exit 1
