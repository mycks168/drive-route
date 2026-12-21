---
id: 20261221-131210-geofabrik-pbf-for-highway-master
title: 高速道路マスタ定期更新にGeofabrik日本PBFからのオフライン抽出を採用する
status: accepted
date: 2026-12-21
phase: requirements
supersedes: []
superseded_by: []
related: [REQ-020, REQ-021]
---

## 背景

ローカル高速道路マスタを月1回の定期更新および手動更新で最新化するにあたり、Overpass API へ都度クエリを投げる方式では日本全国一括で HTTP 502 が発生し、分割クエリでもレート制限（HTTP 429/629）に抵触するリスクがあった。

## 決定

高速道路マスタ更新コマンド（FN-006）は、Geofabrik 公開の OpenStreetMap 日本 PBF ファイルを単発ダウンロード（ETag / Last-Modified による条件付き取得）し、ローカルで `highway=motorway` / `motorway_link` / `motorway_junction` / `services` / `rest_area` をオフライン抽出する方式を採用する。

## 理由

Overpass API のクエリ回数制限やレートチェックを根本的に回避でき、定期バッチでの安定稼働が確保できるため。

## 却下した案

- Overpass API へ地方BBOX分割で毎回クエリする案: 公開APIの混雑やレート制限による失敗リスクが高く、定期バッチの信頼性が低いため却下。

## 影響

- `docs/requirements.md` の `5.3 技術スタック・採用技術`（マスタ構築ソース）を更新した。
- `docs/requirements.md` の `6.2.6 FN-006`（`REQ-020`〜`REQ-022`）に反映した。
