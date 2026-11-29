# binance_etf

[dream-dram](https://dream-dram.vercel.app/), [dream-arty](https://dream-arty.vercel.app/), [dream-xbi](https://dream-xbi.vercel.app/), [dream-tmf](https://dream-tmf.vercel.app/) 가 매일 내는 전망을 읽어 **dream-etf** 비중을 정하고, 바이낸스 USD-M 트래디파이 무기한에서 그 비중만 맞춥니다.

모니터: 배포 후 `https://dream-etf.vercel.app/`

네 사이트의 6개월·12개월 기대수익은 범위가 매우 넓고, 표본외 IC는 0 근처이거나 음수인 날이 많습니다. 실전 채점 건수도 아직 0입니다. 그래서 이 장부는 점예측을 사지 않습니다. 예측력을 깎아 연 2% 문턱을 넘긴 슬리브만, 변동성 한도 안에서 보유합니다. 오늘 그 조건을 통과하지 못하면 스탠스는 **관망(현금)** 입니다. 그것이 버그 난 빈 포트폴리오가 아니라 규칙의 결과입니다.

## 규칙 요약

| 항목 | 값 |
|---|---|
| 시계 | 6개월 복리 연율 65% + 12개월 기대 35%. 3년·5년은 쓰지 않음 |
| 예측력 | 앙상블 IC ≤ 0 이면 그 슬리브 신호 0. 플러스여도 반영 ≤ 35% |
| 추가 삭감 | 예측 수준이 실현과 어긋남, 80% 구간 적중 이탈, 실전 채점 20건 미만이면 반감 |
| 문턱 | 깎은 연 기대의 절대값이 2%(양수 펀딩이 있으면 더함)보다 작으면 거래 안 함 |
| 방향 | 롱만. TMF(약 3배) 포함해 숏 없음 |
| 한도 | 종목 25%, 총노출 60%, 예상 변동성 연 10% |
| 비용 | 종이 장부는 변동 명목에 4bp |

기각된 점예측 추종 비중은 화면에만 나옵니다. 주문으로 나가지 않습니다.

업황 문장과 산업 점수는 맥락입니다. IC가 없는 신호를 살리는 데는 쓰지 않습니다.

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

Vercel 프로젝트 `dream-etf` 의 Root Directory 는 `site` 입니다. 이 계정에는 GitHub 로그인 연결이 아직 없어, 저장소 푸시가 사이트를 자동으로 다시 배포하지는 않습니다. 분석을 갱신한 뒤에는 사이트를 다시 올립니다.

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
