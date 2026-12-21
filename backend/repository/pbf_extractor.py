"""Geofabrik 日本 PBF の条件付きダウンロードおよび pyosmium 2パス抽出リポジトリ。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import time
from typing import Protocol

import httpx
import osmium

from backend.common.errors import ExternalApiError
from backend.entity.models import (
    HighwayFacilityRecord,
    HighwayLinkRecord,
    HighwayNodeRecord,
)
from backend.service.highway_graph import haversine_distance_m, normalize_facility_name

PBF_CONNECT_TIMEOUT_SECONDS = 15.0
PBF_READ_TIMEOUT_SECONDS = 120.0
PBF_RETRY_DELAYS_SECONDS = (10.0, 30.0)
PBF_USER_AGENT = "drive-route/1.0"
_MOTORWAY_TYPES = frozenset({"motorway", "motorway_link"})
_FACILITY_TYPES = frozenset({"motorway_junction", "services", "rest_area"})


@dataclass(frozen=True)
class PbfDownloadResult:
    """条件付きGETによる PBF ダウンロード結果。"""

    modified: bool
    etag: str | None


@dataclass(frozen=True)
class ExtractedHighwayData:
    """PBF 2パス抽出で得た高速道路ノード・リンク・施設一覧。"""

    nodes: list[HighwayNodeRecord]
    links: list[HighwayLinkRecord]
    facilities: list[HighwayFacilityRecord]


def _download_pbf_once(
    url: str,
    dest_path: Path,
    headers: dict[str, str],
    timeout: httpx.Timeout,
) -> PbfDownloadResult:
    """1回分の条件付きGETストリーミングダウンロードを実行する。"""
    with httpx.stream("GET", url, headers=headers, timeout=timeout, follow_redirects=True) as resp:
        if resp.status_code == 304:
            return PbfDownloadResult(modified=False, etag=headers.get("If-None-Match"))
        resp.raise_for_status()
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        with dest_path.open("wb") as file_obj:
            for chunk in resp.iter_bytes(chunk_size=1024 * 256):
                file_obj.write(chunk)
        return PbfDownloadResult(modified=True, etag=resp.headers.get("ETag"))


def download_pbf_conditional(
    url: str,
    dest_path: Path,
    etag: str | None = None,
    last_modified: str | None = None,
) -> PbfDownloadResult:
    """Geofabrik PBF を条件付きGET・ストリーミング・指数バックオフリトライ付きで取得する。"""
    headers: dict[str, str] = {"User-Agent": PBF_USER_AGENT}
    if etag:
        headers["If-None-Match"] = etag
    if last_modified:
        headers["If-Modified-Since"] = last_modified

    timeout = httpx.Timeout(
        connect=PBF_CONNECT_TIMEOUT_SECONDS,
        read=PBF_READ_TIMEOUT_SECONDS,
        write=30.0,
        pool=15.0,
    )
    last_error: Exception | None = None
    attempts = len(PBF_RETRY_DELAYS_SECONDS) + 1

    for attempt in range(attempts):
        try:
            return _download_pbf_once(url, dest_path, headers, timeout)
        except httpx.HTTPError as exc:
            last_error = exc
            if attempt < len(PBF_RETRY_DELAYS_SECONDS):
                time.sleep(PBF_RETRY_DELAYS_SECONDS[attempt])

    raise ExternalApiError(
        f"PBFファイルのダウンロードに失敗しました ({url}): {last_error}",
        error_code="E-3004",
    )


class _OsmNodeRef(Protocol):
    """pyosmium ウェイ内ノード参照の最小プロトコル。"""

    @property
    def ref(self) -> int:
        """参照先ノードIDを返す。"""


class _OsmLocation(Protocol):
    """pyosmium ノード位置情報の最小プロトコル。"""

    @property
    def lat(self) -> float:
        """緯度を返す。"""

    @property
    def lon(self) -> float:
        """経度を返す。"""


class _OsmWay(Protocol):
    """pyosmium Way オブジェクトの最小プロトコル。"""

    @property
    def tags(self) -> dict[str, str]:
        """タグ辞書を返す。"""

    @property
    def nodes(self) -> list[_OsmNodeRef]:
        """構成ノード参照一覧を返す。"""


class _OsmNode(Protocol):
    """pyosmium Node オブジェクトの最小プロトコル。"""

    @property
    def id(self) -> int:
        """ノードIDを返す。"""

    @property
    def tags(self) -> dict[str, str]:
        """タグ辞書を返す。"""

    @property
    def location(self) -> _OsmLocation:
        """座標を返す。"""


class _WayCollector(osmium.SimpleHandler):  # type: ignore[misc]  # osmium.SimpleHandler はC++拡張でmypy型スタブ未提供のため
    """Pass 1: 高速道路本線・ランプ way と参照ノードIDを収集する。"""

    def __init__(self) -> None:
        """収集用コンテナを初期化する。"""
        super().__init__()
        self.ways: list[tuple[str, str, str, list[int]]] = []
        self.needed_nodes: set[int] = set()

    def way(self, osm_way: _OsmWay) -> None:
        """motorway / motorway_link の way だけを保持する。"""
        hw = osm_way.tags.get("highway")
        if hw not in _MOTORWAY_TYPES:
            return
        node_refs = [int(node.ref) for node in osm_way.nodes]
        if len(node_refs) < 2:
            return
        self.ways.append((str(hw), str(osm_way.tags.get("ref", "")), str(osm_way.tags.get("name", "")), node_refs))
        self.needed_nodes.update(node_refs)


class _NodeCollector(osmium.SimpleHandler):  # type: ignore[misc]  # osmium.SimpleHandler はC++拡張でmypy型スタブ未提供のため
    """Pass 2: 必要ノード座標および高速道路施設ノードを収集する。"""

    def __init__(self, needed_nodes: set[int]) -> None:
        """Pass 1 で収集した必要ノードID集合を保持する。"""
        super().__init__()
        self.needed_nodes = needed_nodes
        self.coords: dict[int, tuple[float, float]] = {}
        self.facilities: list[HighwayFacilityRecord] = []

    def node(self, osm_node: _OsmNode) -> None:
        """対象ノードの座標と施設タグを収集する。"""
        hw = osm_node.tags.get("highway")
        raw_name = str(osm_node.tags.get("name", "")).strip()
        is_facility = hw in _FACILITY_TYPES and bool(raw_name)
        node_id = int(osm_node.id)
        if node_id not in self.needed_nodes and not is_facility:
            return
        lat = round(float(osm_node.location.lat), 5)
        lon = round(float(osm_node.location.lon), 5)
        if node_id in self.needed_nodes:
            self.coords[node_id] = (lat, lon)
        if is_facility and node_id in self.needed_nodes:
            self.facilities.append(
                HighwayFacilityRecord(
                    normalized_name=normalize_facility_name(raw_name),
                    raw_name=raw_name,
                    facility_type=str(hw),
                    road_ref=str(osm_node.tags.get("ref", "")),
                    node_id=node_id,
                    latitude=lat,
                    longitude=lon,
                )
            )


def extract_highway_data_from_pbf(pbf_path: Path) -> ExtractedHighwayData:
    """ローカル PBF ファイルから 2パス抽出で高速道路ノード・リンク・施設を返す。"""
    way_handler = _WayCollector()
    way_handler.apply_file(str(pbf_path))

    node_handler = _NodeCollector(way_handler.needed_nodes)
    node_handler.apply_file(str(pbf_path))

    nodes = [
        HighwayNodeRecord(node_id=nid, latitude=lat, longitude=lon)
        for nid, (lat, lon) in node_handler.coords.items()
    ]
    links: list[HighwayLinkRecord] = []
    for hw, ref, name, node_refs in way_handler.ways:
        for idx in range(len(node_refs) - 1):
            src_id = node_refs[idx]
            dst_id = node_refs[idx + 1]
            if src_id not in node_handler.coords or dst_id not in node_handler.coords:
                continue
            dist = round(haversine_distance_m(node_handler.coords[src_id], node_handler.coords[dst_id]), 1)
            if dist <= 0.0:
                continue
            links.append(
                HighwayLinkRecord(
                    from_node_id=src_id,
                    to_node_id=dst_id,
                    highway_type=hw,
                    road_ref=ref,
                    road_name=name,
                    distance_m=dist,
                )
            )

    return ExtractedHighwayData(nodes=nodes, links=links, facilities=node_handler.facilities)
