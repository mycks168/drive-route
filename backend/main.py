"""Webサーバー起動エントリーポイント。"""

from __future__ import annotations

import sys

import uvicorn

from backend.api.app import create_default_app
from backend.common.errors import DriveRouteError
from backend.common.logging import log_event
from backend.repository.config import load_app_settings, resolve_bearer_token
from backend.repository.highway_master_repo import load_master_graph


def run_server() -> None:
    """ローカル高速道路マスタを読み込んで Uvicorn サーバーを起動する。"""
    settings = load_app_settings()
    try:
        metadata, graph = load_master_graph(settings.master_db_path)
    except DriveRouteError as exc:
        log_event("ERROR", "startup_failed", error_code=exc.error_code, detail=exc.detail)
        sys.stderr.write(f"起動エラー [{exc.error_code}]: {exc.detail}\n")
        sys.exit(1)

    token = resolve_bearer_token(settings.config_dir)
    app = create_default_app(
        bearer_token=token,
        master_metadata=metadata,
        highway_graph=graph,
        config_dir=settings.config_dir,
    )
    uvicorn.run(app, host=settings.host, port=settings.port)


if __name__ == "__main__":  # pragma: no cover
    run_server()
