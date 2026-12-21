"""リアルタイム渋滞取得シナリオ（FN-002 / CLI flow）。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from backend.common.errors import ConfigurationError, DriveRouteError
from backend.common.logging import log_event
from backend.dto.response.models import TrafficFlowResponse
from backend.entity.models import FlowRoadSummary, LatLngPoint
from backend.repository.config import DEFAULT_CONFIG_DIR, resolve_here_api_key
from backend.repository.here_clients import fetch_here_geocode, fetch_here_traffic_flow
from backend.service.traffic_rules import (
    build_bbox_from_radius,
    clamp_bbox_for_here,
    parse_bbox,
    parse_lat_lng_text,
    select_functional_classes,
    summarize_flow_by_road,
)

FLOW_SOURCE_NAME = "here_traffic_flow_v7"


@dataclass(frozen=True)
class PlaceFlowResult:
    """CLI向け地点周辺渋滞の検索結果。"""

    place_label: str
    center: LatLngPoint
    radius_km: float
    total_roads: int
    items: list[FlowRoadSummary]


def get_traffic_flow_for_bbox(
    bbox_text: str,
    config_dir: Path = DEFAULT_CONFIG_DIR,
) -> TrafficFlowResponse:
    """地図表示範囲（BBOX）に対するリアルタイム渋滞線を取得する。"""
    bbox = parse_bbox(bbox_text)
    functional_classes = select_functional_classes(bbox)
    if functional_classes is None:
        return TrafficFlowResponse(
            source=FLOW_SOURCE_NAME,
            total_count=0,
            omitted_reason="表示範囲が広域すぎるため渋滞線の取得を省略しました。",
            segments=[],
        )

    api_key = resolve_here_api_key(config_dir)
    if not api_key:
        return TrafficFlowResponse(
            source=FLOW_SOURCE_NAME,
            total_count=0,
            omitted_reason="HERE API キーが未設定のため渋滞線を表示できません。",
            segments=[],
        )

    clamped = clamp_bbox_for_here(bbox)
    try:
        result = fetch_here_traffic_flow(
            api_key=api_key,
            bbox=clamped,
            functional_classes=functional_classes,
        )
    except DriveRouteError as exc:
        log_event("WARNING", "here_flow_failed", error_code=exc.error_code, detail=exc.detail)
        return TrafficFlowResponse(
            source=FLOW_SOURCE_NAME,
            total_count=0,
            omitted_reason=f"渋滞情報の取得に失敗しました: {exc.detail}",
            segments=[],
        )

    return TrafficFlowResponse(
        source=FLOW_SOURCE_NAME,
        total_count=len(result.segments),
        omitted_reason=None,
        segments=result.segments,
    )


def get_traffic_flow_for_place(
    place_text: str,
    radius_km: float = 20.0,
    limit: int = 8,
    config_dir: Path = DEFAULT_CONFIG_DIR,
) -> PlaceFlowResult:
    """CLI向けに指定地点（地名または座標）周辺の渋滞・混雑を道路名単位で取得する。"""
    api_key = resolve_here_api_key(config_dir)
    if not api_key:
        raise ConfigurationError(
            "HERE API キーが未設定です。$HOME/.config/drive-route/here.api-key を設定してください。",
            error_code="E-2001",
        )
    coord = parse_lat_lng_text(place_text)
    center = coord if coord is not None else fetch_here_geocode(api_key, place_text.strip())
    bbox, clamped_km = build_bbox_from_radius(center, radius_km)
    clamped_bbox = clamp_bbox_for_here(bbox)
    result = fetch_here_traffic_flow(
        api_key=api_key,
        bbox=clamped_bbox,
        functional_classes="1,2,3",
    )
    ranked = summarize_flow_by_road(result.road_summaries, limit=limit)
    return PlaceFlowResult(
        place_label=place_text.strip(),
        center=center,
        radius_km=clamped_km,
        total_roads=len(summarize_flow_by_road(result.road_summaries, limit=999)),
        items=ranked,
    )
