# binance_etf

[dream-dram](https://dream-dram.vercel.app/), [dream-arty](https://dream-arty.vercel.app/), [dream-xbi](https://dream-xbi.vercel.app/), [dream-tmf](https://dream-tmf.vercel.app/) 가 매일 내는 전망을 읽어 **dream-etf** 비중을 정하고, 바이낸스 USD-M 트래디파이 무기한에서 그 비중만 맞춥니다.

모니터: 배포 후 `https://dream-etf.vercel.app/`

기본 비중은 최근 36개월 월간 바스켓의 변동성과 상관으로 만든 롱온리 위험균등입니다. TMF는 같은 기간 주식 3종과 상관이 음수일 때만 담습니다. 각 사이트의 6·12개월 전망과 롱 펀딩 비용이 그 비중을 가감하고, 가감된 구성을 예상 변동성 연 10%에 맞게 축소한 것이 주문 비중입니다. 나머지는 현금입니다.

## 규칙 요약

| 항목 | 값 |
|---|---|
| 기본 구성 | 최근 36개월 월간 수익의 롱온리 위험균등(좌표하강 해). 기대수익은 넣지 않음 |
| TMF 조건 | 36개월 상관(TMF, DRAM·ARTY·XBI 동일가중) < 0 일 때만 편입 |
| 전망 가감 | 연 8% 기대를 만점으로 0.4~1.6배. IC ≤ 0 이면 가감을 절반 |
| 펀딩 가감 | (0.40 − 펀딩/변동성) / 0.40, 0~1.2배. 펀딩은 최근 30일 평균(60회 미만이면 받는 펀딩은 0) |
| 방향 | 롱만 |
| 한도 | 예상 변동성 연 10%, 총노출 60%로 같은 비율 축소 → 종목 25% |
| 거래 밴드 | 목표와 보유 차이 < max(최소 주문, 지갑 1%) 이면 거래 안 함. 목표 0은 항상 닫음 |
| 체결 가드 | 스프레드 > 30bp, 마크/ETF 괴리 > 5% 면 늘리는 주문 생략. 주문은 24시간 거래대금의 5% 이하 |
| 비용 | 편도 4bp(종이 장부·검증 공통) |

기각된 점예측 추종 비중은 화면에만 나옵니다. 주문으로 나가지 않습니다.

## 규칙 검증

`pipeline/backtest.py`가 1999년부터 매달 그 시점까지의 36개월만 보고 비중을 다시 정합니다(오늘 비중을 과거에 고정하지 않음). 2026-11 기준:

| 안 | 연수익 | 샤프(rf 0) | 최대낙폭 | 연 회전율 |
|---|---|---|---|---|
| 이전 규칙(반복 승수 위험균등, TMF 항상 편입) | 8.6% | 0.77 | −29.7% | 2.10 |
| 동일가중 4종 | 10.1% | 0.89 | −24.9% | — |
| 현재 규칙 | 12.1% | 0.97 | −22.9% | 0.51 |
| 현재 규칙, 오늘 펀딩 차감 | 11.7% | 0.94 | −23.3% | 0.51 |

한계: 사이트 전망 가감은 과거 기록이 없어 검증에 없습니다. 바스켓에는 생존편향이 있고, TMF 조건의 기준(0)은 두 값 중 고른 것이라 과최적화 여지가 있습니다.

## 코드 구조

| 파일 | 역할 |
|---|---|
| `pipeline/config.py` | 한도·출처·상수 |
| `pipeline/signals.py` | 사이트 전망 파싱, 예측력 점수, 전망·펀딩 배수 |
| `pipeline/risk.py` | 월간 수익, 36개월 변동성·상관, 위험균등, TMF 조건, 한도 |
| `pipeline/backtest.py` | 규칙 검증(walk-forward) |
| `pipeline/factsheet.py` | 공시형 지표, 위험등급 |
| `pipeline/ledger.py` | 종이 장부(거래 밴드 포함) |
| `pipeline/book.py` | 위를 조립해 장부를 만든다. 기존 import 경로 유지 |
| `pipeline/run_daily.py` | 사이트·바이낸스 공개 시세·펀딩 기록을 받아 `latest.json` 작성 |
| `engine/rebalance.py` | 장부 검사, 가드, 주문, 실계좌 기록 |

## 자동 실행

주문은 이 맥의 launchd가 매일 19:30에 처리합니다. 클로드 예약과 GitHub Actions에는 거래 키를 넣지 않습니다.

클로드는 dream-dram, dream-arty, dream-xbi, dream-tmf의 글을 쓰는 쪽입니다. 그 세션은 한도나 종료로 빠질 수 있어 주문 시계로 쓰지 않습니다. dream-etf는 그 사이트가 이미 공개한 `latest.json`만 읽고, 비중은 `pipeline/book.py`가 계산합니다. 이 계산에 클로드나 커서가 다시 들어갈 필요는 없습니다.

GitHub Actions는 키 없이 분석 기록만 커밋할 수 있습니다. 주문 키가 원격 러너에 있으면 저장소 권한과 주문 권한이 한곳에 모입니다. 그래서 주문은 BFut의 `.env`를 이 맥에서만 읽습니다. 키는 이 저장소로 복사하지 않습니다.

```bash
bash deploy/install_launchd.sh
```

등록된 작업은 `deploy/run_daily_local.sh` 입니다. 분석, 네 심볼 실주문, `data/` 푸시, `vercel deploy`를 순서대로 합니다. 푸시나 배포가 실패해도 주문 결과 코드는 유지됩니다. 로그는 `~/Library/Logs/dream-etf/` 입니다.

같은 설치 스크립트가 매시 05분 `deploy/run_live_report.sh` 도 등록합니다. 주문 없이 네 심볼의 실현·평가손익, 펀딩, 수수료, 체결 내역을 읽어 모니터의 「실계좌 성과」에 올리고 배포만 합니다(커밋은 19:30 실행 때). 계좌를 다른 거래와 같이 쓰므로 손익은 네 심볼만 셉니다. 이 저장소는 공개라 금액과 체결이 사이트에 그대로 보입니다. 주문번호는 넣지 않습니다.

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

- `data/archive/YYYY-MM-DD/*.json` — 판단에 쓴 필드만 자른 원본(1990년 이후 월간 바스켓 포함)
- `data/archive/YYYY-MM-DD/marks.json` — 마크·펀딩 기록·거래대금·스프레드. `--offline` 재실행에 쓰임
- `data/snapshots/YYYY-MM-DD.json` — 그날의 결정
- `data/ledger.json` — 종이 평가액
- `site/data/latest.json` — 모니터가 읽는 파일. `live` 에 실계좌 요약(비중 %·사유·체결률·슬리피지)만
- `state/live/YYYY-MM-DD.json` — 실계좌 원본(잔고·수량·주문 응답). **커밋하지 않음**(`.gitignore`)

같은 날짜를 다시 돌리면 그날 행을 교체합니다. 손익은 전일 명목을 바이낸스 마크(없으면 ETF 가격)로 평가하고, 밴드를 넘는 슬리브만 바꾸며 수수료를 뺍니다. 현금 이자는 0으로 둡니다.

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
- 비중은 `max(지갑, 130 USDT)` 기준금액에 곱합니다(`ETF_SIZING_USDT`로 변경). 선물이라 명목이 지갑보다 커질 수 있어, 기준금액 × 총노출 한도 60%가 지갑 × 레버리지의 95%를 넘으면 주문하지 않습니다.
- 레버리지는 심볼당 2배를 요청합니다(`ETF_LEVERAGE`, 1~3). 계좌 전체 명목은 기준금액의 약 30%라 실질 노출은 지갑의 1배 안팎입니다. TMF 상품 자체의 3배는 따로 있습니다.
- 헤지 모드 계좌는 거부합니다. 모드를 자동으로 바꾸지 않습니다.
- 주문은 마크 ±0.1% 지정가 IOC입니다.
- 장부 날짜가 오늘이 아니거나 종목 25%·총노출 60%·숏 금지를 어기면 실주문을 거부합니다.
- 저장소 루트에 `HALT` 파일을 두거나 `ETF_HALT=1` 이면 주문하지 않고 기록만 남깁니다.
- 지갑이 작아 목표가 최소 주문(5 USDT)에 못 미치면 그 슬리브는 건너뜁니다. 필요한 지갑 크기는 모니터 실계좌 카드에 나옵니다.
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
