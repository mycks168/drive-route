"""テスト共通フィクスチャ。"""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.entity.models import (
    HighwayFacilityRecord,
    HighwayLinkRecord,
    HighwayNodeRecord,
    MasterMetadata,
)
from backend.repository.highway_master_repo import load_master_graph, write_master_database
from backend.service.highway_graph import HighwayGraph


def build_sample_master_db(db_path: Path) -> MasterMetadata:
    """テスト用の軽量 SQLite 高速道路マスタを生成する。"""
    nodes = [
        HighwayNodeRecord(node_id=1, latitude=37.0909, longitude=138.2295),
        HighwayNodeRecord(node_id=2, latitude=36.6337, longitude=138.5844),
        HighwayNodeRecord(node_id=3, latitude=36.3152, longitude=138.7740),
        HighwayNodeRecord(node_id=10, latitude=35.1617, longitude=138.6193),
        HighwayNodeRecord(node_id=20, latitude=35.4671, longitude=137.7598),
        HighwayNodeRecord(node_id=21, latitude=35.8702, longitude=138.3096),
    ]
    links = [
        HighwayLinkRecord(1, 2, "motorway", "E18", "上信越自動車道", 60000.0),
        HighwayLinkRecord(2, 3, "motorway", "E18", "上信越自動車道", 40000.0),
        HighwayLinkRecord(20, 21, "motorway_link", "E19", "中央自動車道", 70000.0),
    ]
    facilities = [
        HighwayFacilityRecord("上越高田IC", "上越高田IC", "motorway_junction", "E18", 1, 37.0909, 138.2295),
        HighwayFacilityRecord("松井田妙義IC", "松井田妙義IC", "motorway_junction", "E18", 3, 36.3152, 138.7740),
        HighwayFacilityRecord("富士川SA", "富士川SA", "services", "E1", 10, 35.1617, 138.6193),
        HighwayFacilityRecord("飯田山本IC", "飯田山本IC", "motorway_junction", "E19", 20, 35.4671, 137.7598),
        HighwayFacilityRecord("小淵沢IC", "小淵沢IC", "motorway_junction", "E20", 21, 35.8702, 138.3096),
    ]
    metadata = MasterMetadata(
        version_id="20261221T000000Z",
        built_at_utc="2026-12-21T00:00:00+00:00",
        source_url="https://example.com/japan.osm.pbf",
        source_etag='"test-etag"',
        facility_count=len(facilities),
        link_count=len(links),
    )
    write_master_database(db_path, metadata, nodes, links, facilities)
    return metadata


@pytest.fixture
def sample_master(tmp_path: Path) -> tuple[Path, MasterMetadata, HighwayGraph]:
    """軽量 SQLite 高速道路マスタとロード済みグラフを返すフィクスチャ。"""
    db_path = tmp_path / "highway_master.sqlite3"
    build_sample_master_db(db_path)
    meta, graph = load_master_graph(db_path)
    return db_path, meta, graph
