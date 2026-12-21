"""Google Routes API (Pro枠) クライアント。"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from backend.common.errors import ExternalApiError
from backend.entity.models import LatLngPoint
from backend.service.polyline import decode_encoded_polyline
from backend.service.traffic_rules import parse_lat_lng_text

GOOGLE_ROUTES_API_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
GOOGLE_TIMEOUT_SECONDS = 15.0
GOOGLE_FIELD_MASK = (
    "routes.routeLabels,routes.description,routes.distanceMeters,"
    "routes.duration,routes.staticDuration,routes.polyline.encodedPolyline,"
    "routes.legs.startLocation,routes.legs.endLocation"
)


@dataclass(frozen=True)
class RouteModifiers:
    """Google Routes API の回避オプション（高速道路・有料道路）。"""

    avoid_highways: bool = False
    avoid_tolls: bool = False


@dataclass(frozen=True)
class ComputedRoute:
    """Google Routes API から抽出した1ルート分の型付き結果。"""

    description: str
    distance_km: float
    duration_seconds: int
    static_duration_seconds: int
    is_default: bool
    start_point: LatLngPoint
    end_point: LatLngPoint
    points: list[LatLngPoint]


def _build_waypoint(place_text: str) -> dict[str, object]:
    """地名文字列または緯度経度から Google Routes API の Waypoint を生成する。"""
    coord = parse_lat_lng_text(place_text)
    if coord is not None:
        return {"location": {"latLng": {"latitude": coord[0], "longitude": coord[1]}}}
    return {"address": place_text}


def _parse_duration_seconds(raw_value: object) -> int:
    """Google Duration 文字列（例: '5400s'）を整数秒へ変換する。"""
    text = str(raw_value or "0s").strip()
    if text.endswith("s"):
        return max(0, int(round(float(text[:-1]))))
    return 0


def _extract_leg_latlng(leg: dict[str, object], key: str) -> LatLngPoint:
    """leg の startLocation / endLocation から (lat, lng) を抽出する。"""
    loc = leg.get(key)
    if not isinstance(loc, dict):
        return (0.0, 0.0)
    latlng = loc.get("latLng")
    if not isinstance(latlng, dict):
        return (0.0, 0.0)
    lat = latlng.get("latitude", 0.0)
    lng = latlng.get("longitude", 0.0)
    return (
        float(lat) if isinstance(lat, (int, float)) else 0.0,
        float(lng) if isinstance(lng, (int, float)) else 0.0,
    )


def _parse_route_entry(entry: dict[str, object]) -> ComputedRoute:
    """Google Routes API の1ルート辞書を ComputedRoute へ変換する。"""
    labels = entry.get("routeLabels")
    is_default = isinstance(labels, list) and "DEFAULT_ROUTE" in labels
    description = str(entry.get("description") or "ルート").strip() or "ルート"
    dist_raw = entry.get("distanceMeters", 0)
    distance_km = round((float(dist_raw) if isinstance(dist_raw, (int, float)) else 0.0) / 1000.0, 1)
    duration_sec = _parse_duration_seconds(entry.get("duration"))
    static_sec = _parse_duration_seconds(entry.get("staticDuration")) or duration_sec

    poly_obj = entry.get("polyline")
    encoded = str(poly_obj.get("encodedPolyline") or "") if isinstance(poly_obj, dict) else ""
    points = decode_encoded_polyline(encoded) if encoded else []

    legs = entry.get("legs")
    first_leg = legs[0] if isinstance(legs, list) and legs and isinstance(legs[0], dict) else {}
    last_leg = legs[-1] if isinstance(legs, list) and legs and isinstance(legs[-1], dict) else {}
    start_pt = _extract_leg_latlng(first_leg, "startLocation")
    end_pt = _extract_leg_latlng(last_leg, "endLocation")
    return ComputedRoute(
        description=description,
        distance_km=distance_km,
        duration_seconds=duration_sec,
        static_duration_seconds=static_sec,
        is_default=is_default,
        start_point=start_pt,
        end_point=end_pt,
        points=points,
    )


def fetch_google_routes(
    *,
    api_key: str,
    origin: str,
    destination: str,
    via: str | None = None,
    modifiers: RouteModifiers | None = None,
) -> list[ComputedRoute]:
    """Google Routes API へ経路計算を問い合わせて ComputedRoute 一覧を返す。"""
    body: dict[str, object] = {
        "origin": _build_waypoint(origin),
        "destination": _build_waypoint(destination),
        "travelMode": "DRIVE",
        "routingPreference": "TRAFFIC_AWARE_OPTIMAL",
        "computeAlternativeRoutes": via is None,
        "languageCode": "ja",
        "regionCode": "JP",
        "units": "METRIC",
    }
    if via is not None:
        body["intermediates"] = [_build_waypoint(via)]
    if modifiers is not None and (modifiers.avoid_highways or modifiers.avoid_tolls):
        body["routeModifiers"] = {
            "avoidHighways": modifiers.avoid_highways,
            "avoidTolls": modifiers.avoid_tolls,
        }

    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": api_key,
        "X-Goog-FieldMask": GOOGLE_FIELD_MASK,
    }
    try:
        response = httpx.post(
            GOOGLE_ROUTES_API_URL,
            headers=headers,
            json=body,
            timeout=GOOGLE_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        payload = response.json()
    except httpx.HTTPError as exc:
        raise ExternalApiError(
            f"Google Routes API の呼び出しに失敗しました ({origin} -> {destination}): {exc}",
            error_code="E-3001",
        ) from exc

    raw_routes = payload.get("routes") if isinstance(payload, dict) else None
    if not isinstance(raw_routes, list) or not raw_routes:
        raise ExternalApiError(
            f"ルートが見つかりませんでした ({origin} -> {destination})。",
            error_code="E-3001",
        )
    return [_parse_route_entry(item) for item in raw_routes if isinstance(item, dict)]
