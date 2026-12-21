"""APIレスポンスDTO定義。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ErrorResponse(BaseModel):
    """共通エラーレスポンスモデル。"""

    error_code: str
    detail: str


class MasterInfoResponse(BaseModel):
    """ヘルスチェック内のローカル高速道路マスタ情報。"""

    version_id: str
    built_at_utc: str
    facility_count: int
    link_count: int


class HealthResponse(BaseModel):
    """ヘルスチェック応答モデル。"""

    status: Literal["ok"]
    master: MasterInfoResponse


class GeoPointResponse(BaseModel):
    """地点名と緯度経度。"""

    label: str
    latitude: float
    longitude: float


class RouteOptionResponse(BaseModel):
    """1ルート分の比較結果モデル。"""

    label: str
    description: str
    distance_km: float
    duration_seconds: int
    static_duration_seconds: int
    delay_seconds: int
    diff_from_primary_seconds: int
    is_primary: bool
    points: list[tuple[float, float]] = Field(default_factory=list)


class RouteCompareResponse(BaseModel):
    """複数ルート・経由地比較の応答モデル。"""

    origin: GeoPointResponse
    destination: GeoPointResponse
    routes: list[RouteOptionResponse]
    warnings: list[str] = Field(default_factory=list)
    summary_text: str


class TrafficFlowSegmentResponse(BaseModel):
    """HERE Traffic Flow v7 の1道路区間モデル。"""

    level: Literal["closed", "jam", "crowded"]
    jam_factor: float
    speed_kmh: float
    free_flow_kmh: float
    functional_class: int
    points: list[tuple[float, float]]


class TrafficFlowResponse(BaseModel):
    """リアルタイム渋滞APIの応答モデル。"""

    source: str
    total_count: int
    omitted_reason: str | None = None
    segments: list[TrafficFlowSegmentResponse] = Field(default_factory=list)


class RegulationItemResponse(BaseModel):
    """高速道路規制の1事象モデル。"""

    area_name: str
    road_name: str
    direction: str
    section: str
    kind: str
    kind_label: str
    reason: str
    jam_distance_km: float | None = None
    passing_time: str | None = None
    points: list[tuple[float, float]] = Field(default_factory=list)


class RegulationListResponse(BaseModel):
    """高速道路規制APIの応答モデル。"""

    source: str
    updated_at_jst: str
    total_count: int
    items: list[RegulationItemResponse] = Field(default_factory=list)
