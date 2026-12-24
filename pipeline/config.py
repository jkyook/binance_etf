"""dream-etf 운용 한도와 출처. 규칙을 바꿀 때는 이 파일과 README 표를 같이 고친다."""
from __future__ import annotations

from datetime import timedelta, timezone

KST = timezone(timedelta(hours=9))

# XLE 는 2026-12-01 분산 슬리브로 편입(tools/diversifier_scan.py). 그 이전 장부·스냅샷은 4종 기록 그대로 둔다.
# XAU(금, 바이낸스 XAUUSDT)는 2026-12-03 편입. 주식과 상관이 낮은 일반 슬리브(헤지 조건 없음), 분석은 dream-xau.vercel.app(저장소·Vercel 프로젝트 이름은 dream_gold/dream-gold, dream-gold.vercel.app 은 남의 사이트).
# BTC(비트코인, 바이낸스 BTCUSDT)는 2026-12-06 편입. 분석은 dream-btc.vercel.app(저장소 dream_btc). 주식 슬리브로 세지 않는 일반 슬리브.
# XLP(필수소비재, 분석 dream-xlp.vercel.app)는 2026-12-24 편입. 바이낸스에 XLP 무기한이 없어
# KO 50·WMT 25·COST 25 세 무기한으로 대신 담는다(SLEEVE_LEGS). XLP 와 10년 월수익 상관 0.89, 추적오차 연 6.8%.
SLEEVE_ORDER = ["DRAM", "ARTY", "XBI", "XLE", "XLP", "XAU", "BTC", "TMF"]
# 이력이 다른 슬리브보다 늦게 시작하는 슬리브(BTC 2014-09~). 공통 월 계산에서 빼고, 시작 전 달은
# 수익 0·비중 0으로 둔다(36개월 창이 다 차야 위험균등에 들어간다). 그래야 검증 기간이 1999년부터 유지된다.
LATE_SLEEVES = ["BTC"]
EQUITY_SLEEVES = ["DRAM", "ARTY", "XBI", "XLE", "XLP"]
HEDGE_SLEEVE = "TMF"

SOURCES = {
    code: "https://dream-%s.vercel.app/data/latest.json" % code.lower()
    for code in SLEEVE_ORDER
}
PAGES = {code: "https://dream-%s.vercel.app/" % code.lower() for code in SLEEVE_ORDER}
# 조건부 시장 헤지(2026-12-05). 상품(슬리브)이 아니라 덮어씌우는 숏이다.
# 직전 완료 월 기준 SPY 10개월 수익이 음수면 주식 슬리브(EQUITY_SLEEVES) 비중 합 × 비율만큼 SPYUSDT 를 숏한다.
# 2003-10~2026-11 백테스트(롱만 대비): 샤프 1.20→1.32, 최대낙폭 −27.7%→−21.9%, 연수익 17.5%→17.4%.
# 기간 6·8·10·12개월 × 비율 0.5·1.0 모두 샤프 개선(개선은 2008년 같은 큰 하락장에 몰림). 숏 펀딩은 받는다.
MARKET_HEDGE = "SPY"
MARKET_HEDGE_YAHOO = "SPY"
MARKET_HEDGE_LOOKBACK = 10
MARKET_HEDGE_RATIO = 1.0
# 추세 이탈(2026-12-06~): 직전 완료 월까지 이 기간 수익이 마이너스인 슬리브는 0(현금). 0 이면 끈다. pipeline/trend.py
TREND_EXIT_LOOKBACK = 10
# 추세 이탈 하한(2026-12-06~): 이탈해도 0 대신 이 비중(위험균등 비중이 더 작으면 그 값)을 남기고 나머지는 현금.
# 지수 대용 2003-10~2026-11: 0→2.5% 연 8.6%→9.1%, 샤프 0.95→0.98, 최대낙폭 −11.7%→−13.6%. 5% 이상은 낙폭만 커져 쓰지 않음. 0 이면 완전 이탈.
TREND_EXIT_FLOOR = 0.025
# 깊은 하락 뒤 조기 재진입(2026-12-06~ 켬): 주식 슬리브가 10개월 수익 ≤ −DEPTH 로 깊게 빠졌는데
# 직전 FAST 개월 수익이 플러스로 돌아서면 추세 이탈을 풀어 다시 담는다. SPY 헤지는 그대로(10개월 규칙).
# 지수 대용 2003-10~2026-11: DEPTH 0.20·FAST 3 → 연 8.3%→8.6%, 샤프 0.92→0.95, 최대낙폭 −13.4%→−11.7%(켜진 달 16).
# 개선은 작다(노이즈 수준). 0 이면 끈다. VIX·SPY 낙폭 기반 재진입·헤지 해제는 2008년 낙폭 −24% 로 나빠 쓰지 않음.
TREND_REENTRY_DEPTH = 0.20
TREND_REENTRY_FAST = 3
# 금리 추세 조건(2026-12-06~): 10년물이 직전 완료 월까지 12개월 +0.25%p 이상 오르면 TMF 위험 예산 0. LOOKBACK 0 이면 끔. pipeline/rates.py
RATE_GATE_YAHOO = "^TNX"
RATE_GATE_LOOKBACK = 12
RATE_GATE_RISE = 0.25
TRADE_ORDER = SLEEVE_ORDER + [MARKET_HEDGE]
# 여러 계약으로 나눠 담는 슬리브: (계약 이름, 슬리브 비중 안의 몫). 몫의 합은 1.
SLEEVE_LEGS = {"XLP": [("KO", 0.50), ("WMT", 0.25), ("COST", 0.25)]}
# 묶음 가격 = LEG_REF_PRICE × Σ 몫 × 마크 ÷ 기준가. 기준가는 2026-12-23 종가로 고정한다(장부가 하루 수익을 이 비율로 잰다).
# 구성 종목이 액면분할하면 그 종목 기준가도 같은 비율로 나눠야 한다.
LEG_REF = {"KO": 93.59, "WMT": 123.35, "COST": 1046.57}
LEG_REF_PRICE = {"XLP": 88.37}
LEG_PARENT = {leg: code for code, rows in SLEEVE_LEGS.items() for leg, _ in rows}


def legs_of(code):
    """슬리브 → [(바이낸스 심볼, 몫)]. 보통 슬리브는 자기 계약 하나."""
    return [(leg + "USDT", share) for leg, share in SLEEVE_LEGS.get(code, [(code, 1.0)])]


# 표시용 이름. 여러 계약이면 주문 심볼이 아니므로 주문·시세에는 legs_of / TRADE_SYMBOLS 를 쓴다.
SYMBOLS = {code: "+".join(sym for sym, _ in legs_of(code)) for code in TRADE_ORDER}
TRADE_SYMBOLS = [sym for code in TRADE_ORDER for sym, _ in legs_of(code)]

# 상관을 추정할 표본이 없을 때만 쓰는 보수적 가정.
CORR = {
    "DRAM": {
        "DRAM": 1.0,
        "ARTY": 0.72,
        "XBI": 0.32,
        "XLE": 0.30,
        "XLP": 0.15,
        "XAU": 0.05,
        "BTC": 0.35,
        "TMF": 0.0,
    },
    "ARTY": {
        "DRAM": 0.72,
        "ARTY": 1.0,
        "XBI": 0.38,
        "XLE": 0.30,
        "XLP": 0.25,
        "XAU": 0.05,
        "BTC": 0.40,
        "TMF": 0.0,
    },
    "XBI": {
        "DRAM": 0.32,
        "ARTY": 0.38,
        "XBI": 1.0,
        "XLE": 0.30,
        "XLP": 0.30,
        "XAU": 0.05,
        "BTC": 0.30,
        "TMF": 0.0,
    },
    "XLE": {
        "DRAM": 0.30,
        "ARTY": 0.30,
        "XBI": 0.30,
        "XLE": 1.0,
        "XLP": 0.30,
        "XAU": 0.15,
        "BTC": 0.15,
        "TMF": 0.0,
    },
    "XLP": {
        "DRAM": 0.15,
        "ARTY": 0.25,
        "XBI": 0.30,
        "XLE": 0.30,
        "XLP": 1.00,
        "XAU": 0.10,
        "BTC": 0.10,
        "TMF": 0.10,
    },
    "XAU": {
        "DRAM": 0.05,
        "ARTY": 0.05,
        "XBI": 0.05,
        "XLE": 0.15,
        "XLP": 0.10,
        "XAU": 1.0,
        "BTC": 0.15,
        "TMF": 0.20,
    },
    "BTC": {
        "DRAM": 0.35,
        "ARTY": 0.40,
        "XBI": 0.30,
        "XLE": 0.15,
        "XLP": 0.10,
        "XAU": 0.15,
        "BTC": 1.0,
        "TMF": 0.0,
    },
    "TMF": {
        "DRAM": 0.0,
        "ARTY": 0.0,
        "XBI": 0.0,
        "XLE": 0.0,
        "XLP": 0.10,
        "XAU": 0.20,
        "BTC": 0.0,
        "TMF": 1.0,
    },
}
# 실현 가격(track.py) 야후 티커. 코드와 다른 것만.
YAHOO_PRICE = {"XAU": "GC=F", "BTC": "BTC-USD"}

# 위험 추정
LOOKBACK_MONTHS = 36
MIN_MONTHS = 36
HISTORY_START = "1990-01"
# TMF 는 과거 36개월 주식 슬리브(EQUITY_SLEEVES) 동일가중과의 상관으로 위험 예산을 점진적으로 준다.
# 상관 ≤ HEDGE_CORR_FULL 이면 다른 슬리브와 같은 예산(100%), ≥ HEDGE_CORR_ZERO 면 0, 사이는 직선.
# 0 한 점에서 켜고 끄면 추정 잡음에 TMF 가 들락날락해 회전이 늘어난다(2026-11-30 리뷰).
HEDGE_CORR_FULL = -0.20
HEDGE_CORR_ZERO = 0.10

# 한도
# MAX_WEIGHT(2026-12-13 재도입): 가감 뒤 한 슬리브가 몰리는 것을 막는다. 넘는 분은 현금(재분배 없음).
# GROSS_CAP/TARGET_VOL=1.0 이면 총노출·변동성 축약은 끔. 과거 실계좌·가상장부 히스토리는 이어진다.
MAX_WEIGHT = 0.25
GROSS_CAP = 1.0
TARGET_VOL = 1.0
DUST = 0.005
# 목표와 현재 차이가 지갑의 1%p 미만이면 거래하지 않는다.
REBALANCE_BAND = 0.01
# 장부에서 기준금액×비중이 이 값 미만이면 목표 0(체결 불가 목표 제거). 거래소 값이 더 크면 주문이 다시 막는다.
# BTCUSDT 최소 주문은 보통 50 USDT. 추세 이탈 하한 2.5%×SIZING 1000=25 USDT 는 여기 걸려 0이 된다.
DEFAULT_MIN_NOTIONAL = {
    "DRAM": 5.0,
    "ARTY": 5.0,
    "XBI": 5.0,
    "XLE": 5.0,
    "XLP": 20.0,  # 가장 작은 몫 25% 가 5 USDT 이상이어야 세 계약이 다 체결된다
    "XAU": 5.0,
    "BTC": 50.0,
    "TMF": 5.0,
    "SPY": 5.0,
}

# 분석 가감
TILT_FULL_SCORE = 0.08
TILT_MIN = 0.40
TILT_MAX = 1.60
LIVE_FULL_N = 20

# 독립 종합 판단(data/review, 07:00 클로드, 실패 시 커서). 위험균등 비중에 곱하는 가감 배수의 범위와 반영 강도.
# 판단 자체의 실전 기록이 쌓이기 전에는 절반만 반영한다(1.2 → 1.1). 기록상 순위 IC 가 0 이하면 반영하지 않는다.
REVIEW_MIN = 0.60
REVIEW_MAX = 1.30
REVIEW_WEIGHT = 0.50
REVIEW_FULL_N = 12
# 사이트 전망 실전 채점(pipeline/track.py) 기준 기간(거래일). 1개월.
TRACK_H = 21
# 기대수익의 사전값(장기 평균). 예측력(skill)이 0이면 전망 대신 이 값을 기대로 둔다: mu = prior + skill × (전망 − prior).
# 바스켓은 지금 구성종목으로 과거를 재현해 살아남은 종목 편향이 있으므로 장기 연복리의 절반만 쓰고 0~15%로 자른다.
PRIOR_HAIRCUT = 0.50
PRIOR_MIN = 0.0
PRIOR_MAX = 0.15
PRIOR_MIN_MONTHS = 120
STALE_DAYS = 3

# 펀딩. 위험균등은 상품들의 샤프가 같다고 보는 배분이라, 펀딩을 그 가정 샤프에서 뺀다.
PRIOR_SHARPE = 0.40
FUNDING_MIN_OBS = 60
FUNDING_FLOOR = -0.05
FUNDING_CAP = 0.25
CARRY_MIN = 0.0
CARRY_MAX = 1.20

# 실계좌 크기. 비중은 max(지갑, SIZING_FLOOR_USDT)에 곱한다. 선물이라 명목이 지갑보다 커질 수 있어
# 기준금액 × 총노출이 지갑 × 레버리지의 95%를 넘으면 기준금액만 낮춘다(성과 히스토리는 유지).
SIZING_FLOOR_USDT = 100.0
# 2026-12-03: 운용 규모 1000 USDT, 심볼 레버리지 5배(사용자 지정, 코드 허용 1~5배).
# Multi-Assets 모드라 USDC·FDUSD 까지 증거금(totalMarginBalance)이고, 상한은 증거금 × 레버리지 × 95%
# (증거금 약 331 × 5 × 95% ≈ 1570 이라 1000 그대로). 계좌 실질 레버리지는 (1000 + 다른 포지션) / 증거금 ≈ 3배.
SIZING_USDT = 1000.0
LIVE_LEVERAGE = 5

# 비용·체결
FEE_ONE_WAY = 0.0004
LIMIT_SLIP = 0.001
MAX_SPREAD_BP = 30.0
MAX_BASIS = 0.05
LIQUIDITY_FRAC = 0.05

# 비교용 점예측 추종 비중. 주문으로 나가지 않는다.
KELLY = 0.20
