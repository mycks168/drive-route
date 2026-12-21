---
id: 20261221-133211-here-geocoding-for-cli-flow
title: CLIの周辺渋滞検索における地名座標解決にHERE Geocoding APIを採用する
status: accepted
date: 2026-12-21
phase: requirements
supersedes: []
superseded_by: []
related: [REQ-018, REQ-019]
---

## 背景

要件定義レビュー（不備-08）により、CLI `flow` で地名文字列（「名古屋駅」等）から周辺渋滞を検索するための座標解決手段が外部IF一覧に未定義であった。あわせて API と CLI の規制エリア指定を統一する必要があった。

## 決定

既存の HERE API キーを共用する HERE Geocoding API を `IF-005` として追加し、CLI `flow` で地名と緯度経度の両方を受け付ける。また、API `GET /api/regulations` の入力に `area` フィルタを追加し CLI と仕様を統一する。

## 理由

新たな認証キーを増やさずに日本の地名・駅名を高精度に解決でき、音声アシスタントから地名ベースで周辺渋滞を問い合わせる要件を満たせるため。

## 却下した案

- CLI `flow` を緯度経度指定のみに限定する案: 外部音声アシスタント側で毎回別ジオコーダを呼ぶ必要が生じ使い勝手が低下するため却下。

## 影響

- `docs/requirements.md` の `5.1`、`5.3`、`6.2.3`、`6.2.5`、`9.1`、`9.2.5` に反映した。
