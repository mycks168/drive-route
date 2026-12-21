"""SQLiteローカル高速道路マスタの読み書き・検証・原子的差し替えリポジトリ。"""

from __future__ import annotations

import errno
from pathlib import Path
import shutil
import sqlite3

from backend.common.errors import MasterNotReadyError
from backend.entity.models import (
    HighwayFacilityRecord,
    HighwayLinkRecord,
    HighwayNodeRecord,
    MasterMetadata,
)
from backend.service.highway_graph import HighwayGraph

MIN_PRODUCTION_FACILITY_COUNT = 1000
MIN_PRODUCTION_LINK_COUNT = 50000

_SCHEMA_SQL = """
CREATE TABLE master_metadata (
    version_id TEXT PRIMARY KEY,
    built_at_utc TEXT NOT NULL,
    source_url TEXT NOT NULL,
    source_etag TEXT,
    facility_count INTEGER NOT NULL CHECK (facility_count >= 0),
    link_count INTEGER NOT NULL CHECK (link_count >= 0)
);
CREATE TABLE highway_nodes (
    node_id INTEGER PRIMARY KEY,
    latitude REAL NOT NULL,
    longitude REAL NOT NULL
);
CREATE TABLE highway_links (
    link_id INTEGER PRIMARY KEY AUTOINCREMENT,
    from_node_id INTEGER NOT NULL REFERENCES highway_nodes(node_id),
    to_node_id INTEGER NOT NULL REFERENCES highway_nodes(node_id),
    highway_type TEXT NOT NULL,
    road_ref TEXT NOT NULL DEFAULT '',
    road_name TEXT NOT NULL DEFAULT '',
    distance_m REAL NOT NULL CHECK (distance_m > 0.0)
);
CREATE TABLE highway_facilities (
    facility_id INTEGER PRIMARY KEY AUTOINCREMENT,
    normalized_name TEXT NOT NULL,
    raw_name TEXT NOT NULL,
    facility_type TEXT NOT NULL,
    road_ref TEXT NOT NULL DEFAULT '',
    node_id INTEGER NOT NULL REFERENCES highway_nodes(node_id),
    latitude REAL NOT NULL,
    longitude REAL NOT NULL
);
CREATE INDEX idx_links_from ON highway_links(from_node_id);
CREATE INDEX idx_links_to ON highway_links(to_node_id);
CREATE INDEX idx_fac_norm ON highway_facilities(normalized_name);
CREATE INDEX idx_fac_bbox ON highway_facilities(latitude, longitude);
"""


def write_master_database(
    db_path: Path,
    metadata: MasterMetadata,
    nodes: list[HighwayNodeRecord],
    links: list[HighwayLinkRecord],
    facilities: list[HighwayFacilityRecord],
) -> None:
    """新規 SQLite 高速道路マスタファイルを生成して全テーブルを書き込む。"""
    if db_path.exists():
        db_path.unlink()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(_SCHEMA_SQL)
        conn.execute(
            "INSERT INTO master_metadata "
            "(version_id, built_at_utc, source_url, source_etag, facility_count, link_count) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                metadata.version_id,
                metadata.built_at_utc,
                metadata.source_url,
                metadata.source_etag,
                metadata.facility_count,
                metadata.link_count,
            ),
        )
        conn.executemany(
            "INSERT INTO highway_nodes (node_id, latitude, longitude) VALUES (?, ?, ?)",
            [(item.node_id, item.latitude, item.longitude) for item in nodes],
        )
        conn.executemany(
            "INSERT INTO highway_links "
            "(from_node_id, to_node_id, highway_type, road_ref, road_name, distance_m) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [
                (
                    item.from_node_id,
                    item.to_node_id,
                    item.highway_type,
                    item.road_ref,
                    item.road_name,
                    item.distance_m,
                )
                for item in links
            ],
        )
        conn.executemany(
            "INSERT INTO highway_facilities "
            "(normalized_name, raw_name, facility_type, road_ref, node_id, latitude, longitude) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    item.normalized_name,
                    item.raw_name,
                    item.facility_type,
                    item.road_ref,
                    item.node_id,
                    item.latitude,
                    item.longitude,
                )
                for item in facilities
            ],
        )
        conn.commit()
    finally:
        conn.close()


def read_master_metadata(db_path: Path) -> MasterMetadata | None:
    """既存 SQLite マスタのメタ情報を読み込む（未存在時は None）。"""
    if not db_path.is_file():
        return None
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT version_id, built_at_utc, source_url, source_etag, facility_count, link_count "
            "FROM master_metadata LIMIT 1"
        ).fetchone()
    except sqlite3.Error as exc:
        raise MasterNotReadyError(f"高速道路マスタの読み込みに失敗しました ({db_path}): {exc}") from exc
    finally:
        conn.close()
    if row is None:
        return None
    return MasterMetadata(
        version_id=str(row[0]),
        built_at_utc=str(row[1]),
        source_url=str(row[2]),
        source_etag=str(row[3]) if row[3] is not None else None,
        facility_count=int(row[4]),
        link_count=int(row[5]),
    )


def load_master_graph(db_path: Path) -> tuple[MasterMetadata, HighwayGraph]:
    """SQLite マスタから最小列をメモリへ展開し、(メタ情報, HighwayGraph) を返す。"""
    if not db_path.is_file():
        raise MasterNotReadyError(
            f"ローカル高速道路マスタが見つかりません ({db_path})。先に drive-route-update-master を実行してください。"
        )
    metadata = read_master_metadata(db_path)
    if metadata is None:
        raise MasterNotReadyError(f"高速道路マスタにメタ情報がありません ({db_path})。")

    conn = sqlite3.connect(db_path)
    try:
        nodes = [
            HighwayNodeRecord(node_id=int(r[0]), latitude=float(r[1]), longitude=float(r[2]))
            for r in conn.execute("SELECT node_id, latitude, longitude FROM highway_nodes")
        ]
        links = [
            HighwayLinkRecord(
                from_node_id=int(r[0]),
                to_node_id=int(r[1]),
                highway_type=str(r[2]),
                road_ref=str(r[3]),
                road_name=str(r[4]),
                distance_m=float(r[5]),
            )
            for r in conn.execute(
                "SELECT from_node_id, to_node_id, highway_type, road_ref, road_name, distance_m FROM highway_links"
            )
        ]
        facilities = [
            HighwayFacilityRecord(
                normalized_name=str(r[0]),
                raw_name=str(r[1]),
                facility_type=str(r[2]),
                road_ref=str(r[3]),
                node_id=int(r[4]),
                latitude=float(r[5]),
                longitude=float(r[6]),
            )
            for r in conn.execute(
                "SELECT normalized_name, raw_name, facility_type, road_ref, node_id, latitude, longitude "
                "FROM highway_facilities"
            )
        ]
    except sqlite3.Error as exc:
        raise MasterNotReadyError(f"高速道路マスタの展開に失敗しました ({db_path}): {exc}") from exc
    finally:
        conn.close()

    return metadata, HighwayGraph(nodes=nodes, links=links, facilities=facilities)


def promote_master_database(
    staged_db_path: Path,
    target_db_path: Path,
    min_facilities: int = MIN_PRODUCTION_FACILITY_COUNT,
    min_links: int = MIN_PRODUCTION_LINK_COUNT,
) -> MasterMetadata:
    """一時DBの件数を検証し、既存DBを.bakへ退避したうえで原子的に差し替える。"""
    metadata = read_master_metadata(staged_db_path)
    if metadata is None:
        raise MasterNotReadyError(f"構築マスタにメタ情報がありません ({staged_db_path})。")
    if metadata.facility_count < min_facilities or metadata.link_count < min_links:
        raise MasterNotReadyError(
            f"構築マスタの件数が基準未満です "
            f"(facilities={metadata.facility_count} < {min_facilities} または "
            f"links={metadata.link_count} < {min_links})。"
        )
    target_db_path.parent.mkdir(parents=True, exist_ok=True)
    if target_db_path.is_file():
        backup_path = target_db_path.with_suffix(target_db_path.suffix + ".bak")
        shutil.copy2(target_db_path, backup_path)
    try:
        staged_db_path.replace(target_db_path)
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        same_fs_tmp = target_db_path.with_suffix(target_db_path.suffix + ".tmp")
        shutil.copy2(staged_db_path, same_fs_tmp)
        same_fs_tmp.replace(target_db_path)
        staged_db_path.unlink(missing_ok=True)
    return metadata
