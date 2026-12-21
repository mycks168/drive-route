"""シナリオ層・FastAPI・CLI・バッチの結合および単体テスト。"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

from backend.api.app import DEFAULT_FRONTEND_DIR, create_default_app
from backend.batch.update_highway_master import run_batch
from backend.cli.main import run_cli
from backend.common.errors import ConfigurationError, ExternalApiError
from backend.dto.request.models import RouteCompareRequest
from backend.dto.response.models import TrafficFlowSegmentResponse
from backend.entity.models import (
    FlowRoadSummary,
    HighwayFacilityRecord,
    HighwayLinkRecord,
    HighwayNodeRecord,
    MasterMetadata,
    RawRegulationEvent,
)
from backend.main import run_server
from backend.repository.config import AppSettings
from backend.repository.google_routes_client import ComputedRoute
from backend.repository.here_clients import HereFlowResult
from backend.repository.ihighway_client import IHighwaySnapshot
from backend.repository.pbf_extractor import ExtractedHighwayData, PbfDownloadResult
from backend.scenario.master_update import MasterUpdateRequest, update_highway_master
from backend.scenario.route_compare import compare_routes
from backend.scenario.traffic_flow import get_traffic_flow_for_bbox, get_traffic_flow_for_place
from backend.service.highway_graph import HighwayGraph


def _prepare_dummy_keys(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """テスト用のダミーAPIキー・規制URLを配置し環境変数をクリアする。"""
    monkeypatch.delenv("GOOGLE_ROUTES_API_KEY", raising=False)
    monkeypatch.delenv("HERE_API_KEY", raising=False)
    monkeypatch.delenv("DRIVE_ROUTE_REGULATIONS_URL", raising=False)
    (tmp_path / "google-routes.api-key").write_text("g-key\n", encoding="utf-8")
    (tmp_path / "here.api-key").write_text("h-key\n", encoding="utf-8")
    (tmp_path / "regulations.url").write_text("https://example.com/traffic.json\n", encoding="utf-8")


def _sample_computed_route(desc: str, dur: int, static_dur: int, is_default: bool = True) -> ComputedRoute:
    """テスト用の ComputedRoute を生成する。"""
    return ComputedRoute(
        description=desc,
        distance_km=250.0,
        duration_seconds=dur,
        static_duration_seconds=static_dur,
        is_default=is_default,
        start_point=(35.17, 136.88),
        end_point=(36.34, 138.63),
        points=[(35.17, 136.88), (36.34, 138.63)],
    )


def test_compare_routes_scenario_and_partial_warning(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """標準ルート＋経由地並列比較・部分失敗warnings・キー未設定エラーを確認する。"""
    monkeypatch.delenv("GOOGLE_ROUTES_API_KEY", raising=False)
    with pytest.raises(ConfigurationError):
        compare_routes(RouteCompareRequest(origin="名古屋駅", destination="軽井沢駅"), config_dir=tmp_path)

    (tmp_path / "google-routes.api-key").write_text("dummy-google\n", encoding="utf-8")

    def fake_fetch(
        *,
        api_key: str,
        origin: str,
        destination: str,
        via: str | None = None,
        modifiers: object = None,
    ) -> list[ComputedRoute]:
        assert api_key == "dummy-google" and origin and destination and modifiers is not None
        if via == "失敗経由":
            raise ExternalApiError("経由地エラー", "E-3001")
        if via == "富山駅":
            return [_sample_computed_route("北陸自動車道", 14000, 14000, is_default=False)]
        return [
            _sample_computed_route("中央自動車道", 12600, 12000, is_default=True),
            _sample_computed_route("上信越自動車道", 12000, 12000, is_default=False),
        ]

    with patch("backend.scenario.route_compare.fetch_google_routes", side_effect=fake_fetch):
        resp = compare_routes(
            RouteCompareRequest(origin="名古屋駅", destination="軽井沢駅", vias=["富山駅", "失敗経由"]),
            config_dir=tmp_path,
        )
    assert len(resp.routes) == 3
    assert len(resp.warnings) == 1
    assert "中央自動車道" in resp.summary_text

    # 1ルートのみの要約分岐
    with patch(
        "backend.scenario.route_compare.fetch_google_routes",
        return_value=[_sample_computed_route("中央道", 3600, 3600, is_default=True)],
    ):
        single = compare_routes(RouteCompareRequest(origin="A", destination="B"), config_dir=tmp_path)
    assert "比較候補" not in single.summary_text


def test_traffic_flow_scenarios(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """BBOX 渋滞取得（省略・キー未設定・外部エラー・正常）と CLI 地点渋滞取得を確認する。"""
    monkeypatch.delenv("HERE_API_KEY", raising=False)
    wide = get_traffic_flow_for_bbox("30.0,130.0,35.0,135.0", config_dir=tmp_path)
    assert wide.omitted_reason is not None

    no_key = get_traffic_flow_for_bbox("35.0,136.0,35.2,136.2", config_dir=tmp_path)
    assert no_key.omitted_reason is not None

    with pytest.raises(ConfigurationError):
        get_traffic_flow_for_place("名古屋駅", config_dir=tmp_path)

    (tmp_path / "here.api-key").write_text("dummy-here\n", encoding="utf-8")
    with patch("backend.scenario.traffic_flow.fetch_here_traffic_flow", side_effect=ExternalApiError("err", "E-3003")):
        failed = get_traffic_flow_for_bbox("35.0,136.0,35.2,136.2", config_dir=tmp_path)
    assert failed.omitted_reason is not None

    sample_flow = HereFlowResult(
        segments=[
            TrafficFlowSegmentResponse(
                level="jam", jam_factor=8.0, speed_kmh=10.0, free_flow_kmh=60.0, functional_class=1, points=[(35.1, 136.8), (35.2, 136.9)]
            )
        ],
        road_summaries=[FlowRoadSummary("東名高速", "jam", "渋滞", 1, 8.0, 10.0)],
    )
    with (
        patch("backend.scenario.traffic_flow.fetch_here_traffic_flow", return_value=sample_flow),
        patch("backend.scenario.traffic_flow.fetch_here_geocode", return_value=(35.17, 136.88)),
    ):
        ok_bbox = get_traffic_flow_for_bbox("35.0,136.0,35.2,136.2", config_dir=tmp_path)
        ok_place = get_traffic_flow_for_place("名古屋駅", config_dir=tmp_path)
    assert ok_bbox.total_count == 1
    assert ok_place.total_roads == 1


def test_api_endpoints_auth_and_static(
    sample_master: tuple[Path, MasterMetadata, HighwayGraph],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """全 API エンドポイント・認証・静的ファイル・エラーハンドラを確認する。"""
    _db, meta, graph = sample_master
    _prepare_dummy_keys(tmp_path, monkeypatch)

    app = create_default_app(
        bearer_token="secret-token",
        master_metadata=meta,
        highway_graph=graph,
        config_dir=tmp_path,
        frontend_dir=DEFAULT_FRONTEND_DIR,
    )
    client = TestClient(app)
    headers = {"Authorization": "Bearer secret-token"}

    # HTML と Cache-Control: no-store
    idx = client.get("/")
    assert idx.status_code == 200
    assert idx.headers.get("cache-control") == "no-store"
    assert "__API_TOKEN__" not in idx.text
    assert "__STATIC_VERSION__" not in idx.text

    # 静的ファイル許可・拒否
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/secret.txt").status_code == 400

    # 静的ファイル欠落分岐
    empty_fe = tmp_path / "empty_fe"
    empty_fe.mkdir()
    app_missing_static = create_default_app("t", meta, graph, config_dir=tmp_path, frontend_dir=empty_fe)
    assert TestClient(app_missing_static).get("/static/app.js").status_code == 400

    # ヘルスチェック
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["master"]["facility_count"] == meta.facility_count

    # 認証拒否
    assert client.get("/api/regulations").status_code == 401
    assert client.get("/api/regulations", headers={"Authorization": "Bearer wrong"}).status_code == 401

    # バリデーションエラー（E-1001）
    bad_req = client.post("/api/routes/compare", headers=headers, json={"origin": "", "destination": "B"})
    assert bad_req.status_code == 400
    assert bad_req.json()["error_code"] == "E-1001"

    # 正常ルート比較
    with patch(
        "backend.scenario.route_compare.fetch_google_routes",
        return_value=[_sample_computed_route("中央自動車道", 12000, 12000, is_default=True)],
    ):
        cmp_res = client.post("/api/routes/compare", headers=headers, json={"origin": "名古屋駅", "destination": "軽井沢駅"})
    assert cmp_res.status_code == 200
    assert cmp_res.json()["routes"][0]["is_primary"] is True

    # 正常渋滞
    with patch(
        "backend.scenario.traffic_flow.fetch_here_traffic_flow",
        return_value=HereFlowResult(segments=[], road_summaries=[]),
    ):
        assert client.get("/api/traffic/flow?bbox=35.0,136.0,35.2,136.2", headers=headers).status_code == 200

    # 正常規制（本線解決＋未解決ICログ＋エリア・路線・BBOXフィルタ）
    snap = IHighwaySnapshot(
        source="https://example.com/traffic.json",
        updated_at_jst="2026-12-21T12:00:00+09:00",
        events=[
            RawRegulationEvent("area04", "北陸", "上信越道", "上り", "上越高田IC→松井田妙義IC", "snowTires", "雪", None, "20分"),
            RawRegulationEvent("area03", "関東", "関越道", "上り", "未知IC付近", "accident", "事故", 2.0, None),
            RawRegulationEvent("area01", "北海道", "道央道", "上り", "札幌IC付近", "closed", "雪", None, None),
        ],
    )
    with patch("backend.scenario.regulations.fetch_ihighway_snapshot", return_value=snap):
        reg_res = client.get(
            "/api/regulations?road=上信越&area=北陸&kind=major&bbox=35.5,137.5,37.5,139.5",
            headers=headers,
        )
        reg_area_miss = client.get(
            "/api/regulations?area=東海&kind=jam&bbox=35.0,137.0,38.0,140.0",
            headers=headers,
        )
        reg_kind_miss = client.get(
            "/api/regulations?area=北陸&kind=jam&bbox=35.0,137.0,38.0,140.0",
            headers=headers,
        )
        reg_all = client.get("/api/regulations?bbox=35.0,137.0,38.0,140.0", headers=headers)
    assert reg_res.status_code == 200
    assert len(reg_res.json()["items"][0]["points"]) >= 2
    assert reg_area_miss.json()["total_count"] == 0
    assert reg_kind_miss.json()["total_count"] == 0
    assert reg_all.status_code == 200

    # 規制URL未設定時は空一覧を返すこと
    (tmp_path / "regulations.url").unlink()
    unconf = client.get("/api/regulations", headers=headers)
    assert unconf.status_code == 200
    assert unconf.json()["source"] == "unconfigured"


def test_cli_commands(
    sample_master: tuple[Path, MasterMetadata, HighwayGraph],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLI（compare / flow / regulations）の全分岐を確認する。"""
    db_path, _meta, _graph = sample_master
    _prepare_dummy_keys(tmp_path, monkeypatch)
    settings = AppSettings("127.0.0.1", 8785, tmp_path, db_path, "https://example.com/jp.pbf")

    with patch(
        "backend.scenario.route_compare.fetch_google_routes",
        return_value=[
            _sample_computed_route("中央道", 12600, 12000, True),
            _sample_computed_route("長野道", 12000, 12000, False),
        ],
    ):
        assert run_cli(["compare", "--origin", "名古屋駅", "--destination", "軽井沢駅"], settings) == 0
        assert "中央道" in capsys.readouterr().out
        assert run_cli(["compare", "--origin", "名古屋駅", "--destination", "軽井沢駅", "--json"], settings) == 0
        assert json.loads(capsys.readouterr().out)["routes"][0]["label"] == "メイン"

    def fake_via_fail(
        *,
        api_key: str,
        origin: str,
        destination: str,
        via: str | None = None,
        modifiers: object = None,
    ) -> list[ComputedRoute]:
        assert api_key and origin and destination and modifiers is not None
        if via:
            raise ExternalApiError("経由失敗", "E-3001")
        return [_sample_computed_route("中央道", 3600, 3600, True)]

    with patch("backend.scenario.route_compare.fetch_google_routes", side_effect=fake_via_fail):
        assert run_cli(["compare", "--origin", "A", "--destination", "B", "--via", "X"], settings) == 0
        assert "警告" in capsys.readouterr().out

    assert run_cli(["compare", "--origin", "  ", "--destination", "B"], settings) == 1
    assert capsys.readouterr().out
    assert run_cli(["compare", "--origin", "  ", "--destination", "B", "--json"], settings) == 1
    assert json.loads(capsys.readouterr().out)["error_code"] == "E-1001"

    with patch("backend.scenario.traffic_flow.fetch_here_traffic_flow", return_value=HereFlowResult([], [])):
        assert run_cli(["flow", "--place", "35.17,136.88"], settings) == 0
        assert "ありません" in capsys.readouterr().out

    many_roads = [FlowRoadSummary(f"道路{i}", "jam", "渋滞", 1, 8.0, 10.0) for i in range(4)]
    with patch("backend.scenario.traffic_flow.fetch_here_traffic_flow", return_value=HereFlowResult([], many_roads)):
        assert run_cli(["flow", "--place", "35.17,136.88"], settings) == 0
        assert "ほか1か所" in capsys.readouterr().out
        assert run_cli(["flow", "--place", "35.17,136.88", "--json"], settings) == 0
        assert json.loads(capsys.readouterr().out)["total_roads"] == 4

    with patch("backend.scenario.regulations.fetch_ihighway_snapshot", return_value=IHighwaySnapshot("s", "t", [])):
        assert run_cli(["regulations", "--road", "東名"], settings) == 0
        assert "見つかりませんでした" in capsys.readouterr().out

    many_regs = [
        RawRegulationEvent("area04", "北陸", "上信越道", "上り", f"上越高田IC→松井田妙義IC {i}", "snowTires", "雪", 3.0, None)
        for i in range(4)
    ]
    with patch("backend.scenario.regulations.fetch_ihighway_snapshot", return_value=IHighwaySnapshot("s", "t", many_regs)):
        assert run_cli(["regulations"], settings) == 0
        assert "ほか1件" in capsys.readouterr().out
        assert run_cli(["regulations", "--json"], settings) == 0
        assert json.loads(capsys.readouterr().out)["total_count"] == 4


def test_batch_and_server_entry(
    sample_master: tuple[Path, MasterMetadata, HighwayGraph],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """マスタ更新バッチとサーバー起動エントリの全分岐を確認する。"""
    db_path, _meta, _graph = sample_master
    _prepare_dummy_keys(tmp_path, monkeypatch)
    settings = AppSettings("127.0.0.1", 8785, tmp_path, db_path, "https://example.com/jp.pbf")

    with patch("backend.scenario.master_update.download_pbf_conditional", return_value=PbfDownloadResult(False, '"e"')):
        assert run_batch(["--output", str(db_path)], settings) == 0
        assert "スキップ" in capsys.readouterr().out

    extracted = ExtractedHighwayData(
        nodes=[HighwayNodeRecord(1, 35.0, 136.0), HighwayNodeRecord(2, 35.1, 136.1)],
        links=[HighwayLinkRecord(1, 2, "motorway", "E1", "東名", 1000.0)],
        facilities=[HighwayFacilityRecord("テストIC", "テストIC", "motorway_junction", "E1", 1, 35.0, 136.0)],
    )
    local_pbf = tmp_path / "dummy.pbf"
    local_pbf.write_bytes(b"pbf")
    with patch("backend.scenario.master_update.extract_highway_data_from_pbf", return_value=extracted):
        assert run_batch(["--local-pbf", str(local_pbf), "--output", str(db_path), "--min-facilities", "1", "--min-links", "1"], settings) == 0
        assert "更新しました" in capsys.readouterr().out

        with patch("backend.scenario.master_update.download_pbf_conditional", return_value=PbfDownloadResult(True, '"e3"')):
            res = update_highway_master(MasterUpdateRequest(db_path, "https://example.com/a.pbf", None, 1, 1))
            assert res.updated is True

        assert run_batch(["--local-pbf", str(local_pbf), "--output", str(db_path), "--min-facilities", "9999"], settings) == 1
        assert "失敗しました" in capsys.readouterr().out

    with (
        patch("backend.main.load_app_settings", return_value=settings),
        patch("backend.main.uvicorn.run") as mock_uvicorn,
    ):
        run_server()
    mock_uvicorn.assert_called_once()

    bad_settings = AppSettings("127.0.0.1", 8785, tmp_path, tmp_path / "none.sqlite3", "https://example.com/a.pbf")
    with (
        patch("backend.main.load_app_settings", return_value=bad_settings),
        pytest.raises(SystemExit) as exc_info,
    ):
        run_server()
    assert exc_info.value.code == 1
