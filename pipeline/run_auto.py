"""하루 한 번: 여덟 사이트 전망을 읽고, BFut 키로 바이낸스 선물 비중을 맞춘다.

클로드나 커서는 이 단계에 들어오지 않는다. 전망 문장은 이미 공개된
dream 사이트의 latest.json 이고, 비중과 주문은 이 저장소의 규칙이다.
"""
from __future__ import annotations

import os
import sys
import time
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.credentials import load_binance_env  # noqa: E402
from engine.live_report import run as live_report  # noqa: E402
from engine.rebalance import run as rebalance  # noqa: E402
from pipeline.book import KST  # noqa: E402
from pipeline.run_daily import run as refresh  # noqa: E402


def _fills_cover_since(report: dict, since_kst: str) -> bool:
    """공개/원본 체결 시각이 since(YYYY-MM-DD HH:MM) 이후를 포함하는지."""
    fills = report.get("fills") or []
    if not fills:
        return False
    return any(str(row.get("time") or "") >= since_kst for row in fills)


def _report_after_rebalance(
    since_kst: str, attempts: int = 4, delay_s: float = 2.0
) -> dict:
    """IOC 체결 직후 userTrades 가 비어 있을 수 있어, 최근 체결이 보일 때까지 짧게 재시도한다."""
    report = live_report()
    for attempt in range(1, attempts):
        if _fills_cover_since(report, since_kst):
            return report
        print(
            "체결 반영 대기 %d/%d (기준 %s 이후 체결이 아직 없음)" % (attempt, attempts - 1, since_kst)
        )
        time.sleep(delay_s)
        report = live_report()
    if not _fills_cover_since(report, since_kst):
        print("경고: 리밸런스 시각 이후 체결이 리포트에 없습니다. 다음 정시 리포트에서 갱신됩니다.")
    return report


def main() -> None:
    path = load_binance_env(override=True)
    os.environ["ETF_MODE"] = "live"
    os.environ["ETF_LIVE_CONFIRM"] = "YES"
    print("키 파일을 읽었습니다. 값은 출력하지 않습니다.")
    print(os.path.basename(os.path.dirname(path)) + "/" + os.path.basename(path))
    refresh(offline=False)
    started = datetime.now(KST).strftime("%Y-%m-%d %H:%M")
    rebalance(live=True)
    _report_after_rebalance(started)


if __name__ == "__main__":
    main()
