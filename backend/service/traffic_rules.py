"""渋滞分類・BBOX計算・高速道路規制フィルタリングの純粋ロジック。"""

from __future__ import annotations

from typing import Literal

from backend.common.errors import InputValidationError
from backend.dto.response.models import TrafficFlowSegmentResponse
from backend.entity.models import BoundingBox, FlowRoadSummary, LatLngPoint, RawRegulationEvent

HERE_MAX_BBOX_SPAN_DEG = 0.96
HERE_OMIT_BBOX_SPAN_DEG = 3.0
HERE_WIDE_FC_SPAN_DEG = 0.55
HERE_MID_FC_SPAN_DEG = 0.25
HERE_MAX_SEGMENTS = 800
JAM_CLOSED_THRESHOLD = 10.0
JAM_HEAVY_THRESHOLD = 7.0
JAM_CROWDED_THRESHOLD = 4.0
FLOW_SEVERITY_RANK: dict[str, int] = {"closed": 0, "jam": 1, "crowded": 2}
FLOW_LEVEL_LABELS: dict[str, str] = {"closed": "通行止め", "jam": "渋滞", "crowded": "混雑"}
KM_PER_LAT_DEG = 111.0
KM_PER_LNG_DEG = 91.0
MIN_RADIUS_KM = 3.0
MAX_RADIUS_KM = 45.0

AREA_NAMES: dict[str, str] = {
    "area01": "北海道",
    "area02": "東北",
    "area03": "関東",
    "area04": "北陸",
    "area05": "東海",
    "area06": "近畿",
    "area07": "中国",
    "area08": "四国",
    "area09": "九州",
}

AREA_BOUNDS: dict[str, BoundingBox] = {
    "area01": (41.2, 139.2, 45.6, 146.0),
    "area02": (36.8, 139.0, 41.6, 142.3),
    "area03": (34.8, 138.0, 37.2, 141.0),
    "area04": (35.4, 136.0, 38.6, 139.9),
    "area05": (34.2, 136.0, 36.6, 139.2),
    "area06": (33.4, 134.2, 35.9, 136.8),
    "area07": (33.7, 130.8, 35.7, 134.5),
    "area08": (32.7, 132.0, 34.5, 134.8),
    "area09": (30.9, 129.4, 34.1, 132.1),
}

KIND_LABELS: dict[str, str] = {
    "closed": "通行止め",
    "ramp": "IC・ランプ閉鎖",
    "accident": "事故",
    "jam": "渋滞",
    "snowTires": "冬用タイヤ規制",
    "laneRestriction": "車線規制",
    "speed": "速度規制",
    "underRegulation": "その他規制",
}

KIND_PRIORITY: dict[str, int] = {
    "closed": 1,
    "ramp": 2,
    "accident": 3,
    "jam": 4,
    "snowTires": 5,
    "laneRestriction": 6,
    "speed": 7,
    "underRegulation": 8,
}

MAJOR_KINDS: frozenset[str] = frozenset({"closed", "ramp", "accident", "jam", "snowTires"})
CLOSED_FILTER_KINDS: frozenset[str] = frozenset({"closed", "ramp"})


def parse_bbox(bbox_text: str) -> BoundingBox:
    """'south,west,north,east' 文字列を検証付きで BoundingBox へ変換する。"""
    parts = [part.strip() for part in bbox_text.split(",")]
    if len(parts) != 4:
        raise InputValidationError("bbox は 'south,west,north,east' 形式で指定してください。", "E-1002")
    try:
        south, west, north, east = (float(val) for val in parts)
    except ValueError as exc:
        raise InputValidationError("bbox は数値で指定してください。", "E-1002") from exc
    if south >= north or west >= east:
        raise InputValidationError("bbox の緯度経度大小関係が不正です。", "E-1002")
    return (south, west, north, east)


def parse_lat_lng_text(text: str) -> LatLngPoint | None:
    """'lat,lng' 文字列なら (lat, lng) を返し、そうでなければ None を返す。"""
    parts = [part.strip() for part in text.split(",")]
    if len(parts) != 2:
        return None
    try:
        lat, lng = float(parts[0]), float(parts[1])
    except ValueError:
        return None
    return (lat, lng) if (-90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0) else None


def build_bbox_from_radius(center: LatLngPoint, radius_km: float) -> tuple[BoundingBox, float]:
    """中心座標と半径km（3〜45kmへクランプ）から BBOX を生成する。"""
    clamped = max(MIN_RADIUS_KM, min(MAX_RADIUS_KM, radius_km))
    dlat = clamped / KM_PER_LAT_DEG
    dlng = clamped / KM_PER_LNG_DEG
    bbox = (center[0] - dlat, center[1] - dlng, center[0] + dlat, center[1] + dlng)
    return bbox, clamped


def clamp_bbox_for_here(bbox: BoundingBox) -> BoundingBox:
    """HERE API の 1.0度上限を超えないよう中心基準で 0.96度以内へクランプする。"""
    south, west, north, east = bbox
    half = HERE_MAX_BBOX_SPAN_DEG / 2.0
    if (north - south) > HERE_MAX_BBOX_SPAN_DEG:
        mid_lat = (south + north) / 2.0
        south, north = mid_lat - half, mid_lat + half
    if (east - west) > HERE_MAX_BBOX_SPAN_DEG:
        mid_lng = (west + east) / 2.0
        west, east = mid_lng - half, mid_lng + half
    return (round(south, 5), round(west, 5), round(north, 5), round(east, 5))


def select_functional_classes(bbox: BoundingBox) -> str | None:
    """表示範囲の広さに応じて取得する HERE 道路クラスを選択する（超広域は None）。"""
    max_span = max(bbox[2] - bbox[0], bbox[3] - bbox[1])
    if max_span > HERE_OMIT_BBOX_SPAN_DEG:
        return None
    if max_span > HERE_WIDE_FC_SPAN_DEG:
        return "1"
    if max_span > HERE_MID_FC_SPAN_DEG:
        return "1,2"
    return "1,2,3"


def classify_flow_level(
    jam_factor: float,
    traversability: str,
) -> Literal["closed", "jam", "crowded"] | None:
    """HERE Traffic Flow の jamFactor と traversability から渋滞レベルを返す。"""
    if traversability == "closed" or jam_factor >= JAM_CLOSED_THRESHOLD:
        return "closed"
    if jam_factor >= JAM_HEAVY_THRESHOLD:
        return "jam"
    if jam_factor >= JAM_CROWDED_THRESHOLD:
        return "crowded"
    return None


def sort_and_limit_flow_segments(
    segments: list[TrafficFlowSegmentResponse],
    max_segments: int = HERE_MAX_SEGMENTS,
) -> list[TrafficFlowSegmentResponse]:
    """渋滞区間を高速道路優先・重大度順・jamFactor降順で並べて上限内に収める。"""
    ordered = sorted(
        segments,
        key=lambda seg: (seg.functional_class, FLOW_SEVERITY_RANK[seg.level], -seg.jam_factor),
    )
    return ordered[:max_segments]


def summarize_flow_by_road(
    entries: list[FlowRoadSummary],
    limit: int,
) -> list[FlowRoadSummary]:
    """道路名と渋滞レベルごとに最悪値を1件へ集約し、優先順で上位件数を返す。"""
    best_by_key: dict[tuple[str, str], FlowRoadSummary] = {}
    for entry in entries:
        key = (entry.road, entry.level)
        prev = best_by_key.get(key)
        if prev is None or entry.jam_factor > prev.jam_factor:
            best_by_key[key] = entry
    ranked = sorted(
        best_by_key.values(),
        key=lambda item: (item.functional_class, FLOW_SEVERITY_RANK[item.level], -item.jam_factor),
    )
    return ranked[: max(1, limit)]


def bboxes_overlap(box_a: BoundingBox, box_b: BoundingBox) -> bool:
    """2つの BBOX が重なるか判定する。"""
    return not (box_a[2] < box_b[0] or box_a[0] > box_b[2] or box_a[3] < box_b[1] or box_a[1] > box_b[3])


def points_in_bbox(points: list[LatLngPoint], bbox: BoundingBox) -> bool:
    """座標列の少なくとも1点が BBOX 内にあるか判定する。"""
    south, west, north, east = bbox
    return any(south <= lat <= north and west <= lng <= east for lat, lng in points)


def matches_regulation_kind(kind: str, kind_filter: str | None) -> bool:
    """規制種別がフィルタ条件（major / closed / 個別種別）に一致するか判定する。"""
    cleaned = (kind_filter or "").strip()
    if not cleaned:
        return True
    if cleaned == "major":
        return kind in MAJOR_KINDS
    if cleaned == "closed":
        return kind in CLOSED_FILTER_KINDS
    return kind == cleaned


def deduplicate_and_sort_regulations(events: list[RawRegulationEvent]) -> list[RawRegulationEvent]:
    """複数エリア間の同一規制を重複排除し、種別優先度順に並べる。"""
    seen: set[tuple[str, str, str, str]] = set()
    unique: list[RawRegulationEvent] = []
    for event in events:
        key = (event.road_name, event.direction, event.section, event.kind)
        if key in seen:
            continue
        seen.add(key)
        unique.append(event)
    unique.sort(key=lambda item: KIND_PRIORITY.get(item.kind, 99))
    return unique


def format_duration_ja(seconds: int) -> str:
    """秒数を 'X時間Y分' または 'Y分' の日本語へ整形する。"""
    minutes = max(1, round(seconds / 60))
    hours, mins = divmod(minutes, 60)
    return f"{hours}時間{mins}分" if hours > 0 else f"{mins}分"
