"""ポリライン展開および Douglas-Peucker 頂点簡略化の純粋関数。"""

from __future__ import annotations

import math

from backend.entity.models import LatLngPoint

POLYLINE_ASCII_OFFSET = 63
POLYLINE_CHUNK_MASK = 0x1F
POLYLINE_CONTINUE_BIT = 0x20
POLYLINE_SCALE = 1e5
DEFAULT_SIMPLIFY_EPSILON_DEG = 0.0005


def _decode_signed_delta(encoded: str, start_index: int) -> tuple[int, int]:
    """Encoded Polyline から1座標分の符号付き差分と次インデックスを返す。"""
    shift = 0
    result = 0
    index = start_index
    length = len(encoded)
    while index < length:
        byte_val = ord(encoded[index]) - POLYLINE_ASCII_OFFSET
        index += 1
        result |= (byte_val & POLYLINE_CHUNK_MASK) << shift
        shift += 5
        if byte_val < POLYLINE_CONTINUE_BIT:
            break
    delta = ~(result >> 1) if (result & 1) else (result >> 1)
    return delta, index


def decode_encoded_polyline(encoded: str) -> list[LatLngPoint]:
    """Google Encoded Polyline 文字列を (lat, lng) の座標列へ展開する。"""
    points: list[LatLngPoint] = []
    index = 0
    lat = 0
    lng = 0
    length = len(encoded)
    while index < length:
        dlat, index = _decode_signed_delta(encoded, index)
        lat += dlat
        dlng, index = _decode_signed_delta(encoded, index)
        lng += dlng
        points.append((round(lat / POLYLINE_SCALE, 5), round(lng / POLYLINE_SCALE, 5)))
    return points


def _perpendicular_distance(point: LatLngPoint, start: LatLngPoint, end: LatLngPoint) -> float:
    """点から線分 (start -> end) までの垂直距離を返す。"""
    dx = end[1] - start[1]
    dy = end[0] - start[0]
    if dx == 0.0 and dy == 0.0:
        return math.hypot(point[0] - start[0], point[1] - start[1])
    num = abs(dy * point[1] - dx * point[0] + end[1] * start[0] - end[0] * start[1])
    return num / math.hypot(dx, dy)


def simplify_polyline(
    points: list[LatLngPoint],
    epsilon_deg: float = DEFAULT_SIMPLIFY_EPSILON_DEG,
) -> list[LatLngPoint]:
    """Douglas-Peucker 法でポリライン頂点を簡略化する。"""
    if len(points) <= 2:
        return list(points)

    start = points[0]
    end = points[-1]
    max_dist = -1.0
    max_idx = 0
    for idx in range(1, len(points) - 1):
        dist = _perpendicular_distance(points[idx], start, end)
        if dist > max_dist:
            max_dist = dist
            max_idx = idx

    if max_dist > epsilon_deg:
        left = simplify_polyline(points[: max_idx + 1], epsilon_deg)
        right = simplify_polyline(points[max_idx:], epsilon_deg)
        return left[:-1] + right
    return [start, end]
