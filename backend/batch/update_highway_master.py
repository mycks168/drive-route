"""高速道路マスタ定期・手動更新バッチ（BAT-001）エントリーポイント。"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

from backend.common.errors import DriveRouteError
from backend.common.logging import log_event
from backend.repository.config import AppSettings, load_app_settings
from backend.repository.highway_master_repo import (
    MIN_PRODUCTION_FACILITY_COUNT,
    MIN_PRODUCTION_LINK_COUNT,
)
from backend.scenario.master_update import MasterUpdateRequest, update_highway_master


def build_batch_parser() -> argparse.ArgumentParser:
    """マスタ更新バッチの引数パーサーを構築する。"""
    parser = argparse.ArgumentParser(description="ローカル高速道路マスタ更新バッチ（BAT-001）")
    parser.add_argument("--pbf-url", default=None, help="Geofabrik PBF ダウンロードURL（省略時は既定URL）")
    parser.add_argument("--local-pbf", default=None, help="ローカルの PBF ファイルパス（検証・オフライン構築用）")
    parser.add_argument("--output", default=None, help="出力先 SQLite マスタパス")
    parser.add_argument("--min-facilities", type=int, default=MIN_PRODUCTION_FACILITY_COUNT, help="最小施設数しきい値")
    parser.add_argument("--min-links", type=int, default=MIN_PRODUCTION_LINK_COUNT, help="最小リンク数しきい値")
    return parser


def run_batch(argv: list[str] | None = None, settings: AppSettings | None = None) -> int:
    """マスタ更新バッチを実行し終了コード（0=正常 / 1=エラー）を返す。"""
    parser = build_batch_parser()
    args = parser.parse_args(argv)
    active_settings = settings or load_app_settings()

    request = MasterUpdateRequest(
        target_db_path=Path(args.output) if args.output else active_settings.master_db_path,
        pbf_url=args.pbf_url or active_settings.pbf_url,
        local_pbf_path=Path(args.local_pbf) if args.local_pbf else None,
        min_facilities=args.min_facilities,
        min_links=args.min_links,
    )
    try:
        summary = update_highway_master(request)
    except DriveRouteError as exc:
        log_event("ERROR", "master_update_failed", error_code=exc.error_code, detail=exc.detail)
        print(f"マスタ更新に失敗しました [{exc.error_code}]: {exc.detail}")
        return 1

    if not summary.updated:
        print(f"PBFに変更がないためマスタ更新をスキップしました（{summary.elapsed_seconds}s）。")
        return 0

    meta = summary.metadata
    if meta is not None:
        print(
            f"高速道路マスタを更新しました: version={meta.version_id}, "
            f"facilities={meta.facility_count}, links={meta.link_count}, elapsed={summary.elapsed_seconds}s"
        )
    return 0


def batch_entry() -> None:  # pragma: no cover
    """console_scripts 用エントリーポイント。"""
    sys.exit(run_batch())
