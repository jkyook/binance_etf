# binance_etf

dream-dram / dream-arty / dream-xbi / dream-tmf 의 일일 전망으로 만드는 포트폴리오 `dream-etf`.
바이낸스 USD-M 트래디파이 무기한(DRAMUSDT, ARTYUSDT, XBIUSDT, TMFUSDT)만 다룬다.

- 배분 규칙: `pipeline/book.py`. 점예측을 그대로 사지 않는다.
- 일일 갱신: `python pipeline/run_daily.py` → `data/` 와 `site/data/latest.json`
- 자동 실행 초안: `deploy/daily.yml` (`.github/workflows/` 로 복사해야 Actions가 돈다. `workflow` 스코프 필요)
- 모니터: `site/` (Vercel 프로젝트 루트)
- 주문: 매일 19:30 launchd → `pipeline/run_auto.py`. 키는 `../BFut/.env` 만. 클로드 예약과 GitHub Actions에는 키를 넣지 않는다.
- 수동 종이 주문: `python -m engine.rebalance`. 실주문은 `ETF_MODE=live`, `ETF_LIVE_CONFIRM=YES`, `--live`.
- 테스트: `python -m unittest tests.test_book`
- 시크릿은 `.env` 에만. 커밋하지 않는다.
