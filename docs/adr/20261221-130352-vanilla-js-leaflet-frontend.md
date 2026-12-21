---
id: 20261221-130352-vanilla-js-leaflet-frontend
title: フロントエンドにビルド不要なVanilla JavaScriptとLeafletを採用する
status: accepted
date: 2026-12-21
phase: requirements
supersedes: []
superseded_by: []
related: []
---

## 背景

本システムのWeb画面は地図・ルート比較・渋滞線・高速道路規制を表示する単一ページ画面であり、フロントエンドの技術構成（ビルドありのフレームワーク導入 vs ビルド不要な軽量構成）を決める必要があった。

## 決定

フロントエンドはビルド工程を伴わない Vanilla JavaScript / HTML / CSS と Leaflet（OpenStreetMapタイル）で構成し、FastAPIから直接配信する。

## 理由

単一ページの地図表示が中心であり、Node.jsのビルドパイプラインやSPAフレームワークを導入せずに保守・デプロイを単純化できるため。

## 却下した案

- React / Next.js 等のフロントエンドフレームワークを導入する案: 単一画面に対してビルド・依存管理の保守コストが過大になるため却下。

## 影響

- `docs/requirements.md` の `5.3 技術スタック・採用技術` に反映。
- 以後の `7. 画面要件`・`11. テスト方針` は静的配信フロントエンドを前提に設計する。
