"""HERE Traffic Flow API v7 および HERE Geocoding API クライアント。"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from backend.common.errors import ExternalApiError
from backend.dto.response.models import TrafficFlowSegmentResponse
from backend.entity.models import BoundingBox, FlowRoadSummary, LatLngPoint
from backend.service.traffic_rules import (
    FLOW_LEVEL_LABELS,
    classify_flow_level,
    sort_and_limit_flow_segments,
)

HERE_FLOW_API_URL = "https://data.traffic.hereapi.com/v7/flow"
HERE_GEOCODE_API_URL = "https://geocode.search.hereapi.com/v1/geocode"
HERE_FLOW_TIMEOUT_SECONDS = 12.0
HERE_GEOCODE_TIMEOUT_SECONDS = 8.0
MS_TO_KMH = 3.6


@dataclass(frozen=True)
class HereFlowResult:
    """HERE Traffic Flow v7 の解析結果（地図向け区間列とCLI向け道路別一覧）。"""

    segments: list[TrafficFlowSegmentResponse]
    road_summaries: list[FlowRoadSummary]


def _to_float(raw: object, default: float = 0.0) -> float:
    """数値オブジェクトを安全に float へ変換する。"""
    return float(raw) if isinstance(raw, (int, float)) else default


def _to_int(raw: object, default: int = 3) -> int:
    """数値オブジェクトを安全に int へ変換する。"""
    return int(raw) if isinstance(raw, (int, float)) else default


def _extract_link_points(link: dict[str, object]) -> list[LatLngPoint]:
    """HERE shape link から [lat, lng] 座標列を抽出する。"""
    raw_points = link.get("points")
    if not isinstance(raw_points, list):
        return []
    coords: list[LatLngPoint] = []
    for point in raw_points:
        if not isinstance(point, dict):
            continue
        lat = point.get("lat")
        lng = point.get("lng")
        if isinstance(lat, (int, float)) and isinstance(lng, (int, float)):
            coords.append((round(float(lat), 5), round(float(lng), 5)))
    return coords


def parse_here_flow_payload(payload: dict[str, object]) -> HereFlowResult:
    """HERE Traffic Flow v7 の応答 JSON から渋滞区間列と道路別サマリを生成する。"""
    raw_results = payload.get("results")
    if not isinstance(raw_results, list):
        return HereFlowResult(segments=[], road_summaries=[])

    segments: list[TrafficFlowSegmentResponse] = []
    road_summaries: list[FlowRoadSummary] = []

    for entry in raw_results:
        if not isinstance(entry, dict):
            continue
        flow_obj = entry.get("currentFlow")
        loc_obj = entry.get("location")
        if not isinstance(flow_obj, dict) or not isinstance(loc_obj, dict):
            continue
        jam_factor = _to_float(flow_obj.get("jamFactor"))
        traversability = str(flow_obj.get("traversability") or "open")
        level = classify_flow_level(jam_factor, traversability)
        if level is None:
            continue

        speed_kmh = round(_to_float(flow_obj.get("speed")) * MS_TO_KMH, 1)
        free_flow_kmh = round(_to_float(flow_obj.get("freeFlow")) * MS_TO_KMH, 1)
        road_desc = str(loc_obj.get("description") or "").strip() or "名称不明道路"
        shape_obj = loc_obj.get("shape")
        links = shape_obj.get("links") if isinstance(shape_obj, dict) else None
        fc_default = _to_int(loc_obj.get("functionalClass"), 3)
        road_summaries.append(
            FlowRoadSummary(
                road=road_desc,
                level=level,
                level_label=FLOW_LEVEL_LABELS[level],
                functional_class=fc_default,
                jam_factor=round(jam_factor, 1),
                speed_kmh=speed_kmh,
            )
        )
        if not isinstance(links, list):
            continue
        for link in links:
            if not isinstance(link, dict):
                continue
            points = _extract_link_points(link)
            if len(points) < 2:
                continue
            segments.append(
                TrafficFlowSegmentResponse(
                    level=level,
                    jam_factor=round(jam_factor, 1),
                    speed_kmh=speed_kmh,
                    free_flow_kmh=free_flow_kmh,
                    functional_class=_to_int(link.get("functionalClass"), fc_default),
                    points=points,
                )
            )

    return HereFlowResult(
        segments=sort_and_limit_flow_segments(segments),
        road_summaries=road_summaries,
    )


def fetch_here_traffic_flow(
    *,
    api_key: str,
    bbox: BoundingBox,
    functional_classes: str,
) -> HereFlowResult:
    """HERE Traffic Flow API v7 へ問い合わせて渋滞区間と道路サマリを返す。"""
    south, west, north, east = bbox
    params = {
        "in": f"bbox:{west:.5f},{south:.5f},{east:.5f},{north:.5f}",
        "locationReferencing": "shape",
        "functionalClasses": functional_classes,
        "apiKey": api_key,
    }
    try:
        response = httpx.get(
            HERE_FLOW_API_URL,
            params=params,
            timeout=HERE_FLOW_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        payload = response.json()
    except httpx.HTTPError as exc:
        raise ExternalApiError(
            f"HERE Traffic Flow API の呼び出しに失敗しました: {exc}",
            error_code="E-3003",
        ) from exc

    if not isinstance(payload, dict):
        return HereFlowResult(segments=[], road_summaries=[])
    return parse_here_flow_payload(payload)


def fetch_here_geocode(api_key: str, place_text: str) -> LatLngPoint:
    """HERE Geocoding API で日本の地名文字列を (lat, lng) へ解決する。"""
    params = {
        "q": place_text,
        "in": "countryCode:JPN",
        "lang": "ja",
        "limit": "1",
        "apiKey": api_key,
    }
    try:
        response = httpx.get(
            HERE_GEOCODE_API_URL,
            params=params,
            timeout=HERE_GEOCODE_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        payload = response.json()
    except httpx.HTTPError as exc:
        raise ExternalApiError(
            f"HERE Geocoding API の呼び出しに失敗しました ({place_text}): {exc}",
            error_code="E-3003",
        ) from exc

    items = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(items, list) or not items or not isinstance(items[0], dict):
        raise ExternalApiError(f"「{place_text}」の場所が見つかりませんでした。", error_code="E-3003")
    pos = items[0].get("position")
    if not isinstance(pos, dict):
        raise ExternalApiError(f"「{place_text}」の座標が取得できませんでした。", error_code="E-3003")
    lat = pos.get("lat")
    lng = pos.get("lng")
    if not isinstance(lat, (int, float)) or not isinstance(lng, (int, float)):
        raise ExternalApiError(f"「{place_text}」の座標形式が不正です。", error_code="E-3003")
    return (float(lat), float(lng))
