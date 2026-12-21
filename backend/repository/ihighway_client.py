"""NEXCO iHighway 公開JSONクライアントおよびパーサ。"""

from __future__ import annotations

from dataclasses import dataclass
import re

import httpx

from backend.common.errors import ExternalApiError
from backend.entity.models import RawRegulationEvent
from backend.service.traffic_rules import AREA_NAMES, KIND_LABELS

IHIGHWAY_TRAFFIC_URL = "https://ihighway.jp/datas/json/traffic.json"
IHIGHWAY_TIMEOUT_SECONDS = 12.0
IHIGHWAY_USER_AGENT = "drive-route/1.0"
_UPDATED_RE = re.compile(r"(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})")
_KM_RE = re.compile(r"([0-9]+(?:\.[0-9]+)?)")


@dataclass(frozen=True)
class IHighwaySnapshot:
    """iHighway 公開JSONから抽出した生イベント一覧と更新日時。"""

    source: str
    updated_at_jst: str
    events: list[RawRegulationEvent]


def _parse_updated(raw_text: str) -> str:
    """'YYYYMMDDHHMM' 形式を ISO 8601 (JST) へ整形する。"""
    match = _UPDATED_RE.search(raw_text)
    if not match:
        return raw_text
    year, month, day, hour, minute = match.groups()
    return f"{year}-{month}-{day}T{hour}:{minute}:00+09:00"


def _parse_jam_km(raw_value: object) -> float | None:
    """渋滞距離文字列から km 数値を抽出する。"""
    if raw_value is None:
        return None
    match = _KM_RE.search(str(raw_value))
    return float(match.group(1)) if match else None


def _extract_group_items(kind: str, road_group: dict[str, object]) -> list[dict[str, object]]:
    """1路線グループから事象辞書リストを取り出す（ramp の入れ子構造も吸収）。"""
    if kind == "ramp":
        collected: list[dict[str, object]] = []
        ic_entries = road_group.get("ic")
        if not isinstance(ic_entries, list):
            return collected
        for ic_entry in ic_entries:
            if not isinstance(ic_entry, dict):
                continue
            infos = ic_entry.get("info")
            if isinstance(infos, list):
                collected.extend(item for item in infos if isinstance(item, dict))
        return collected
    infos = road_group.get("info")
    if not isinstance(infos, list):
        return []
    return [item for item in infos if isinstance(item, dict)]


def _parse_road_group_events(
    area_id: str,
    area_name: str,
    kind: str,
    road_group: dict[str, object],
) -> list[RawRegulationEvent]:
    """1路線グループ辞書から RawRegulationEvent 一覧を組み立てる。"""
    road_name = str(road_group.get("roadName") or "").strip()
    if not road_name:
        return []
    result: list[RawRegulationEvent] = []
    for entry in _extract_group_items(kind, road_group):
        section = str(entry.get("title") or entry.get("section") or entry.get("place") or "").strip()
        passing = entry.get("passing")
        passing_time = (
            str(passing.get("time") or "").strip() or None if isinstance(passing, dict) else None
        )
        result.append(
            RawRegulationEvent(
                area_id=area_id,
                area_name=area_name,
                road_name=road_name,
                direction=str(entry.get("direction") or "").strip(),
                section=section,
                kind=kind,
                reason=str(entry.get("reason") or "").strip(),
                jam_distance_km=_parse_jam_km(entry.get("distance")),
                passing_time=passing_time,
            )
        )
    return result


def _parse_section_map(
    area_id: str,
    area_name: str,
    group_map: dict[str, object],
) -> list[RawRegulationEvent]:
    """trafficInfo / otherTrafficInfo の1マップ分から事象を抽出する。"""
    events: list[RawRegulationEvent] = []
    for kind, road_groups in group_map.items():
        if kind not in KIND_LABELS or not isinstance(road_groups, list):
            continue
        for road_group in road_groups:
            if isinstance(road_group, dict):
                events.extend(_parse_road_group_events(area_id, area_name, kind, road_group))
    return events


def _parse_area_events(area_id: str, area_name: str, area_block: dict[str, object]) -> list[RawRegulationEvent]:
    """1エリア分の iHighway ブロックから RawRegulationEvent 一覧を抽出する。"""
    events: list[RawRegulationEvent] = []
    for section_key in ("trafficInfo", "otherTrafficInfo"):
        group_map = area_block.get(section_key)
        if isinstance(group_map, dict):
            events.extend(_parse_section_map(area_id, area_name, group_map))
    return events


def parse_ihighway_json(payload: dict[str, object]) -> IHighwaySnapshot:
    """iHighway 公開 JSON 辞書を IHighwaySnapshot へ変換する。"""
    updated = _parse_updated(str(payload.get("updated") or ""))
    events: list[RawRegulationEvent] = []
    for area_id, area_name in AREA_NAMES.items():
        area_block = payload.get(area_id)
        if isinstance(area_block, dict):
            events.extend(_parse_area_events(area_id, area_name, area_block))
    return IHighwaySnapshot(source=IHIGHWAY_TRAFFIC_URL, updated_at_jst=updated, events=events)


def fetch_ihighway_snapshot() -> IHighwaySnapshot:
    """NEXCO iHighway 公開 JSON を取得してパース結果を返す。"""
    try:
        response = httpx.get(
            IHIGHWAY_TRAFFIC_URL,
            headers={"User-Agent": IHIGHWAY_USER_AGENT, "Accept": "application/json"},
            timeout=IHIGHWAY_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise ExternalApiError(
            f"NEXCO iHighway データの取得に失敗しました ({IHIGHWAY_TRAFFIC_URL}): {exc}",
            error_code="E-3002",
        ) from exc

    if not isinstance(payload, dict):
        raise ExternalApiError("NEXCO iHighway の応答形式が不正です。", error_code="E-3002")
    return parse_ihighway_json(payload)
