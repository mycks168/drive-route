"""ローカル高速道路本線グラフの探索・施設抽出・路線照合ロジック。"""

from __future__ import annotations

from dataclasses import dataclass
import heapq
import math
import re
import unicodedata

from backend.entity.models import (
    BoundingBox,
    HighwayFacilityRecord,
    HighwayLinkRecord,
    HighwayNodeRecord,
    LatLngPoint,
)
from backend.service.polyline import simplify_polyline

_NODE_RE = re.compile(
    r"([一-龥ぁ-んァ-ヶーA-Za-z0-9]+?(?:(?:SA|PA)・スマートIC|スマートIC|本線料金所|料金所|IC|JCT|SA|PA))"
)
_RANGE_SEP_RE = re.compile(r"[→〜～]")
_MOTORWAY_WEIGHT = 1.0
_MOTORWAY_LINK_WEIGHT = 1.5
_AREA_MARGIN_DEG = 0.6
_EARTH_RADIUS_M = 6371000.0


def haversine_distance_m(point_a: LatLngPoint, point_b: LatLngPoint) -> float:
    """2点間の概算距離（メートル）を返す。"""
    rad = math.pi / 180.0
    dlat = (point_b[0] - point_a[0]) * rad
    dlon = (point_b[1] - point_a[1]) * rad
    sin_lat = math.sin(dlat / 2.0)
    sin_lon = math.sin(dlon / 2.0)
    hav = sin_lat * sin_lat + math.cos(point_a[0] * rad) * math.cos(point_b[0] * rad) * sin_lon * sin_lon
    return _EARTH_RADIUS_M * 2.0 * math.atan2(math.sqrt(hav), math.sqrt(1.0 - hav))


def normalize_facility_name(raw_name: str) -> str:
    """全角半角・空白を正規化した施設名キーを返す。"""
    text = unicodedata.normalize("NFKC", raw_name).strip()
    return re.sub(r"\s+", "", text)


def extract_facility_names(section: str) -> list[str]:
    """区間文字列から施設名を抽出する（区間記号がなければ単一地点として最大1件）。"""
    normalized = unicodedata.normalize("NFKC", section or "")
    normalized = re.sub(r"[()（）]", " ", normalized)
    max_nodes = 2 if _RANGE_SEP_RE.search(normalized) else 1
    found: list[str] = []
    for match in _NODE_RE.finditer(normalized):
        name = normalize_facility_name(match.group(1))
        if name and name not in found:
            found.append(name)
        if len(found) >= max_nodes:
            break
    return found


def build_facility_lookup_keys(facility_name: str) -> list[str]:
    """表記揺れ吸収用の検索キー候補リストを返す。"""
    base = normalize_facility_name(facility_name)
    candidates = [base]
    if "・" in base:
        candidates.append(base.split("・", 1)[0])
    if base.endswith("スマートIC"):
        stem = base.removesuffix("スマートIC")
        candidates.extend([f"{stem}SA", f"{stem}PA", f"{stem}IC"])
    elif base.endswith("料金所"):
        stem = base.removesuffix("本線料金所").removesuffix("料金所")
        candidates.append(f"{stem}IC")
    return list(dict.fromkeys(item for item in candidates if item))


def is_point_within_bounds(
    point: LatLngPoint,
    bounds: BoundingBox | None,
    margin_deg: float = _AREA_MARGIN_DEG,
) -> bool:
    """座標が対象エリア境界（マージン含む）内に収まるか判定する。"""
    if bounds is None:
        return True
    south, west, north, east = bounds
    return (south - margin_deg) <= point[0] <= (north + margin_deg) and (west - margin_deg) <= point[1] <= (
        east + margin_deg
    )


@dataclass(frozen=True)
class GraphResolutionResult:
    """区間探索の結果（座標列と未解決施設名一覧）。"""

    points: list[LatLngPoint]
    unresolved_names: list[str]


class HighwayGraph:
    """インメモリ展開した高速道路本線専用グラフでIC間本線経路を探索するクラス。"""

    def __init__(
        self,
        nodes: list[HighwayNodeRecord],
        links: list[HighwayLinkRecord],
        facilities: list[HighwayFacilityRecord],
    ) -> None:
        """ノード・リンク・施設レコードから隣接リストと施設索引を構築する。"""
        self._coords: dict[int, LatLngPoint] = {
            item.node_id: (item.latitude, item.longitude) for item in nodes
        }
        self._adjacency: dict[int, list[tuple[int, float]]] = {}
        self._node_roads: dict[int, set[str]] = {}
        for link in links:
            weight = link.distance_m * (
                _MOTORWAY_WEIGHT if link.highway_type == "motorway" else _MOTORWAY_LINK_WEIGHT
            )
            self._adjacency.setdefault(link.from_node_id, []).append((link.to_node_id, weight))
            self._adjacency.setdefault(link.to_node_id, []).append((link.from_node_id, weight))
            self._record_road_tag(link.from_node_id, link.road_name, link.road_ref)
            self._record_road_tag(link.to_node_id, link.road_name, link.road_ref)

        self._facilities: list[HighwayFacilityRecord] = list(facilities)
        self._by_exact_name: dict[str, list[HighwayFacilityRecord]] = {}
        for fac in facilities:
            self._by_exact_name.setdefault(fac.normalized_name, []).append(fac)

    def _record_road_tag(self, node_id: int, road_name: str, road_ref: str) -> None:
        """ノードに接続する路線名・路線番号を索引へ登録する。"""
        bucket = self._node_roads.setdefault(node_id, set())
        if road_name:
            bucket.add(normalize_facility_name(road_name))
        if road_ref:
            bucket.add(normalize_facility_name(road_ref))

    def _matches_road(self, node_id: int, road_name: str) -> bool:
        """指定ノードの接続リンクが対象路線名と一致するか判定する。"""
        cleaned = normalize_facility_name(road_name)
        if not cleaned:
            return True
        tags = self._node_roads.get(node_id)
        if not tags:
            return False
        short_key = cleaned.removesuffix("自動車道").removesuffix("道")
        return any(cleaned in tag or (short_key and short_key in tag) for tag in tags)

    def find_facility_nodes(
        self,
        facility_name: str,
        road_name: str = "",
        area_bounds: BoundingBox | None = None,
    ) -> list[int]:
        """施設名・路線名・エリア境界に一致する本線ノードID一覧を返す。"""
        candidates: list[HighwayFacilityRecord] = []
        for key in build_facility_lookup_keys(facility_name):
            exact = self._by_exact_name.get(key)
            if exact:
                candidates.extend(exact)
                break
        if not candidates:
            target = normalize_facility_name(facility_name)
            candidates = [fac for fac in self._facilities if target in fac.normalized_name]

        in_area = [
            fac for fac in candidates if is_point_within_bounds((fac.latitude, fac.longitude), area_bounds)
        ]
        filtered = in_area or candidates
        road_matched = [fac for fac in filtered if self._matches_road(fac.node_id, road_name)]
        selected = road_matched or filtered
        return list(dict.fromkeys(fac.node_id for fac in selected if fac.node_id in self._coords))

    def shortest_path_points(self, start_nodes: list[int], end_nodes: set[int]) -> list[LatLngPoint]:
        """複数始点・複数終点間で Dijkstra 最短高速本線ポリラインを求める。"""
        heap: list[tuple[float, int]] = []
        dist_map: dict[int, float] = {}
        prev_map: dict[int, int] = {}
        for node_id in start_nodes:
            dist_map[node_id] = 0.0
            heapq.heappush(heap, (0.0, node_id))

        goal = self._run_dijkstra(heap, dist_map, prev_map, end_nodes)
        if goal is None:
            return []

        node_path = [goal]
        cursor = goal
        while cursor in prev_map:
            cursor = prev_map[cursor]
            node_path.append(cursor)
        node_path.reverse()
        raw_points = [self._coords[nid] for nid in node_path if nid in self._coords]
        return simplify_polyline(raw_points)

    def _run_dijkstra(
        self,
        heap: list[tuple[float, int]],
        dist_map: dict[int, float],
        prev_map: dict[int, int],
        end_nodes: set[int],
    ) -> int | None:
        """優先度キューで最短到達終点ノードを探索する。"""
        while heap:
            cost, current = heapq.heappop(heap)
            if current in end_nodes:
                return current
            if cost > dist_map.get(current, float("inf")):
                continue
            for neighbor, weight in self._adjacency.get(current, ()):
                next_cost = cost + weight
                if next_cost < dist_map.get(neighbor, float("inf")):
                    dist_map[neighbor] = next_cost
                    prev_map[neighbor] = current
                    heapq.heappush(heap, (next_cost, neighbor))
        return None

    def resolve_section(
        self,
        section: str,
        road_name: str = "",
        area_bounds: BoundingBox | None = None,
    ) -> GraphResolutionResult:
        """規制区間文字列から本線ポリラインまたは単一地点座標を解決する。"""
        names = extract_facility_names(section)
        unresolved: list[str] = []
        resolved_groups: list[list[int]] = []
        for name in names:
            found = self.find_facility_nodes(name, road_name=road_name, area_bounds=area_bounds)
            if found:
                resolved_groups.append(found)
            else:
                unresolved.append(name)

        if len(resolved_groups) >= 2:
            path = self.shortest_path_points(resolved_groups[0], set(resolved_groups[1]))
            if path:
                return GraphResolutionResult(points=path, unresolved_names=unresolved)
            return GraphResolutionResult(
                points=[self._coords[resolved_groups[0][0]], self._coords[resolved_groups[1][0]]],
                unresolved_names=unresolved,
            )

        if len(resolved_groups) == 1:
            return GraphResolutionResult(
                points=[self._coords[resolved_groups[0][0]]],
                unresolved_names=unresolved,
            )
        return GraphResolutionResult(points=[], unresolved_names=unresolved)
