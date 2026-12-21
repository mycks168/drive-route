---
id: 20261221-131209-no-osrm-fallback-for-route-compare
title: ルート比較でOSRMフォールバックを行わずGoogle Routes API障害時は明確なエラーを返す
status: accepted
date: 2026-12-21
phase: requirements
supersedes: []
superseded_by: []
related: [REQ-005]
---

## 背景

Google Routes API（Pro枠）のAPIキー未設定や通信障害時に、自前または公開のOSRMへフォールバックして「渋滞なしの目安時間」を返すべきか、明確なエラーとして扱うべきかを決める必要があった。

## 決定

ルート比較（FN-001）では OSRM へのフォールバックを行わず、Google Routes API が利用できない場合は原因を含む日本語エラーメッセージを返却する。

## 理由

リアルタイム渋滞を反映しないOSRMの目安時間は、本システムの主目的である「渋滞・規制を踏まえた迂回判断」に対して精度が不十分であり、渋滞なし時間が混在すると利用者の判断を誤らせるため。また、OSRMサーバーの運用・保守コストを不要にできるため。

## 却下した案

- OSRM へ自動フォールバックする案: リアルタイム渋滞が反映されず、迂回判断に使い物にならないうえ外部OSRMへの依存が増えるため却下。

## 影響

- `docs/requirements.md` の `6.2.1 FN-001`（`REQ-005`）およびビジネスルールに反映。
- `9. 外部インタフェース要件` から OSRM 連携を除外する。
