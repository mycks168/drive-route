---
id: 20261221-133208-sqlite-for-highway-master
title: ローカル高速道路マスタの物理格納形式にSQLiteを採用する
status: superseded
date: 2026-12-21
phase: requirements
supersedes: []
superseded_by: [20261221-141714-sqlite-with-startup-inmemory-graph]
related: [REQ-011, REQ-020, REQ-021]
---

## 背景

要件定義レビュー（不備-03）により、ローカル高速道路マスタ（全国約30万〜60万ノード・約30万〜70万リンク・約3,000〜6,000施設）の物理形式を未確定のまま残さず決定する必要があった。

## 決定

ローカル高速道路マスタの物理格納形式に SQLite（Python 標準ライブラリ `sqlite3`）を採用する。

## 理由

外部DBサーバー不要かつ追加依存なしで、IC名やエリア境界によるインデックス検索が可能であり、全国データを起動時に全量JSON展開する方式よりメモリ消費を抑えられるため。

## 却下した案

- 圧縮JSONを採用する案: 起動時に全国全ノード・リンクをメモリ上へ一括展開する必要があり、メモリ消費と起動時間が増えるため却下。

## 影響

- `docs/requirements.md` の `5.3 技術スタック・採用技術` を SQLite 採用に確定した。
