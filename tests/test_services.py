"""サービス層・共通ユーティリティの単体テスト。"""

from __future__ import annotations

import json

import pytest

from backend.common.errors import (
    AuthenticationError,
    ConfigurationError,
    DriveRouteError,
    ExternalApiError,
    InputValidationError,
    MasterNotReadyError,
)
from backend.common.logging import log_event, mask_secrets
from backend.dto.request.models import RouteCompareRequest
from backend.dto.response.models import TrafficFlowSegmentResponse
from backend.entity.models import (
    FlowRoadSummary,
    HighwayFacilityRecord,
    HighwayLinkRecord,
    HighwayNodeRecord,
    RawRegulationEvent,
)
from backend.service.highway_graph import (
    HighwayGraph,
    build_facility_lookup_keys,
    extract_facility_names,
    haversine_distance_m,
    is_point_within_bounds,
    normalize_facility_name,
)
from backend.service.polyline import decode_encoded_polyline, simplify_polyline
from backend.service.traffic_rules import (
    bboxes_overlap,
    build_bbox_from_radius,
    clamp_bbox_for_here,
    classify_flow_level,
    deduplicate_and_sort_regulations,
    format_duration_ja,
    matches_regulation_kind,
    parse_bbox,
    parse_lat_lng_text,
    points_in_bbox,
    select_functional_classes,
    sort_and_limit_flow_segments,
    summarize_flow_by_road,
)


def test_errors_and_logging(capsys: pytest.CaptureFixture[str]) -> None:
    """例外クラスと機密値マスク付き構造化ログを確認する。"""
    assert DriveRouteError("E-9999", "err").status_code == 500
    assert InputValidationError("bad").status_code == 400
    assert ConfigurationError("cfg").status_code == 503
    assert MasterNotReadyError("master").error_code == "E-2002"
    assert ExternalApiError("ext").status_code == 502
    assert AuthenticationError().status_code == 401

    masked = mask_secrets("https://example.com?apiKey=secret123&token=abc")
    assert "secret123" not in masked
    assert "[REDACTED]" in masked

    log_event("INFO", "test_event", url="https://example.com?key=xyz", count=1)
    captured = json.loads(capsys.readouterr().err.strip())
    assert captured["event"] == "test_event"
    assert "xyz" not in str(captured["url"])


def test_request_dto_validation() -> None:
    """RouteCompareRequest のバリデーション境界を確認する。"""
    req = RouteCompareRequest(origin=" 名古屋駅 ", destination=" 軽井沢駅 ", vias=[" 富山駅 ", "  "])
    assert req.origin == "名古屋駅"
    assert req.vias == ["富山駅"]

    with pytest.raises(ValueError):
        RouteCompareRequest(origin="   ", destination="軽井沢駅")
    with pytest.raises(ValueError):
        RouteCompareRequest(origin="名古屋駅", destination="軽井沢駅", vias=["a", "b", "c", "d"])
    with pytest.raises(ValueError):
        RouteCompareRequest(origin="名古屋駅", destination="軽井沢駅", vias=["あ" * 101])


def test_polyline_decode_and_simplify() -> None:
    """Google Encoded Polyline 展開と Douglas-Peucker 簡略化を確認する。"""
    pts = decode_encoded_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@")
    assert len(pts) == 3
    assert pts[0] == (38.5, -120.2)

    assert simplify_polyline([(35.0, 136.0)]) == [(35.0, 136.0)]
    straight = [(35.0, 136.0), (35.05, 136.05), (35.1, 136.1)]
    assert simplify_polyline(straight, epsilon_deg=0.01) == [(35.0, 136.0), (35.1, 136.1)]
    bent = [(35.0, 136.0), (35.2, 136.0), (35.0, 136.2)]
    assert len(simplify_polyline(bent, epsilon_deg=0.01)) == 3
    same_ends = [(35.0, 136.0), (35.1, 136.1), (35.0, 136.0)]
    assert len(simplify_polyline(same_ends, epsilon_deg=0.01)) == 3


def test_highway_graph_and_facility_extraction() -> None:
    """IC名抽出・表記揺れ候補・本線探索・未解決・非連結フォールバックを確認する。"""
    assert haversine_distance_m((35.0, 136.0), (35.0, 136.0)) == 0.0
    assert normalize_facility_name(" 八王子 ＪＣＴ ") == "八王子JCT"
    assert extract_facility_names("佐久IC→碓氷軽井沢IC") == ["佐久IC", "碓氷軽井沢IC"]
    assert extract_facility_names("富士川SA・スマートIC付近") == ["富士川SA・スマートIC"]
    assert extract_facility_names("真里谷第四ﾄﾝﾈﾙ(木更津東IC→高滝湖PA間)") == ["木更津東IC", "高滝湖PA"]
    assert "富士川SA" in build_facility_lookup_keys("富士川SA・スマートIC")
    assert "八王子IC" in build_facility_lookup_keys("八王子本線料金所")
    assert "梓川SA" in build_facility_lookup_keys("梓川スマートIC")
    assert is_point_within_bounds((35.5, 138.0), None) is True
    assert is_point_within_bounds((35.5, 138.0), (35.0, 137.0, 36.0, 139.0)) is True

    nodes = [
        HighwayNodeRecord(1, 37.0, 138.0),
        HighwayNodeRecord(2, 36.5, 138.5),
        HighwayNodeRecord(3, 36.0, 138.8),
        HighwayNodeRecord(4, 35.0, 137.0),
        HighwayNodeRecord(5, 35.5, 137.5),
    ]
    links = [
        HighwayLinkRecord(1, 2, "motorway", "E18", "上信越自動車道", 100.0),
        HighwayLinkRecord(2, 3, "motorway", "E18", "上信越自動車道", 100.0),
        HighwayLinkRecord(1, 3, "motorway_link", "E18", "上信越自動車道", 500.0),
    ]
    facs = [
        HighwayFacilityRecord("上越高田IC", "上越高田IC", "motorway_junction", "E18", 1, 37.0, 138.0),
        HighwayFacilityRecord("松井田妙義IC", "松井田妙義IC", "motorway_junction", "E18", 3, 36.0, 138.8),
        HighwayFacilityRecord("孤立IC", "孤立IC", "motorway_junction", "", 4, 35.0, 137.0),
        HighwayFacilityRecord("富士川SA(下り)", "富士川SA(下り)", "services", "", 5, 35.5, 137.5),
    ]
    graph = HighwayGraph(nodes, links, facs)

    res_line = graph.resolve_section("上越高田IC→松井田妙義IC", road_name="上信越道")
    assert len(res_line.points) >= 2
    assert res_line.unresolved_names == []

    # 非連結2地点は直線フォールバック
    res_unlinked = graph.resolve_section("上越高田IC→孤立IC", road_name="不明道")
    assert len(res_unlinked.points) == 2

    # 部分一致＋単一地点
    res_single = graph.resolve_section("富士川SA付近")
    assert len(res_single.points) == 1

    # 未解決のみ
    res_missing = graph.resolve_section("存在しないIC付近")
    assert res_missing.points == []
    assert res_missing.unresolved_names == ["存在しないIC"]


def test_traffic_rules_functions() -> None:
    """BBOX解析・クランプ・渋滞分類・規制重複排除・時間整形を確認する。"""
    assert parse_bbox("35.0,136.0,36.0,137.0") == (35.0, 136.0, 36.0, 137.0)
    with pytest.raises(InputValidationError):
        parse_bbox("invalid")
    with pytest.raises(InputValidationError):
        parse_bbox("a,b,c,d")
    with pytest.raises(InputValidationError):
        parse_bbox("36.0,136.0,35.0,137.0")

    assert parse_lat_lng_text("35.17,136.88") == (35.17, 136.88)
    assert parse_lat_lng_text("名古屋駅") is None
    assert parse_lat_lng_text("1,2,3") is None
    assert parse_lat_lng_text("a,b") is None
    assert parse_lat_lng_text("99.0,136.0") is None

    bbox, km = build_bbox_from_radius((35.17, 136.88), 100.0)
    assert km == 45.0
    assert bbox[2] > bbox[0]

    clamped = clamp_bbox_for_here((34.0, 136.0, 36.0, 138.0))
    assert round(clamped[2] - clamped[0], 2) == 0.96
    assert round(clamped[3] - clamped[1], 2) == 0.96

    assert select_functional_classes((30.0, 130.0, 35.0, 135.0)) is None
    assert select_functional_classes((35.0, 136.0, 36.0, 137.0)) == "1"
    assert select_functional_classes((35.0, 136.0, 35.4, 136.4)) == "1,2"
    assert select_functional_classes((35.0, 136.0, 35.2, 136.2)) == "1,2,3"

    assert classify_flow_level(1.0, "open") is None
    assert classify_flow_level(5.0, "open") == "crowded"
    assert classify_flow_level(7.5, "open") == "jam"
    assert classify_flow_level(0.0, "closed") == "closed"

    segs = [
        TrafficFlowSegmentResponse(
            level="jam", jam_factor=8.0, speed_kmh=10.0, free_flow_kmh=50.0, functional_class=2, points=[(35.0, 136.0), (35.1, 136.1)]
        ),
        TrafficFlowSegmentResponse(
            level="crowded", jam_factor=5.0, speed_kmh=30.0, free_flow_kmh=80.0, functional_class=1, points=[(35.0, 136.0), (35.1, 136.1)]
        ),
    ]
    ordered = sort_and_limit_flow_segments(segs)
    assert ordered[0].functional_class == 1

    roads = summarize_flow_by_road(
        [
            FlowRoadSummary("国道19号", "jam", "渋滞", 2, 7.2, 12.0),
            FlowRoadSummary("国道19号", "jam", "渋滞", 2, 8.8, 8.0),
            FlowRoadSummary("東名", "crowded", "混雑", 1, 5.0, 45.0),
        ],
        limit=5,
    )
    assert roads[0].road == "東名"
    assert roads[1].jam_factor == 8.8

    assert bboxes_overlap((35.0, 136.0, 36.0, 137.0), (35.5, 136.5, 36.5, 137.5)) is True
    assert points_in_bbox([(35.5, 136.5)], (35.0, 136.0, 36.0, 137.0)) is True
    assert matches_regulation_kind("closed", None) is True
    assert matches_regulation_kind("snowTires", "major") is True
    assert matches_regulation_kind("ramp", "closed") is True
    assert matches_regulation_kind("jam", "jam") is True

    ev1 = RawRegulationEvent("area03", "関東", "中央道", "上り", "A→B", "jam", "渋滞", 5.0, None)
    ev2 = RawRegulationEvent("area04", "北陸", "中央道", "上り", "A→B", "jam", "渋滞", 5.0, None)
    ev3 = RawRegulationEvent("area03", "関東", "中央道", "上り", "C→D", "closed", "雪", None, None)
    deduped = deduplicate_and_sort_regulations([ev1, ev2, ev3])
    assert len(deduped) == 2
    assert deduped[0].kind == "closed"

    assert format_duration_ja(900) == "15分"
    assert format_duration_ja(5400) == "1時間30分"
