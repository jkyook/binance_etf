"""BFut .env 에서 바이낸스 키만 읽는다.

키 문자열은 출력하지 않는다. binance_etf 저장소에는 복사하지 않는다.
"""
from __future__ import annotations

import os
import re
from typing import Dict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_ENV = os.path.join(os.path.dirname(ROOT), "BFut", ".env")
KEYS = ("BINANCE_API_KEY", "BINANCE_API_SECRET")
_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)\s*$")


def parse_env_file(path: str) -> Dict[str, str]:
    found: Dict[str, str] = {}
    with open(path, "r", encoding="utf-8") as handle:
        for raw in handle:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            match = _LINE.match(line)
            if not match:
                continue
            key, value = match.group(1), match.group(2).strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            if key in KEYS and value:
                found[key] = value
    return found


def load_binance_env(path: str = "", override: bool = False) -> str:
    """키를 프로세스 환경에 넣는다. 읽은 파일 경로를 반환한다."""
    env_path = path or os.environ.get("BFUT_ENV") or DEFAULT_ENV
    if not os.path.isfile(env_path):
        raise SystemExit("BFut 키 파일이 없습니다: %s" % env_path)
    found = parse_env_file(env_path)
    missing = [key for key in KEYS if not found.get(key)]
    if missing:
        raise SystemExit("BFut 키 파일에 %s 가 없습니다." % ", ".join(missing))
    for key in KEYS:
        if override or not (os.environ.get(key) or "").strip():
            os.environ[key] = found[key]
    return env_path
