"""PBF ダウンロードおよび pyosmium 2パス抽出リポジトリの単体テスト。"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx
import pytest

from backend.common.errors import ExternalApiError
from backend.repository import pbf_extractor


class _FakeStreamCtx:
    """httpx.stream 用のモックコンテキストマネージャ。"""

    def __init__(self, status: int, chunks: list[bytes], etag: str | None = None) -> None:
        """応答ステータス・チャンク列・ETag を保持する。"""
        self.status_code = status
        self._chunks = chunks
        self.headers = {"ETag": etag} if etag else {}

    def __enter__(self) -> _FakeStreamCtx:
        """コンテキスト開始時に自身を返す。"""
        return self

    def __exit__(self, *args: object) -> None:
        """コンテキスト終了時に何もしない。"""
        assert args is not None

    def raise_for_status(self) -> None:
        """4xx/5xx 時に HTTPStatusError を送出する。"""
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("err", request=MagicMock(), response=MagicMock())

    def iter_bytes(self, chunk_size: int = 1024) -> list[bytes]:
        """チャンク列を返す。"""
        assert chunk_size > 0
        return self._chunks


def test_pbf_download_and_extract(tmp_path: Path) -> None:
    """PBF 条件付きダウンロード（304/200/リトライ失敗）と2パス抽出を確認する。"""
    dest = tmp_path / "dl.pbf"

    with patch("backend.repository.pbf_extractor.httpx.stream", return_value=_FakeStreamCtx(304, [])):
        res_304 = pbf_extractor.download_pbf_conditional(
            "https://example.com/a.pbf", dest, etag='"e1"', last_modified="lm"
        )
    assert res_304.modified is False

    with patch("backend.repository.pbf_extractor.httpx.stream", return_value=_FakeStreamCtx(200, [b"abc"], '"e2"')):
        res_200 = pbf_extractor.download_pbf_conditional("https://example.com/a.pbf", dest)
    assert res_200.modified is True
    assert dest.read_bytes() == b"abc"

    with (
        patch("backend.repository.pbf_extractor.httpx.stream", side_effect=httpx.ConnectError("down")),
        patch("backend.repository.pbf_extractor.time.sleep"),
        pytest.raises(ExternalApiError),
    ):
        pbf_extractor.download_pbf_conditional("https://example.com/a.pbf", dest)

    fake_way_motorway = type(
        "W",
        (),
        {
            "tags": {"highway": "motorway", "ref": "E18", "name": "上信越自動車道"},
            "nodes": [
                type("N", (), {"ref": 1})(),
                type("N", (), {"ref": 2})(),
                type("N", (), {"ref": 2})(),
                type("N", (), {"ref": 99})(),
            ],
        },
    )()
    fake_way_short = type("W", (), {"tags": {"highway": "motorway"}, "nodes": [type("N", (), {"ref": 1})()]})()
    fake_way_other = type("W", (), {"tags": {"highway": "residential"}, "nodes": []})()

    fake_node_1 = type(
        "Nd",
        (),
        {
            "id": 1,
            "tags": {"highway": "motorway_junction", "name": "上越高田IC", "ref": "E18"},
            "location": type("Loc", (), {"lat": 37.09, "lon": 138.22})(),
        },
    )()
    fake_node_2 = type(
        "Nd",
        (),
        {
            "id": 2,
            "tags": {},
            "location": type("Loc", (), {"lat": 36.31, "lon": 138.77})(),
        },
    )()
    fake_node_unused = type(
        "Nd",
        (),
        {
            "id": 500,
            "tags": {},
            "location": type("Loc", (), {"lat": 35.0, "lon": 136.0})(),
        },
    )()

    def fake_apply_way(self: pbf_extractor._WayCollector, _path: str) -> None:
        self.way(fake_way_other)
        self.way(fake_way_short)
        self.way(fake_way_motorway)

    def fake_apply_node(self: pbf_extractor._NodeCollector, _path: str) -> None:
        self.node(fake_node_unused)
        self.node(fake_node_1)
        self.node(fake_node_2)

    with (
        patch.object(pbf_extractor._WayCollector, "apply_file", fake_apply_way),
        patch.object(pbf_extractor._NodeCollector, "apply_file", fake_apply_node),
    ):
        extracted = pbf_extractor.extract_highway_data_from_pbf(dest)
    assert len(extracted.nodes) == 2
    assert len(extracted.links) == 1
    assert len(extracted.facilities) == 1
