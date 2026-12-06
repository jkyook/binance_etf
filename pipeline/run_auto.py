"""하루 한 번: 일곱 사이트 전망을 읽고, BFut 키로 바이낸스 선물 비중을 맞춘다.

클로드나 커서는 이 단계에 들어오지 않는다. 전망 문장은 이미 공개된
dream 사이트의 latest.json 이고, 비중과 주문은 이 저장소의 규칙이다.
"""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.credentials import load_binance_env  # noqa: E402
from engine.live_report import run as live_report  # noqa: E402
from engine.rebalance import run as rebalance  # noqa: E402
from pipeline.run_daily import run as refresh  # noqa: E402


def main() -> None:
    path = load_binance_env(override=True)
    os.environ["ETF_MODE"] = "live"
    os.environ["ETF_LIVE_CONFIRM"] = "YES"
    print("키 파일을 읽었습니다. 값은 출력하지 않습니다.")
    print(os.path.basename(os.path.dirname(path)) + "/" + os.path.basename(path))
    refresh(offline=False)
    rebalance(live=True)
    live_report()


if __name__ == "__main__":
    main()
