"""dream-etf 운용 한도와 출처. 규칙을 바꿀 때는 이 파일과 README 표를 같이 고친다."""
from __future__ import annotations

from datetime import timedelta, timezone

KST = timezone(timedelta(hours=9))

SLEEVE_ORDER = ["DRAM", "ARTY", "XBI", "TMF"]
EQUITY_SLEEVES = ["DRAM", "ARTY", "XBI"]
HEDGE_SLEEVE = "TMF"

SOURCES = {
    code: "https://dream-%s.vercel.app/data/latest.json" % code.lower()
    for code in SLEEVE_ORDER
}
PAGES = {code: "https://dream-%s.vercel.app/" % code.lower() for code in SLEEVE_ORDER}
SYMBOLS = {code: code + "USDT" for code in SLEEVE_ORDER}

# 상관을 추정할 표본이 없을 때만 쓰는 보수적 가정.
CORR = {
    "DRAM": {"DRAM": 1.0, "ARTY": 0.72, "XBI": 0.32, "TMF": 0.0},
    "ARTY": {"DRAM": 0.72, "ARTY": 1.0, "XBI": 0.38, "TMF": 0.0},
    "XBI": {"DRAM": 0.32, "ARTY": 0.38, "XBI": 1.0, "TMF": 0.0},
    "TMF": {"DRAM": 0.0, "ARTY": 0.0, "XBI": 0.0, "TMF": 1.0},
}

# 위험 추정
LOOKBACK_MONTHS = 36
MIN_MONTHS = 36
HISTORY_START = "1990-01"
# TMF 는 과거 36개월 동안 주식 3종 동일가중과 상관이 이 값보다 낮을 때만 담는다.
HEDGE_CORR_MAX = 0.0

# 한도
MAX_WEIGHT = 0.25
GROSS_CAP = 0.60
TARGET_VOL = 0.10
DUST = 0.005
# 목표와 현재 차이가 지갑의 1%p 미만이면 거래하지 않는다.
REBALANCE_BAND = 0.01

# 분석 가감
TILT_FULL_SCORE = 0.08
TILT_MIN = 0.40
TILT_MAX = 1.60
LIVE_FULL_N = 20
STALE_DAYS = 3

# 펀딩. 위험균등은 네 상품의 샤프가 같다고 보는 배분이라, 펀딩을 그 가정 샤프에서 뺀다.
PRIOR_SHARPE = 0.40
FUNDING_MIN_OBS = 60
FUNDING_FLOOR = -0.05
FUNDING_CAP = 0.25
CARRY_MIN = 0.0
CARRY_MAX = 1.20

# 비용·체결
FEE_ONE_WAY = 0.0004
LIMIT_SLIP = 0.001
MAX_SPREAD_BP = 30.0
MAX_BASIS = 0.05
LIQUIDITY_FRAC = 0.05

# 비교용 점예측 추종 비중. 주문으로 나가지 않는다.
KELLY = 0.20
