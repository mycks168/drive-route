"""高速道路マスタ定期・手動更新シナリオ（FN-006 / BAT-001）。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
import tempfile
import time

from backend.common.logging import log_event
from backend.entity.models import MasterMetadata
from backend.repository.highway_master_repo import (
    MIN_PRODUCTION_FACILITY_COUNT,
    MIN_PRODUCTION_LINK_COUNT,
    promote_master_database,
    read_master_metadata,
    write_master_database,
)
from backend.repository.pbf_extractor import (
    download_pbf_conditional,
    extract_highway_data_from_pbf,
)


@dataclass(frozen=True)
class MasterUpdateRequest:
    """マスタ更新実行パラメータ。"""

    target_db_path: Path
    pbf_url: str
    local_pbf_path: Path | None = None
    min_facilities: int = MIN_PRODUCTION_FACILITY_COUNT
    min_links: int = MIN_PRODUCTION_LINK_COUNT


@dataclass(frozen=True)
class MasterUpdateSummary:
    """マスタ更新の実行結果サマリ。"""

    updated: bool
    metadata: MasterMetadata | None
    elapsed_seconds: float


def update_highway_master(request: MasterUpdateRequest) -> MasterUpdateSummary:
    """PBF取得・2パス抽出・件数検証・.bak退避・原子的差替を実行する。"""
    start_time = time.perf_counter()
    existing = read_master_metadata(request.target_db_path)

    request.target_db_path.parent.mkdir(parents=True, exist_ok=True)
    # 同一ファイルシステム上で原子的リネームするため、本番マスタと同じディレクトリ配下を作業領域にする
    with tempfile.TemporaryDirectory(
        prefix="drive-route-master-",
        dir=request.target_db_path.parent,
    ) as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        if request.local_pbf_path is not None:
            pbf_path = request.local_pbf_path
            etag = None
        else:
            pbf_path = tmp_dir / "source.osm.pbf"
            dl_result = download_pbf_conditional(
                url=request.pbf_url,
                dest_path=pbf_path,
                etag=existing.source_etag if existing else None,
                last_modified=existing.built_at_utc if existing else None,
            )
            if not dl_result.modified:
                elapsed = round(time.perf_counter() - start_time, 2)
                log_event("INFO", "master_update_skipped", reason="not_modified", elapsed_s=elapsed)
                return MasterUpdateSummary(updated=False, metadata=existing, elapsed_seconds=elapsed)
            etag = dl_result.etag

        extracted = extract_highway_data_from_pbf(pbf_path)
        now_utc = datetime.now(tz=UTC)
        metadata = MasterMetadata(
            version_id=now_utc.strftime("%Y%m%dT%H%M%SZ"),
            built_at_utc=now_utc.isoformat(),
            source_url=str(request.local_pbf_path or request.pbf_url),
            source_etag=etag,
            facility_count=len(extracted.facilities),
            link_count=len(extracted.links),
        )
        staged_db_path = tmp_dir / "staged_master.sqlite3"
        write_master_database(
            db_path=staged_db_path,
            metadata=metadata,
            nodes=extracted.nodes,
            links=extracted.links,
            facilities=extracted.facilities,
        )
        promoted = promote_master_database(
            staged_db_path=staged_db_path,
            target_db_path=request.target_db_path,
            min_facilities=request.min_facilities,
            min_links=request.min_links,
        )

    elapsed = round(time.perf_counter() - start_time, 2)
    log_event(
        "INFO",
        "master_updated",
        version_id=promoted.version_id,
        facility_count=promoted.facility_count,
        link_count=promoted.link_count,
        elapsed_s=elapsed,
    )
    return MasterUpdateSummary(updated=True, metadata=promoted, elapsed_seconds=elapsed)
