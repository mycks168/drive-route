"""複数ルート・経由地並列比較シナリオ（FN-001）。"""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

from backend.common.errors import ConfigurationError, DriveRouteError
from backend.dto.request.models import RouteCompareRequest
from backend.dto.response.models import GeoPointResponse, RouteCompareResponse, RouteOptionResponse
from backend.repository.config import DEFAULT_CONFIG_DIR, resolve_google_routes_key
from backend.repository.google_routes_client import ComputedRoute, RouteModifiers, fetch_google_routes
from backend.service.traffic_rules import format_duration_ja


def _to_route_option(
    route: ComputedRoute,
    label: str,
    primary_duration: int,
    is_primary: bool,
) -> RouteOptionResponse:
    """ComputedRoute を応答 DTO へ変換する。"""
    delay_sec = max(0, route.duration_seconds - route.static_duration_seconds)
    diff_sec = 0 if is_primary else (route.duration_seconds - primary_duration)
    return RouteOptionResponse(
        label=label,
        description=route.description,
        distance_km=route.distance_km,
        duration_seconds=route.duration_seconds,
        static_duration_seconds=route.static_duration_seconds,
        delay_seconds=delay_sec,
        diff_from_primary_seconds=diff_sec,
        is_primary=is_primary,
        points=route.points,
    )


def _build_summary_text(origin: str, destination: str, routes: list[RouteOptionResponse]) -> str:
    """音声・画面向けの日本語比較要約文を組み立てる。"""
    primary = routes[0]
    base_text = (
        f"{origin}から{destination}までは、メインの{primary.description}が"
        f"約{primary.distance_km:.0f}km・{format_duration_ja(primary.duration_seconds)}"
    )
    if primary.delay_seconds >= 60:
        base_text += f"（遅延+{round(primary.delay_seconds / 60)}分）"
    if len(routes) == 1:
        return base_text + "です。"
    alt = routes[1]
    diff_min = round(alt.diff_from_primary_seconds / 60)
    sign = f"+{diff_min}" if diff_min >= 0 else str(diff_min)
    return (
        f"{base_text}です。比較候補の{alt.label}（{alt.description}）は"
        f"{format_duration_ja(alt.duration_seconds)}（メイン比{sign}分）です。"
    )


def compare_routes(
    request: RouteCompareRequest,
    config_dir: Path = DEFAULT_CONFIG_DIR,
) -> RouteCompareResponse:
    """標準ルートと各経由地ルートを並列照会して比較結果を返す。"""
    api_key = resolve_google_routes_key(config_dir)
    if not api_key:
        raise ConfigurationError(
            "Google Routes API キーが未設定です。$HOME/.config/drive-route/google-routes.api-key を設定してください。",
            error_code="E-2001",
        )

    modifiers = RouteModifiers(
        avoid_highways=request.avoid_highways,
        avoid_tolls=request.avoid_tolls,
    )
    warnings: list[str] = []
    with ThreadPoolExecutor(max_workers=1 + len(request.vias)) as executor:
        base_future = executor.submit(
            fetch_google_routes,
            api_key=api_key,
            origin=request.origin,
            destination=request.destination,
            via=None,
            modifiers=modifiers,
        )
        via_futures: list[tuple[str, Future[list[ComputedRoute]]]] = [
            (
                via_text,
                executor.submit(
                    fetch_google_routes,
                    api_key=api_key,
                    origin=request.origin,
                    destination=request.destination,
                    via=via_text,
                    modifiers=modifiers,
                ),
            )
            for via_text in request.vias
        ]
        standard_routes = base_future.result()
        via_results: list[tuple[str, ComputedRoute]] = []
        for via_text, future in via_futures:
            try:
                fetched = future.result()
                via_results.append((via_text, fetched[0]))
            except DriveRouteError as exc:
                warnings.append(f"経由地「{via_text}」のルート取得に失敗しました: {exc.detail}")

    primary_raw = standard_routes[0]
    primary_duration = primary_raw.duration_seconds
    options: list[RouteOptionResponse] = []
    for idx, route in enumerate(standard_routes):
        label = "メイン" if idx == 0 else f"迂回{idx}"
        options.append(_to_route_option(route, label, primary_duration, is_primary=(idx == 0)))
    for via_text, via_route in via_results:
        options.append(_to_route_option(via_route, f"{via_text}経由", primary_duration, is_primary=False))

    return RouteCompareResponse(
        origin=GeoPointResponse(
            label=request.origin,
            latitude=primary_raw.start_point[0],
            longitude=primary_raw.start_point[1],
        ),
        destination=GeoPointResponse(
            label=request.destination,
            latitude=primary_raw.end_point[0],
            longitude=primary_raw.end_point[1],
        ),
        routes=options,
        warnings=warnings,
        summary_text=_build_summary_text(request.origin, request.destination, options),
    )
