"""外部連携用 CLI（compare / flow / regulations）。"""

from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import sys

from pydantic import ValidationError

from backend.common.errors import DriveRouteError, InputValidationError
from backend.dto.request.models import RouteCompareRequest
from backend.dto.response.models import RegulationItemResponse, RegulationListResponse, RouteCompareResponse
from backend.repository.config import AppSettings, load_app_settings
from backend.repository.highway_master_repo import load_master_graph
from backend.scenario.regulations import RegulationQuery, get_regulations
from backend.scenario.route_compare import compare_routes
from backend.scenario.traffic_flow import PlaceFlowResult, get_traffic_flow_for_place
from backend.service.traffic_rules import format_duration_ja


def build_cli_parser() -> argparse.ArgumentParser:
    """CLI 引数パーサーを構築する。"""
    parser = argparse.ArgumentParser(description="drive-route 外部連携用 CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_cmp = sub.add_parser("compare", help="複数ルート・経由地を比較する")
    p_cmp.add_argument("--origin", required=True, help="出発地（地名・施設名・緯度,経度）")
    p_cmp.add_argument("--destination", required=True, help="目的地（地名・施設名・緯度,経度）")
    p_cmp.add_argument("--via", action="append", default=[], help="経由地（最大3回指定可）")
    p_cmp.add_argument("--avoid-highways", action="store_true", help="高速道路を回避する")
    p_cmp.add_argument("--avoid-tolls", action="store_true", help="有料道路を回避する")
    p_cmp.add_argument("--json", action="store_true", dest="as_json", help="JSON形式で出力")

    p_flow = sub.add_parser("flow", help="指定地点周辺のリアルタイム渋滞・混雑を調べる")
    p_flow.add_argument("--place", required=True, help="基準地点（地名・施設名・緯度,経度）")
    p_flow.add_argument("--radius-km", type=float, default=20.0, help="検索半径km（既定20・最大45）")
    p_flow.add_argument("--limit", type=int, default=8, help="最大表示件数")
    p_flow.add_argument("--json", action="store_true", dest="as_json", help="JSON形式で出力")

    p_reg = sub.add_parser("regulations", help="高速道路の規制・渋滞を調べる")
    p_reg.add_argument("--road", default=None, help="路線名の部分一致")
    p_reg.add_argument("--area", default=None, help="エリア名の部分一致")
    p_reg.add_argument("--kind", default=None, help="規制種別（major / closed / jam / snowTires 等）")
    p_reg.add_argument("--limit", type=int, default=8, help="最大表示件数")
    p_reg.add_argument("--json", action="store_true", dest="as_json", help="JSON形式で出力")
    return parser


def _format_compare_text(resp: RouteCompareResponse) -> str:
    """ルート比較結果を一覧＋最終行要約テキストへ整形する。"""
    lines: list[str] = []
    for route in resp.routes:
        dur = format_duration_ja(route.duration_seconds)
        delay = f" / 遅延+{round(route.delay_seconds / 60)}分" if route.delay_seconds >= 60 else ""
        diff_min = round(route.diff_from_primary_seconds / 60)
        diff = "最速基準" if route.is_primary else (f"メイン比+{diff_min}分" if diff_min >= 0 else f"メイン比{diff_min}分")
        lines.append(f"- [{route.label}] {route.description}: {route.distance_km}km / {dur}（{diff}{delay}）")
    for warn in resp.warnings:
        lines.append(f"! 警告: {warn}")
    lines.append(resp.summary_text)
    return "\n".join(lines)


def _format_flow_text(result: PlaceFlowResult) -> str:
    """周辺渋滞結果を一覧＋最終行要約テキストへ整形する。"""
    if not result.items:
        return f"{result.place_label}の周辺（半径{result.radius_km:g}km）では目立った渋滞や混雑はありません。"
    lines = [
        f"- [{item.level_label}] {item.road}（渋滞度 {item.jam_factor}/10, {item.speed_kmh:.0f}km/h）"
        for item in result.items
    ]
    top = "、".join(f"{item.road}が{item.level_label}" for item in result.items[:3])
    extra = f"ほか{result.total_roads - min(3, len(result.items))}か所あります。" if result.total_roads > 3 else ""
    lines.append(f"{result.place_label}周辺で混雑・渋滞しているのは{result.total_roads}か所です。{top}。{extra}")
    return "\n".join(lines)


def _format_regulation_brief(item: RegulationItemResponse) -> str:
    """規制1件を短い説明文へ整形する。"""
    parts = [item.road_name]
    if item.direction:
        parts.append(item.direction)
    if item.section:
        parts.append(item.section)
    status = item.kind_label
    if item.jam_distance_km is not None:
        status += f" {item.jam_distance_km:g}km"
    if item.reason and item.reason != item.kind_label:
        status += f"（{item.reason}）"
    parts.append(status)
    return " ".join(parts)


def _format_regulations_text(resp: RegulationListResponse, target_desc: str) -> str:
    """規制一覧を箇条書き＋最終行要約テキストへ整形する。"""
    if not resp.items:
        return f"{target_desc}で該当する規制や渋滞は見つかりませんでした。"
    lines = [f"- {_format_regulation_brief(item)}" for item in resp.items]
    top = "、".join(_format_regulation_brief(item) for item in resp.items[:3])
    extra = f"ほか{resp.total_count - min(3, len(resp.items))}件あります。" if resp.total_count > 3 else ""
    lines.append(f"{target_desc}の規制は{resp.total_count}件です。{top}。{extra}")
    return "\n".join(lines)


def _run_compare_cmd(args: argparse.Namespace, settings: AppSettings) -> str:
    """compare サブコマンドを実行して出力文字列を返す。"""
    try:
        req = RouteCompareRequest(
            origin=args.origin,
            destination=args.destination,
            vias=args.via,
            avoid_highways=args.avoid_highways,
            avoid_tolls=args.avoid_tolls,
        )
    except ValidationError as exc:
        detail = "; ".join(str(err.get("msg", "入力が不正です")) for err in exc.errors())
        raise InputValidationError(detail, "E-1001") from exc
    resp = compare_routes(req, config_dir=settings.config_dir)
    return resp.model_dump_json(indent=2) if args.as_json else _format_compare_text(resp)


def _run_flow_cmd(args: argparse.Namespace, settings: AppSettings) -> str:
    """flow サブコマンドを実行して出力文字列を返す。"""
    flow_res = get_traffic_flow_for_place(
        place_text=args.place,
        radius_km=args.radius_km,
        limit=args.limit,
        config_dir=settings.config_dir,
    )
    if args.as_json:
        payload = {
            "place_label": flow_res.place_label,
            "center": {"latitude": flow_res.center[0], "longitude": flow_res.center[1]},
            "radius_km": flow_res.radius_km,
            "total_roads": flow_res.total_roads,
            "items": [asdict(item) for item in flow_res.items],
        }
        return json.dumps(payload, ensure_ascii=False, indent=2)
    return _format_flow_text(flow_res)


def _run_regulations_cmd(args: argparse.Namespace, settings: AppSettings) -> str:
    """regulations サブコマンドを実行して出力文字列を返す。"""
    _meta, graph = load_master_graph(settings.master_db_path)
    reg_resp = get_regulations(
        RegulationQuery(road=args.road, area=args.area, kind=args.kind, limit=args.limit),
        graph=graph,
        config_dir=settings.config_dir,
    )
    if args.as_json:
        return reg_resp.model_dump_json(indent=2)
    target = args.road or args.area or "全国のNEXCO高速道路"
    return _format_regulations_text(reg_resp, target)


def _execute_command(args: argparse.Namespace, settings: AppSettings) -> str:
    """解析済み引数に応じて対象サブコマンドを実行する。"""
    if args.command == "compare":
        return _run_compare_cmd(args, settings)
    if args.command == "flow":
        return _run_flow_cmd(args, settings)
    return _run_regulations_cmd(args, settings)


def run_cli(argv: list[str] | None = None, settings: AppSettings | None = None) -> int:
    """CLI を実行し終了コード（0=正常 / 1=エラー）を返す。"""
    parser = build_cli_parser()
    args = parser.parse_args(argv)
    active_settings = settings or load_app_settings()
    try:
        output = _execute_command(args, active_settings)
    except DriveRouteError as exc:
        if args.as_json:
            print(json.dumps({"error_code": exc.error_code, "detail": exc.detail}, ensure_ascii=False))
        else:
            print(exc.detail)
        return 1
    print(output)
    return 0


def cli_entry() -> None:  # pragma: no cover
    """console_scripts 用エントリーポイント。"""
    sys.exit(run_cli())
