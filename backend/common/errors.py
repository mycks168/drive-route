"""ドメイン共通例外とエラーコード定義。"""

from __future__ import annotations


class DriveRouteError(Exception):
    """drive-route の基底ドメイン例外。"""

    def __init__(self, error_code: str, detail: str, status_code: int = 500) -> None:
        """エラーコード・日本語メッセージ・HTTPステータスを保持する。"""
        super().__init__(detail)
        self.error_code = error_code
        self.detail = detail
        self.status_code = status_code


class InputValidationError(DriveRouteError):
    """入力・バリデーションエラー（E-1xxx）。"""

    def __init__(self, detail: str, error_code: str = "E-1001") -> None:
        """HTTP 400 の入力エラーを生成する。"""
        super().__init__(error_code=error_code, detail=detail, status_code=400)


class ConfigurationError(DriveRouteError):
    """APIキーや設定の不備（E-2xxx）。"""

    def __init__(self, detail: str, error_code: str = "E-2001") -> None:
        """HTTP 503 の設定エラーを生成する。"""
        super().__init__(error_code=error_code, detail=detail, status_code=503)


class MasterNotReadyError(DriveRouteError):
    """ローカル高速道路マスタ未構築・検証失敗（E-2002）。"""

    def __init__(self, detail: str) -> None:
        """HTTP 503 のマスタ準備不備エラーを生成する。"""
        super().__init__(error_code="E-2002", detail=detail, status_code=503)


class ExternalApiError(DriveRouteError):
    """外部API・データソース通信障害（E-3xxx）。"""

    def __init__(self, detail: str, error_code: str = "E-3001") -> None:
        """HTTP 502 の外部APIエラーを生成する。"""
        super().__init__(error_code=error_code, detail=detail, status_code=502)


class AuthenticationError(DriveRouteError):
    """Bearer認証エラー（E-4001）。"""

    def __init__(self, detail: str = "認証トークンが無効です。") -> None:
        """HTTP 401 の認証エラーを生成する。"""
        super().__init__(error_code="E-4001", detail=detail, status_code=401)
