"""機密値マスク付きの構造化ロガー。"""

from __future__ import annotations

from datetime import UTC, datetime
import json
import re
import sys

_SECRET_QUERY_RE = re.compile(r"((?:apiKey|key|token)=)([^&\s]+)", re.IGNORECASE)


def mask_secrets(text: str) -> str:
    """URLクエリ等に含まれる機密値を [REDACTED] へ置換する。"""
    return _SECRET_QUERY_RE.sub(r"\1[REDACTED]", text)


def log_event(level: str, event: str, **fields: str | int | float | bool | None) -> None:
    """1行JSONの構造化ログを標準エラー出力へ書き出す。"""
    record: dict[str, str | int | float | bool | None] = {
        "timestamp": datetime.now(tz=UTC).isoformat(),
        "level": level,
        "event": event,
    }
    for key, value in fields.items():
        record[key] = mask_secrets(value) if isinstance(value, str) else value
    sys.stderr.write(json.dumps(record, ensure_ascii=False) + "\n")
