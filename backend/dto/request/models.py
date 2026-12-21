"""APIリクエストDTO定義。"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

MAX_PLACE_LENGTH = 100
MAX_VIA_COUNT = 3


class RouteCompareRequest(BaseModel):
    """複数ルート・経由地比較APIのリクエストモデル。"""

    origin: str = Field(..., min_length=1, max_length=MAX_PLACE_LENGTH)
    destination: str = Field(..., min_length=1, max_length=MAX_PLACE_LENGTH)
    vias: list[str] = Field(default_factory=list)
    avoid_highways: bool = False
    avoid_tolls: bool = False

    @field_validator("origin", "destination")
    @classmethod
    def validate_required_place(cls, value: str) -> str:
        """前後空白を除去し空文字を拒否する。"""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("出発地と目的地は空白のみにできません。")
        return cleaned

    @field_validator("vias")
    @classmethod
    def validate_vias(cls, values: list[str]) -> list[str]:
        """空欄の経由地を除外し文字数と件数を検証する。"""
        cleaned = [item.strip() for item in values if item.strip()]
        if len(cleaned) > MAX_VIA_COUNT:
            raise ValueError(f"経由地は最大{MAX_VIA_COUNT}件まで指定できます。")
        for item in cleaned:
            if len(item) > MAX_PLACE_LENGTH:
                raise ValueError(f"経由地は{MAX_PLACE_LENGTH}文字以内で指定してください。")
        return cleaned
