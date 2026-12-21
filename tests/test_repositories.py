"""リポジトリ層（設定・SQLiteマスタ・外部クライアント・PBF抽出）の単体テスト。"""

from __future__ import annotations

from pathlib import Path
import sqlite3
from unittest.mock import MagicMock, patch

import httpx
import pytest

from backend.common.errors import ExternalApiError, MasterNotReadyError
from backend.entity.models import MasterMetadata
from backend.repository import (
    config,
    google_routes_client,
    here_clients,
    highway_master_repo,
    ihighway_client,
)
from tests.conftest import build_sample_master_db


def test_config_loaders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """環境変数・設定ファイル・自動トークン生成の動作を確認する。"""
    monkeypatch.setenv("DRIVE_ROUTE_HOST", "127.0.0.1")
    monkeypatch.setenv("DRIVE_ROUTE_PORT", "9001")
    monkeypatch.setenv("DRIVE_ROUTE_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("DRIVE_ROUTE_MASTER_DB", str(tmp_path / "m.sqlite3"))
    monkeypatch.setenv("DRIVE_ROUTE_PBF_URL", "https://example.com/jp.pbf")
    settings = config.load_app_settings()
    assert settings.port == 9001

    monkeypatch.delenv("DRIVE_ROUTE_API_TOKEN", raising=False)
    token1 = config.resolve_bearer_token(tmp_path)
    token2 = config.resolve_bearer_token(tmp_path)
    assert token1 == token2
    assert (tmp_path / "api_token").stat().st_mode & 0o777 == 0o600

    monkeypatch.setenv("DRIVE_ROUTE_API_TOKEN", "env-token")
    assert config.resolve_bearer_token(tmp_path) == "env-token"

    monkeypatch.delenv("GOOGLE_ROUTES_API_KEY", raising=False)
    monkeypatch.delenv("HERE_API_KEY", raising=False)
    monkeypatch.delenv("DRIVE_ROUTE_REGULATIONS_URL", raising=False)
    assert config.resolve_google_routes_key(tmp_path) is None
    assert config.resolve_here_api_key(tmp_path) is None
    assert config.resolve_regulations_url(tmp_path) is None
    (tmp_path / "google-routes.api-key").write_text("g-file-key\n", encoding="utf-8")
    (tmp_path / "here.api-key").write_text("h-file-key\n", encoding="utf-8")
    (tmp_path / "regulations.url").write_text("https://example.com/reg.json\n", encoding="utf-8")
    assert config.resolve_google_routes_key(tmp_path) == "g-file-key"
    assert config.resolve_here_api_key(tmp_path) == "h-file-key"
    assert config.resolve_regulations_url(tmp_path) == "https://example.com/reg.json"

    monkeypatch.setenv("GOOGLE_ROUTES_API_KEY", "g-env")
    monkeypatch.setenv("HERE_API_KEY", "h-env")
    monkeypatch.setenv("DRIVE_ROUTE_REGULATIONS_URL", "https://example.com/env.json")
    assert config.resolve_google_routes_key(tmp_path) == "g-env"
    assert config.resolve_here_api_key(tmp_path) == "h-env"
    assert config.resolve_regulations_url(tmp_path) == "https://example.com/env.json"


def test_highway_master_repo_lifecycle_and_errors(tmp_path: Path) -> None:
    """SQLite マスタの生成・読込・検証・原子的差替・異常系を確認する。"""
    missing = tmp_path / "missing.sqlite3"
    assert highway_master_repo.read_master_metadata(missing) is None
    with pytest.raises(MasterNotReadyError):
        highway_master_repo.load_master_graph(missing)

    broken = tmp_path / "broken.sqlite3"
    broken.write_text("not-a-db", encoding="utf-8")
    with pytest.raises(MasterNotReadyError):
        highway_master_repo.read_master_metadata(broken)

    empty_db = tmp_path / "empty.sqlite3"
    conn = sqlite3.connect(empty_db)
    conn.execute(
        "CREATE TABLE master_metadata (version_id TEXT, built_at_utc TEXT, source_url TEXT, "
        "source_etag TEXT, facility_count INT, link_count INT)"
    )
    conn.commit()
    conn.close()
    assert highway_master_repo.read_master_metadata(empty_db) is None
    with pytest.raises(MasterNotReadyError):
        highway_master_repo.load_master_graph(empty_db)
    with pytest.raises(MasterNotReadyError):
        highway_master_repo.promote_master_database(empty_db, tmp_path / "out.sqlite3")

    partial_db = tmp_path / "partial.sqlite3"
    conn2 = sqlite3.connect(partial_db)
    conn2.execute(
        "CREATE TABLE master_metadata (version_id TEXT, built_at_utc TEXT, source_url TEXT, "
        "source_etag TEXT, facility_count INT, link_count INT)"
    )
    conn2.execute("INSERT INTO master_metadata VALUES ('v1', '2026', 'u', NULL, 1, 1)")
    conn2.commit()
    conn2.close()
    with pytest.raises(MasterNotReadyError):
        highway_master_repo.load_master_graph(partial_db)

    staged = tmp_path / "staged.sqlite3"
    target = tmp_path / "prod.sqlite3"
    build_sample_master_db(staged)
    # 既存ファイルがある状態での上書き作成も確認
    build_sample_master_db(staged)

    with pytest.raises(MasterNotReadyError):
        highway_master_repo.promote_master_database(staged, target, min_facilities=100, min_links=100)

    build_sample_master_db(target)
    promoted = highway_master_repo.promote_master_database(staged, target, min_facilities=1, min_links=1)
    assert isinstance(promoted, MasterMetadata)
    assert (tmp_path / "prod.sqlite3.bak").is_file()


def test_promote_master_exdev_fallback(tmp_path: Path) -> None:
    """クロスデバイス（EXDEV）時は同一ディレクトリ経由で安全に差し替え、他のOSErrorは再送出することを確認する。"""
    target = tmp_path / "prod.sqlite3"
    build_sample_master_db(target)
    staged_exdev = tmp_path / "staged_exdev.sqlite3"
    build_sample_master_db(staged_exdev)
    real_replace = Path.replace

    def fake_exdev_once(self: Path, dst: Path) -> Path:
        if self == staged_exdev:
            raise OSError(18, "Invalid cross-device link")
        return real_replace(self, dst)

    with patch.object(Path, "replace", fake_exdev_once):
        promoted2 = highway_master_repo.promote_master_database(staged_exdev, target, min_facilities=1, min_links=1)
    assert isinstance(promoted2, MasterMetadata)
    assert not staged_exdev.exists()

    staged_err = tmp_path / "staged_err.sqlite3"
    build_sample_master_db(staged_err)
    with (
        patch.object(Path, "replace", side_effect=OSError(13, "Permission denied")),
        pytest.raises(OSError),
    ):
        highway_master_repo.promote_master_database(staged_err, target, min_facilities=1, min_links=1)


def test_google_routes_client() -> None:
    """Google Routes API クライアントの正常系・座標指定・経由地・エラー系を確認する。"""
    sample_json = {
        "routes": [
            {
                "routeLabels": ["DEFAULT_ROUTE"],
                "description": "中央自動車道",
                "distanceMeters": 270000,
                "duration": "12600s",
                "staticDuration": "12000s",
                "polyline": {"encodedPolyline": "_p~iF~ps|U_ulLnnqC"},
                "legs": [
                    {
                        "startLocation": {"latLng": {"latitude": 35.17, "longitude": 136.88}},
                        "endLocation": {"latLng": {"latitude": 36.34, "longitude": 138.63}},
                    }
                ],
            },
            {
                "routeLabels": [],
                "description": "",
                "distanceMeters": "bad",
                "duration": "bad",
                "legs": [{"startLocation": {"latLng": "bad"}}],
            },
        ]
    }
    mock_resp = MagicMock()
    mock_resp.json.return_value = sample_json
    mock_resp.raise_for_status.return_value = None

    with patch("backend.repository.google_routes_client.httpx.post", return_value=mock_resp) as mock_post:
        routes = google_routes_client.fetch_google_routes(
            api_key="k",
            origin="35.17,136.88",
            destination="軽井沢駅",
            via="富山駅",
            modifiers=google_routes_client.RouteModifiers(avoid_highways=True, avoid_tolls=True),
        )
    assert mock_post.call_args.kwargs["json"]["routeModifiers"] == {"avoidHighways": True, "avoidTolls": True}
    assert len(routes) == 2
    assert routes[0].is_default is True
    assert routes[0].distance_km == 270.0
    assert routes[1].start_point == (0.0, 0.0)

    mock_empty = MagicMock()
    mock_empty.json.return_value = {"routes": []}
    mock_empty.raise_for_status.return_value = None
    with (
        patch("backend.repository.google_routes_client.httpx.post", return_value=mock_empty),
        pytest.raises(ExternalApiError),
    ):
        google_routes_client.fetch_google_routes(api_key="k", origin="A", destination="B")

    with (
        patch(
            "backend.repository.google_routes_client.httpx.post",
            side_effect=httpx.ConnectError("boom"),
        ),
        pytest.raises(ExternalApiError),
    ):
        google_routes_client.fetch_google_routes(api_key="k", origin="A", destination="B")


def test_here_clients() -> None:
    """HERE Traffic Flow および Geocoding クライアントの正常・異常系を確認する。"""
    flow_json = {
        "results": [
            "skip",
            {"currentFlow": "bad", "location": {}},
            {"currentFlow": {"jamFactor": 1.0, "traversability": "open"}, "location": {"description": "空"}},
            {
                "currentFlow": {"jamFactor": 8.0, "speed": 5.0, "freeFlow": 20.0, "traversability": "open"},
                "location": {
                    "description": "東名高速",
                    "functionalClass": 1,
                    "shape": {
                        "links": [
                            "bad",
                            {"points": [{"lat": 35.1, "lng": 136.8}]},
                            {"points": "bad"},
                            {
                                "functionalClass": 1,
                                "points": [
                                    "bad",
                                    {"lat": 35.1, "lng": 136.8},
                                    {"lat": 35.2, "lng": 136.9},
                                ],
                            },
                        ]
                    },
                },
            },
            {
                "currentFlow": {"jamFactor": 5.0, "speed": 10.0, "traversability": "open"},
                "location": {"description": "リンクなし道路"},
            },
        ]
    }
    mock_flow = MagicMock()
    mock_flow.json.return_value = flow_json
    mock_flow.raise_for_status.return_value = None
    with patch("backend.repository.here_clients.httpx.get", return_value=mock_flow):
        res = here_clients.fetch_here_traffic_flow(
            api_key="h", bbox=(35.0, 136.0, 35.5, 137.0), functional_classes="1,2"
        )
    assert len(res.segments) == 1
    assert len(res.road_summaries) == 2

    assert here_clients.parse_here_flow_payload({"results": "bad"}).segments == []

    mock_non_dict = MagicMock()
    mock_non_dict.json.return_value = []
    mock_non_dict.raise_for_status.return_value = None
    with patch("backend.repository.here_clients.httpx.get", return_value=mock_non_dict):
        assert here_clients.fetch_here_traffic_flow(api_key="h", bbox=(35.0, 136.0, 35.5, 137.0), functional_classes="1").segments == []

    with (
        patch("backend.repository.here_clients.httpx.get", side_effect=httpx.ConnectError("err")),
        pytest.raises(ExternalApiError),
    ):
        here_clients.fetch_here_traffic_flow(api_key="h", bbox=(35.0, 136.0, 35.5, 137.0), functional_classes="1")

    mock_geo = MagicMock()
    mock_geo.json.return_value = {"items": [{"position": {"lat": 35.17, "lng": 136.88}}]}
    mock_geo.raise_for_status.return_value = None
    with patch("backend.repository.here_clients.httpx.get", return_value=mock_geo):
        assert here_clients.fetch_here_geocode("h", "名古屋駅") == (35.17, 136.88)

    for bad_payload in ({"items": []}, {"items": [{"position": "bad"}]}, {"items": [{"position": {"lat": "x"}}]}):
        mock_bad = MagicMock()
        mock_bad.json.return_value = bad_payload
        mock_bad.raise_for_status.return_value = None
        with (
            patch("backend.repository.here_clients.httpx.get", return_value=mock_bad),
            pytest.raises(ExternalApiError),
        ):
            here_clients.fetch_here_geocode("h", "不明")

    with (
        patch("backend.repository.here_clients.httpx.get", side_effect=httpx.ConnectError("err")),
        pytest.raises(ExternalApiError),
    ):
        here_clients.fetch_here_geocode("h", "名古屋駅")


def test_ihighway_client() -> None:
    """iHighway JSON パーサ（通常・ramp・異常系）を確認する。"""
    payload = {
        "updated": "202612211200",
        "area03": {
            "trafficInfo": {
                "closed": [
                    "skip",
                    {"roadName": "", "info": []},
                    {
                        "roadName": "中央道",
                        "info": [
                            {
                                "title": "飯田山本IC→小淵沢IC",
                                "direction": "上り：東京方面",
                                "reason": "雪",
                                "distance": "5.5km",
                                "passing": {"time": "20分"},
                            }
                        ],
                    },
                ],
                "ramp": [
                    {
                        "roadName": "東名",
                        "ic": [
                            "skip",
                            {"info": [{"title": "横浜青葉IC付近", "direction": "上り", "reason": "工事"}]},
                        ],
                    },
                    {"roadName": "名神", "ic": "bad"},
                ],
                "jam": [{"roadName": "関越道", "info": "bad"}],
                "unknown": [],
            },
            "otherTrafficInfo": "not-dict",
        },
    }
    mock_resp = MagicMock()
    mock_resp.json.return_value = payload
    mock_resp.raise_for_status.return_value = None
    with patch("backend.repository.ihighway_client.httpx.get", return_value=mock_resp):
        snap = ihighway_client.fetch_ihighway_snapshot("https://example.com/traffic.json")
    assert snap.updated_at_jst == "2026-12-21T12:00:00+09:00"
    assert len(snap.events) == 2

    assert ihighway_client.parse_ihighway_json({"updated": "raw"}).updated_at_jst == "raw"

    mock_non_dict = MagicMock()
    mock_non_dict.json.return_value = []
    mock_non_dict.raise_for_status.return_value = None
    with (
        patch("backend.repository.ihighway_client.httpx.get", return_value=mock_non_dict),
        pytest.raises(ExternalApiError),
    ):
        ihighway_client.fetch_ihighway_snapshot("https://example.com/traffic.json")

    with (
        patch("backend.repository.ihighway_client.httpx.get", side_effect=httpx.ConnectError("err")),
        pytest.raises(ExternalApiError),
    ):
        ihighway_client.fetch_ihighway_snapshot("https://example.com/traffic.json")
