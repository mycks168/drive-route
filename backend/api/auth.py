"""定数時間比較による Bearer トークン認証。"""

from __future__ import annotations

import hmac

from backend.common.errors import AuthenticationError

BEARER_PREFIX = "Bearer "


def verify_bearer_header(authorization: str | None, expected_token: str) -> None:
    """Authorization ヘッダの Bearer トークンを定数時間比較で検証する。"""
    if not authorization or not authorization.startswith(BEARER_PREFIX):
        raise AuthenticationError("Authorization: Bearer トークンが必要です。")
    provided = authorization[len(BEARER_PREFIX) :].strip()
    if not provided or not hmac.compare_digest(provided, expected_token):
        raise AuthenticationError("認証トークンが一致しません。")
