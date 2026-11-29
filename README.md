# binance_etf

[dream-dram](https://dream-dram.vercel.app/), [dream-arty](https://dream-arty.vercel.app/), [dream-xbi](https://dream-xbi.vercel.app/), [dream-tmf](https://dream-tmf.vercel.app/) 가 매일 내는 전망을 읽어 **dream-etf** 비중을 정하고, 바이낸스 USD-M 트래디파이 무기한에서 그 비중만 맞춥니다.

모니터: 배포 후 `https://dream-etf.vercel.app/`

기본 비중은 2016년 이후 월간 바스켓의 변동성과 상관으로 만든 롱온리 위험균등입니다. 각 사이트의 6·12개월 전망은 그 비중을 0.4~1.6배에서만 가감합니다. 표본외 IC가 약하면 가감 폭을 줄이고, 점예측 자체를 포트폴리오로 쓰지 않습니다. 가감된 구성을 예상 변동성 연 10%에 맞게 축소한 것이 주문 비중이고, 나머지는 현금입니다.

## 규칙 요약

| 항목 | 값 |
|---|---|
| 기본 구성 | 2016-01 이후 월간 수익의 롱온리 위험균등. 기대수익은 넣지 않음 |
| 분석 가감 | 연 8% 기대를 만점으로 0.4~1.6배. IC ≤ 0 이면 가감을 절반 |
| 헤지 점검 | 기간 수익이 음수이고 평균 상관이 -0.05보다 높으면 비중을 추가 축소 |
| 방향 | 롱만 |
| 한도 | 종목 25%, 총노출 60%, 예상 변동성 연 10% |
| 비용 | 종이 장부는 변동 명목에 4bp |

기각된 점예측 추종 비중은 화면에만 나옵니다. 주문으로 나가지 않습니다.

## 자동 실행

주문은 이 맥의 launchd가 매일 19:30에 처리합니다. 클로드 예약과 GitHub Actions에는 거래 키를 넣지 않습니다.

클로드는 dream-dram, dream-arty, dream-xbi, dream-tmf의 글을 쓰는 쪽입니다. 그 세션은 한도나 종료로 빠질 수 있어 주문 시계로 쓰지 않습니다. dream-etf는 그 사이트가 이미 공개한 `latest.json`만 읽고, 비중은 `pipeline/book.py`가 계산합니다. 이 계산에 클로드나 커서가 다시 들어갈 필요는 없습니다.

GitHub Actions는 키 없이 분석 기록만 커밋할 수 있습니다. 주문 키가 원격 러너에 있으면 저장소 권한과 주문 권한이 한곳에 모입니다. 그래서 주문은 BFut의 `.env`를 이 맥에서만 읽습니다. 키는 이 저장소로 복사하지 않습니다.

```bash
bash deploy/install_launchd.sh
```

등록된 작업은 `deploy/run_daily_local.sh` 입니다. 분석, 네 심볼 실주문, `data/` 푸시, `vercel deploy`를 순서대로 합니다. 푸시나 배포가 실패해도 주문 결과 코드는 유지됩니다. 로그는 `~/Library/Logs/dream-etf/` 입니다.

맥이 19:30에 잠들어 있으면 그 회차는 실행되지 않습니다. 항상 켜 둘 수 없으면 같은 스크립트를 상시 서버로 옮기면 됩니다.

수동으로 한 번만:

```bash
python3 pipeline/run_auto.py
```

키 없는 기록만 GitHub에서 돌리고 싶을 때의 초안은 `deploy/daily.yml` 입니다. 주문은 그 파일에 없습니다. 원격에 올리려면 토큰에 `workflow` 권한이 필요합니다.

```bash
python pipeline/run_daily.py
python -m unittest tests.test_book
```

저장되는 것:

- `data/archive/YYYY-MM-DD/*.json` — 판단에 쓴 필드만 자른 원본
- `data/snapshots/YYYY-MM-DD.json` — 그날의 결정
- `data/ledger.json` — 종이 평가액
- `site/data/latest.json` — 모니터가 읽는 파일

같은 날짜를 다시 돌리면 그날 행을 교체합니다. 손익은 전일 명목을 바이낸스 마크(없으면 ETF 가격)로 평가하고, 비중을 바꿀 때 수수료를 뺍니다. 현금 이자는 0으로 둡니다.

## 주문

예약 작업은 `pipeline/run_auto.py`가 BFut 키로 실주문을 넣습니다. 키 없이 미리만 보려면:

```bash
python -m engine.rebalance
```

직접 실주문을 넣을 때는 환경 변수 두 개가 더 있어야 합니다.

```bash
ETF_MODE=live ETF_LIVE_CONFIRM=YES python -m engine.rebalance --live
```

- 심볼은 네 개뿐입니다. 다른 포지션은 보지 않고 닫지도 않습니다.
- 레버리지는 1배만 요청합니다. TMF 상품 자체의 3배는 따로 있습니다.
- 헤지 모드 계좌는 거부합니다. 모드를 자동으로 바꾸지 않습니다.
- 주문은 마크 ±0.1% 지정가 IOC입니다.
- `ETF_MAX_ORDER_USDT`가 없으면 수동 실행은 500 USDT, 예약 실주문은 지갑의 30%에서 멈춥니다.
- 키는 `BFUT_ENV`(기본 `../BFut/.env`)에서만 읽습니다. 이 저장소에 복사하지 않습니다.

오늘 목표가 현금이면 네 종목 수량이 최소 주문 미만이라 신규 주문은 나가지 않습니다. 이미 그 네 종목 포지션이 있으면 목표에 맞게 줄입니다.

## 모니터

프로덕션: https://dream-etf.vercel.app/

배포는 `site` 디렉터리에서 합니다. 이 계정에는 GitHub 로그인 연결이 아직 없어, 저장소 푸시가 사이트를 자동으로 다시 배포하지는 않습니다. 분석을 갱신한 뒤에는 사이트를 다시 올립니다.

```bash
python pipeline/run_daily.py
cd site && vercel deploy --prod --yes
```

Vercel 대시보드에서 GitHub 계정을 연결하면 이후 푸시가 `site` 를 배포합니다.

## 테스트

```bash
python -m unittest tests.test_book
```

Python 3.8 이상, 외부 패키지 없음.
