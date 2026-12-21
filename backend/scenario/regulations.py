"""高速道路規制取得および本線ポリライン解決シナリオ（FN-003）。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from backend.common.logging import log_event
from backend.dto.response.models import RegulationItemResponse, RegulationListResponse
from backend.entity.models import BoundingBox, RawRegulationEvent
from backend.repository.config import DEFAULT_CONFIG_DIR, resolve_regulations_url
from backend.repository.ihighway_client import fetch_ihighway_snapshot
from backend.service.highway_graph import HighwayGraph
from backend.service.traffic_rules import (
    AREA_BOUNDS,
    KIND_LABELS,
    bboxes_overlap,
    deduplicate_and_sort_regulations,
    matches_regulation_kind,
    parse_bbox,
    points_in_bbox,
)


@dataclass(frozen=True)
class RegulationQuery:
    """高速道路規制検索のクエリパラメータ束。"""

    road: str | None = None
    area: str | None = None
    kind: str | None = None
    bbox_text: str | None = None
    limit: int = 50


def _filter_raw_events(
    events: list[RawRegulationEvent],
    query: RegulationQuery,
    bbox: BoundingBox | None,
) -> list[RawRegulationEvent]:
    """路線名・エリア・種別・エリア境界で事前フィルタし、重複排除・優先ソートする。"""
    road_kw = (query.road or "").strip()
    area_kw = (query.area or "").strip()
    filtered: list[RawRegulationEvent] = []
    for event in events:
        if bbox is not None and not bboxes_overlap(AREA_BOUNDS[event.area_id], bbox):
            continue
        if road_kw and road_kw not in event.road_name:
            continue
        if area_kw and area_kw not in event.area_name:
            continue
        if not matches_regulation_kind(event.kind, query.kind):
            continue
        filtered.append(event)
    return deduplicate_and_sort_regulations(filtered)


def get_regulations(
    query: RegulationQuery,
    graph: HighwayGraph,
    config_dir: Path = DEFAULT_CONFIG_DIR,
) -> RegulationListResponse:
    """設定URLから高速道路規制データを取得し、ローカル高速道路マスタで本線解決して返す。"""
    bbox = parse_bbox(query.bbox_text) if query.bbox_text else None
    regulations_url = resolve_regulations_url(config_dir)
    if not regulations_url:
        return RegulationListResponse(source="unconfigured", updated_at_jst="", total_count=0, items=[])
    snapshot = fetch_ihighway_snapshot(regulations_url)
    candidates = _filter_raw_events(snapshot.events, query, bbox)

    items: list[RegulationItemResponse] = []
    for event in candidates:
        resolution = graph.resolve_section(
            section=event.section,
            road_name=event.road_name,
            area_bounds=AREA_BOUNDS.get(event.area_id),
        )
        for missing_name in resolution.unresolved_names:
            log_event(
                "WARNING",
                "unresolved_facility",
                facility_name=missing_name,
                road_name=event.road_name,
                area_name=event.area_name,
                section=event.section,
            )
        if bbox is not None and not points_in_bbox(resolution.points, bbox):
            continue
        items.append(
            RegulationItemResponse(
                area_name=event.area_name,
                road_name=event.road_name,
                direction=event.direction,
                section=event.section,
                kind=event.kind,
                kind_label=KIND_LABELS[event.kind],
                reason=event.reason,
                jam_distance_km=event.jam_distance_km,
                passing_time=event.passing_time,
                points=resolution.points,
            )
        )

    safe_limit = max(1, min(200, query.limit))
    return RegulationListResponse(
        source=snapshot.source,
        updated_at_jst=snapshot.updated_at_jst,
        total_count=len(items),
        items=items[:safe_limit],
    )
