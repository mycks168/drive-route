"""ドメインエンティティ（高速道路マスタ・内部構造モデル）。"""

from __future__ import annotations

from dataclasses import dataclass

LatLngPoint = tuple[float, float]
BoundingBox = tuple[float, float, float, float]


@dataclass(frozen=True)
class MasterMetadata:
    """ローカル高速道路マスタのメタ情報。"""

    version_id: str
    built_at_utc: str
    source_url: str
    source_etag: str | None
    facility_count: int
    link_count: int


@dataclass(frozen=True)
class HighwayNodeRecord:
    """高速道路ネットワークの頂点座標レコード。"""

    node_id: int
    latitude: float
    longitude: float


@dataclass(frozen=True)
class HighwayLinkRecord:
    """高速道路本線およびランプの接続リンクレコード。"""

    from_node_id: int
    to_node_id: int
    highway_type: str
    road_ref: str
    road_name: str
    distance_m: float


@dataclass(frozen=True)
class HighwayFacilityRecord:
    """高速道路上のIC・JCT・SA・PA施設レコード。"""

    normalized_name: str
    raw_name: str
    facility_type: str
    road_ref: str
    node_id: int
    latitude: float
    longitude: float


@dataclass(frozen=True)
class RawRegulationEvent:
    """外部規制情報源から抽出した正規化前の1事象。"""

    area_id: str
    area_name: str
    road_name: str
    direction: str
    section: str
    kind: str
    reason: str
    jam_distance_km: float | None
    passing_time: str | None


@dataclass(frozen=True)
class FlowRoadSummary:
    """CLI向けに道路名単位で集約した渋滞・混雑サマリ。"""

    road: str
    level: str
    level_label: str
    functional_class: int
    jam_factor: float
    speed_kmh: float
