# binance_etf

dream-dram / dream-arty / dream-xbi / dream-xle / dream-xau(dream_gold) / dream-btc / dream-tmf 의 일일 전망으로 만드는 포트폴리오 `dream-etf`.
바이낸스 USD-M 트래디파이 무기한(DRAMUSDT, ARTYUSDT, XBIUSDT, XLEUSDT, XAUUSDT, BTCUSDT, TMFUSDT, 시장 헤지 SPYUSDT)만 다룬다.
종목 상한 `MAX_WEIGHT=0.25`, 체결 불가 목표 제거(`drop_untradeable` + `DEFAULT_MIN_NOTIONAL`).

- 배분 규칙: `pipeline/` (config → signals / risk → book). 상수는 `pipeline/config.py` 한곳. 점예측을 그대로 사지 않는다.
- 규칙을 바꾸면 `pipeline/backtest.py` 검증 수치(README 표)도 다시 확인한다.
- 일일 갱신: `python pipeline/run_daily.py` → `data/` 와 `site/data/latest.json`
- 주문: 매일 16:00 launchd → `pipeline/run_auto.py`. 키는 `../BFut/.env` 만. 클로드 예약과 GitHub Actions에는 키를 넣지 않는다.
- 수동 종이 주문: `python -m engine.rebalance`. 실주문은 `ETF_MODE=live`, `ETF_LIVE_CONFIRM=YES`, `--live`. 멈춤은 `HALT` 파일.
- 공개 저장소: 주문번호·원시 API 응답은 `state/`(gitignore)에만. 사이트에는 운용 기준금액·투자명목·손익(USDT)·보유 수량까지 공개한다
  (`engine/live_report.public_view`, 원본은 `state/live_book_full.json`).
- 배포: `site/` 에서 `vercel deploy --prod --yes`. 저장소 루트에서 배포하지 않는다.
- Python 3.8 호환(`from __future__ import annotations`, PEP604·match·removeprefix 금지).
- 테스트: `python -m unittest tests.test_book`
- 시크릿은 `.env` 에만. 커밋하지 않는다.
