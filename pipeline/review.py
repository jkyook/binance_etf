"""독립 종합 판단. 주문 단계와 분리된 별도 예약(07:00)에서만 돈다. 바이낸스 키는 쓰지 않는다.

    python -m pipeline.review prepare   # data/review/input_<날짜>.json
    python -m pipeline.review check     # data/review/<날짜>.json 형식 검사·배수 범위 강제
    python -m pipeline.review publish   # 그날 판단을 site/data/latest.json 카드에 반영(비중 재계산 없음)

클로드가 실패하면 07:00 스크립트가 커서 에이전트로 같은 파일을 쓴 뒤 사이트를 배포한다.
16:00 장부(run_daily)는 같은 날 판단 파일만 읽어 배수를 반영한다. 없으면 1배(반영 없음).
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request
from datetime import datetime
from typing import Any, Dict, Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from pipeline.config import (  # noqa: E402
    KST,
    REVIEW_MAX,
    REVIEW_MIN,
    SLEEVE_ORDER,
    SOURCES,
)
from pipeline.signals import num  # noqa: E402

REVIEW_DIR = os.path.join(ROOT, "data", "review")
BOOK_PATH = os.path.join(ROOT, "site", "data", "latest.json")
STANCES = ("동의", "부분 동의", "반대")


def _today() -> str:
    return datetime.now(KST).strftime("%Y-%m-%d")


def _get(url: str) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": "dream-etf-review"})
    with urllib.request.urlopen(req, timeout=60) as res:
        return json.load(res)


def _horizon(raw: Dict[str, Any], months: int) -> Dict[str, Any]:
    for row in raw.get("horizons") or []:
        if int(row.get("h") or 0) == months:
            return row
    return {}


def prepare(asof: Optional[str] = None) -> str:
    """사이트 분석 원문 요지 + 정량 전망 + 실전 기록 + 현재 장부를 한 파일로."""
    from pipeline.track import build_track, load_prices, review_history

    asof = asof or _today()
    track = build_track()
    try:
        history = review_history(asof, load_prices(offline=True))
    except Exception as exc:  # 되돌아보기 자료가 없어도 판단은 진행
        history = [{"error": "지난 판단 되돌아보기 실패: %r" % exc}]
    book = {}
    if os.path.exists(BOOK_PATH):
        with open(BOOK_PATH, "r", encoding="utf-8") as handle:
            book = json.load(handle)
    cards = {c.get("code"): c for c in book.get("sleeves") or []}
    sleeves: Dict[str, Any] = {}
    for code in SLEEVE_ORDER:
        try:
            raw = _get(SOURCES[code])
        except Exception as exc:  # 사이트 장애: 그 상품은 비워 두고 클로드에게 알린다
            sleeves[code] = {"error": "사이트 데이터 다운로드 실패: %r" % exc}
            continue
        meta = raw.get("meta") or {}
        analysis = raw.get("analysis") or {}
        h6, h12 = _horizon(raw, 6), _horizon(raw, 12)
        price = num(meta.get("price")) or 0.0
        bt = {}
        for row in (raw.get("backtest") or {}).get("by_horizon") or []:
            model = row.get("model") or {}
            bt[str(row.get("m"))] = {
                k: model.get(k) for k in ("n", "ic", "dir_hit", "bias", "cover80")
            }
        card = cards.get(code) or {}
        sleeves[code] = {
            "page": SOURCES[code].replace("data/latest.json", ""),
            "analysis_date": analysis.get("date"),
            "price": price,
            "price_date": meta.get("price_date"),
            "headline": analysis.get("headline"),
            "summary": analysis.get("summary"),
            "regime": analysis.get("regime"),
            "industry_score": analysis.get("industry_score"),
            "drivers_bull": analysis.get("drivers_bull"),
            "drivers_bear": analysis.get("drivers_bear"),
            "watch": analysis.get("watch"),
            "indicators": [
                {k: row.get(k) for k in ("name", "value", "trend", "source", "url")}
                for row in (analysis.get("indicators") or [])[:10]
            ],
            "experts": (analysis.get("experts") or {}).get("summary"),
            "forecast": {
                "exp6": h6.get("exp_return"),
                "exp12": h12.get("exp_return"),
                "p10_6": (h6.get("p10") / price - 1.0)
                if price and h6.get("p10")
                else None,
                "p90_6": (h6.get("p90") / price - 1.0)
                if price and h6.get("p90")
                else None,
                "prob_up_6": h6.get("prob_up"),
                "prob_dd50_6": h6.get("prob_dd_50"),
            },
            "model_backtest_by_month": bt,
            "track_live": (track.get("by_code") or {}).get(code),
            "book_now": {
                k: card.get(k)
                for k in (
                    "weight",
                    "mix_weight",
                    "base_weight",
                    "tilt",
                    "carry",
                    "multiplier",
                    "skill",
                    "ic",
                    "funding_ann",
                    "vol",
                )
            },
        }
    payload = {
        "date": asof,
        "rules": {
            "multiplier_range": [REVIEW_MIN, REVIEW_MAX],
            "stances": list(STANCES),
            "note": "배수는 위험균등 비중에 곱하는 가감입니다. 비중을 직접 정하지 않습니다.",
        },
        "risk": {
            k: (book.get("risk") or {}).get(k)
            for k in ("codes", "corr", "vols", "hedge_corr", "hedge_scale")
        },
        "track_cross": track.get("cross"),
        "track_review": track.get("review"),
        "review_history": history,
        "sleeves": sleeves,
    }
    os.makedirs(REVIEW_DIR, exist_ok=True)
    path = os.path.join(REVIEW_DIR, "input_%s.json" % asof)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=1)
    return path


def check(asof: Optional[str] = None) -> bool:
    """클로드가 쓴 판단 파일을 검사하고 배수를 범위 안으로 자른다. 틀리면 파일을 치워 반영되지 않게 한다."""
    asof = asof or _today()
    path = os.path.join(REVIEW_DIR, asof + ".json")
    if not os.path.exists(path):
        print("판단 파일 없음:", path)
        return False
    try:
        with open(path, "r", encoding="utf-8") as handle:
            review = json.load(handle)
        rows = review.get("sleeves") or {}
        if str(review.get("date") or "")[:10] != asof:
            raise ValueError("date 가 %s 가 아님" % asof)
        for code in SLEEVE_ORDER:
            row = rows.get(code)
            if not isinstance(row, dict):
                raise ValueError("%s 판단 없음" % code)
            mult = num(row.get("multiplier"))
            if mult is None:
                raise ValueError("%s 배수 없음" % code)
            row["multiplier"] = round(max(REVIEW_MIN, min(REVIEW_MAX, mult)), 3)
            if row.get("stance") not in STANCES:
                row["stance"] = "부분 동의"
            conf = num(row.get("confidence"))
            row["confidence"] = None if conf is None else max(0.0, min(1.0, conf))
    except (ValueError, OSError) as exc:
        bad = os.path.join(REVIEW_DIR, "bad_%s.json" % asof)
        os.replace(path, bad)
        print("판단 파일 형식 오류 — 반영하지 않음:", exc)
        return False
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(review, handle, ensure_ascii=False, indent=1)
    print("판단 확인:", {c: rows[c]["multiplier"] for c in SLEEVE_ORDER})
    return True


_REVIEW_PUBLIC = (
    "date",
    "headline",
    "summary",
    "track_verdict",
    "self_check",
    "cross_checks",
    "portfolio_risks",
    "watch",
)
_REVIEW_CARD = (
    "stance",
    "site_view",
    "our_view",
    "record",
    "issues",
    "evidence",
    "confidence",
    "why",
)


def _key_spans(text: str):
    """JSON 키와 값의 위치. 값 안 숫자는 건드리지 않고 필요한 객체만 갈아끼우기 위해 쓴다."""
    decoder = json.JSONDecoder()
    spans = []
    depth = 0
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == '"':
            try:
                val, end = decoder.raw_decode(text, i)
            except ValueError:
                i += 1
                continue
            j = end
            while j < n and text[j] in " \t\r\n":
                j += 1
            if j < n and text[j] == ":" and isinstance(val, str):
                k = j + 1
                while k < n and text[k] in " \t\r\n":
                    k += 1
                try:
                    decoder.raw_decode(text, k)
                except ValueError:
                    i = end
                    continue
                vend = decoder.raw_decode(text, k)[1]
                spans.append({"key": val, "depth": depth, "vstart": k, "vend": vend})
            i = end
            continue
        if ch in "{[":
            depth += 1
        elif ch in "}]":
            depth -= 1
        i += 1
    return spans


def _dumps_aligned(obj: Any, text: str, value_start: int) -> str:
    line_start = text.rfind("\n", 0, value_start) + 1
    indent = len(text[line_start:value_start]) - len(
        text[line_start:value_start].lstrip(" ")
    )
    raw = json.dumps(obj, ensure_ascii=False, indent=2)
    pad = " " * indent
    lines = raw.split("\n")
    return "\n".join(line if n == 0 else pad + line for n, line in enumerate(lines))


def _review_note(row: Dict[str, Any], weight: float, eff: float) -> Optional[str]:
    mult = num(row.get("multiplier"))
    if mult is None or abs(eff - 1.0) < 0.005:
        return None
    return "종합 판단(%s) 배수 %.2f를 %.0f%%만 반영해 %.2f를 곱합니다: %s" % (
        row.get("stance") or "—",
        mult,
        weight * 100,
        eff,
        row.get("why") or "",
    )


def publish(asof: Optional[str] = None) -> bool:
    """판단을 공개 장부 JSON의 종합 판단 카드에 반영한다. 비중·가격 숫자는 그대로 둔다."""
    asof = asof or _today()
    review = load_review(asof)
    if not review:
        print("판단 파일 없음:", os.path.join(REVIEW_DIR, asof + ".json"))
        return False
    if not os.path.exists(BOOK_PATH):
        print("공개 장부 없음:", BOOK_PATH)
        return False
    with open(BOOK_PATH, "r", encoding="utf-8") as handle:
        text = handle.read()
    book = json.loads(text)
    prev = book.get("review") or {}
    weight = num(prev.get("weight"))
    if weight is None:
        weight = 0.5
    public = {
        "present": True,
        "weight": weight,
        "weight_note": prev.get("weight_note") or "종합 판단 자체의 실전 기록이 짧아 배수의 절반만 반영합니다.",
    }
    for key in _REVIEW_PUBLIC:
        public[key] = review.get(key)
    rows = review.get("sleeves") or {}
    replacements = []
    current = None
    for span in _key_spans(text):
        key = span["key"]
        depth = span["depth"]
        if depth == 3 and key == "code":
            current = json.loads(text[span["vstart"] : span["vend"]])
            continue
        if depth < 3:
            current = None
        if depth == 1 and key == "review":
            replacements.append(
                (
                    span["vstart"],
                    span["vend"],
                    _dumps_aligned(public, text, span["vstart"]),
                )
            )
            continue
        if depth != 3 or current not in rows:
            continue
        row = rows[current]
        if key == "review":
            card = {k: row.get(k) for k in _REVIEW_CARD}
            replacements.append(
                (
                    span["vstart"],
                    span["vend"],
                    _dumps_aligned(card, text, span["vstart"]),
                )
            )
        elif key == "notes":
            notes = json.loads(text[span["vstart"] : span["vend"]])
            if not isinstance(notes, list):
                continue
            mult = num(row.get("multiplier"))
            eff = 1.0 + weight * ((mult if mult is not None else 1.0) - 1.0)
            note = _review_note(row, weight, eff)
            kept = [
                line
                for line in notes
                if not (isinstance(line, str) and line.startswith("종합 판단("))
            ]
            if note:
                kept.append(note)
            replacements.append(
                (
                    span["vstart"],
                    span["vend"],
                    _dumps_aligned(kept, text, span["vstart"]),
                )
            )
        elif key in ("review_mult", "review_eff"):
            mult = num(row.get("multiplier"))
            eff = 1.0 + weight * ((mult if mult is not None else 1.0) - 1.0)
            new = mult if key == "review_mult" else round(eff, 6)
            old = json.loads(text[span["vstart"] : span["vend"]])
            if new is None or old is None or abs(float(old) - float(new)) < 1e-9:
                continue
            replacements.append((span["vstart"], span["vend"], json.dumps(new)))
    if not any(
        item[2].startswith("{") and '"headline"' in item[2] for item in replacements
    ):
        print("공개 장부에서 종합 판단 위치를 찾지 못했습니다.")
        return False
    for start, end, chunk in sorted(
        replacements, key=lambda item: item[0], reverse=True
    ):
        text = text[:start] + chunk + text[end:]
    tmp = BOOK_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(tmp, BOOK_PATH)
    print("사이트 장부에 판단 반영:", asof)
    return True


def load_review(asof: str) -> Optional[Dict[str, Any]]:
    path = os.path.join(REVIEW_DIR, asof + ".json")
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as handle:
            review = json.load(handle)
    except (OSError, ValueError):
        return None
    return review if str(review.get("date") or "")[:10] == asof else None


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "prepare"
    asof = sys.argv[2] if len(sys.argv) > 2 else None
    if cmd == "prepare":
        print(prepare(asof))
    elif cmd == "check":
        sys.exit(0 if check(asof) else 1)
    elif cmd == "publish":
        sys.exit(0 if publish(asof) else 1)
    else:
        raise SystemExit("prepare | check | publish")


if __name__ == "__main__":
    main()
