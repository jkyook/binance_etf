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

## 매일

로컬:

```bash
python pipeline/run_daily.py
```

자동 커밋용 워크플로는 `deploy/daily.yml` 에 있습니다. 19:30 KST에 같은 스크립트를 돌리고 `data/` 를 푸시합니다. GitHub에 올리려면 토큰에 `workflow` 권한이 있어야 합니다.

```bash
gh auth refresh -h github.com -s workflow
mkdir -p .github/workflows
cp deploy/daily.yml .github/workflows/daily.yml
git add .github/workflows/daily.yml
git commit -m "ci: run the daily dream-etf review"
git push
```

Vercel이 이 저장소를 `site` 루트로 연결해 두면, 이 푸시 때 모니터도 다시 배포됩니다.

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

기본은 종이입니다. 계정에 주문을 넣지 않습니다.

```bash
cp .env.example .env
python -m engine.rebalance
```

실주문은 세 가지가 모두 있어야 합니다.

```bash
ETF_MODE=live ETF_LIVE_CONFIRM=YES python -m engine.rebalance --live
```

- 심볼은 네 개뿐입니다. 다른 포지션은 보지 않고 닫지도 않습니다.
- 레버리지는 1배만 요청합니다. TMF 상품 자체의 3배는 따로 있습니다.
- 헤지 모드 계좌는 거부합니다. 모드를 자동으로 바꾸지 않습니다.
- 주문은 마크 ±0.1% 지정가 IOC입니다.
- 한 번에 `ETF_MAX_ORDER_USDT`(기본 500)를 넘는 주문은 보내지 않고 중단합니다.
- API 키는 선물 거래만, 출금 없이, IP 제한을 거세요. `.env` 는 커밋하지 않습니다.

종이 장부와 실계좌는 자동으로 붙지 않습니다. 실주문을 켠 뒤의 체결과 슬리피지는 거래소 기록이 기준입니다.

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
