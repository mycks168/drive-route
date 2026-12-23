# 基本設計書

- プロジェクト名: drive-route
- 作成日: 2026-12-21
- 版数: 1.0

---

## 1. システム概要

### 1.1 目的・背景（要件定義からの引用・確認）
本システムは、自動車での移動前および移動中に、高速道路の通行止め・事故・渋滞・冬用タイヤ規制の状況と、複数ルート（メインルート・自動迂回ルート・経由地指定ルート）の渋滞込み所要時間差を1画面またはCLI経由で即座に把握し、迂回判断を支援することを目的とする。

要件定義書（`docs/requirements.md`）からの変更点・差分はない。以下の3点を中核ゴールとする。

1. 出発地・目的地・任意経由地（最大3件・並列比較）からリアルタイム渋滞込みの複数ルート比較をWeb画面・API・CLIで提供すること。
2. 地図表示範囲（BBOX）または指定地点周辺のリアルタイム渋滞・混雑を高速道路優先で可視化・要約すること。
3. 高速道路規制の区間を、OSM由来のローカル高速道路マスタ（SQLite）を用いて一般道へ逸れず高速道路本線上に正確描画・検索できること。

### 1.2 システム全体像
本システムは単一リポジトリ内で以下の4要素を統合提供するローカル常駐型システムである。

- **Webフロントエンド**: 単一ページ地図画面（URLクエリ指定による外部ダッシュボード埋め込み対応）。
- **バックエンドREST API**: Bearer認証付きの経路比較・リアルタイム渋滞・高速道路規制・ヘルスチェックAPI。
- **外部連携用CLI**: 外部音声アシスタントや自動化ツールから共通ドメイン層を呼び出し、テキスト要約／JSONを出力するCLI。
- **高速道路マスタ更新バッチ**: Geofabrik公開のOpenStreetMap日本PBFから高速道路本線グラフおよび施設マスタ（SQLite）を定期・手動で再構築するコマンド。

### 1.3 設計方針・コンセプト
- **シンプル＆軽量**: フロントエンドはビルド不要の Vanilla JS + Leaflet、ローカル永続ストアは Python 標準 `sqlite3` で扱える SQLite とし、運用・保守の複雑さを最小化する。
- **正確性優先**: 経路比較は地名文字列を Google Routes API へ直接渡し、高速道路規制の区間描画は高速道路（`motorway` / `motorway_link`）のみで構成したローカル本線グラフで探索することで、他県誤爆と一般道迂回を構造的に排除する。
- **安全な保守運用**: バックエンドは `api → scenario → service → repository → entity` の一方向レイヤ分離と自動テストカバレッジ 100% を維持し、マスタ更新は件数検証＋原子的差し替え＋直前1世代バックアップで安全性を担保する。

### 1.4 用語定義・略語一覧

| 用語 | 定義 | 備考 |
|---|---|---|
| リアルタイム渋滞（Traffic Flow） | 道路リンク単位の現在の混雑度・速度・通行可否を表す交通流情報 | HERE Traffic Flow API v7 から取得 |
| 高速道路規制情報 | 高速道路上の通行止め・事故・渋滞・冬用タイヤ規制・車線規制等の事象および理由 | NEXCO iHighway 公開JSONから取得 |
| 迂回ルート | メインルート（最速基準）以外の代替経路候補（自動迂回および経由地指定ルート） | メインルートとの所要時間差を算出して比較 |
| BBOX（Bounding Box） | 地図の表示範囲を表す矩形座標（`south,west,north,east` の緯度経度4値） | 渋滞・規制の範囲連動取得に使用 |
| IC / JCT / SA / PA | インターチェンジ / ジャンクション / サービスエリア / パーキングエリア | 高速道路上の施設ノード |
| ローカル高速道路マスタ | OSMの高速道路本線（`motorway` / `motorway_link`）と施設ノードから事前構築した SQLite データベース | 一般道迂回と他県誤爆を防ぎ本線ポリラインを解決 |
| PBF（Protocolbuffer Binary Format） | OpenStreetMap の道路・施設データを高圧縮格納したバイナリ形式 | Geofabrik 公開の日本PBFからオフライン抽出 |
| `jamFactor` | HERE Traffic Flow API における道路の混雑度指標（0.0=円滑 〜 10.0=通行止め相当） | 4.0以上を混雑、7.0以上を渋滞として分類 |
| `functionalClass` | HERE Traffic Flow API における道路等級（1=高速道路、2=主要幹線道路、3=準幹線道路） | 高速道路優先の絞り込み・並び替えに使用 |
| Bearer認証 | HTTP `Authorization: Bearer <token>` ヘッダによるトークン認証方式 | ヘルスチェックとHTMLを除く全APIに適用 |
| iHighway | NEXCO3社および本四高速が提供する高速道路交通情報サービス | 規制・通行止め・冬用タイヤ規制の公開JSON提供元 |
| ODbL | Open Database License（OpenStreetMapデータの利用ライセンス） | クレジット表記の必須要件 |

---

## 2. システム方式設計

### 2.1 ハードウェア構成
- **サーバー構成・スペック**: ローカル Linux 端末 1台構成（シングルノード・常駐プロセス）。
  - CPU: 2コア以上
  - メモリ: 2GB 以上（常駐時メモリ消費目安 250MB 以下 ※最小列の起動時インメモリ展開を含む、月1回マスタ更新バッチ実行時のピークメモリ約 200MB〜400MB）
  - ディスク空き容量: 5GB 以上（Geofabrik 日本 PBF 一時展開用約 3GB ＋ SQLite マスタ最新・直前バックアップの2世代分約 200MB）
- **クラウドサービス・リージョン**: 自前クラウドサーバーは使用しない（ローカル常駐構成）。外部 API（Google Maps Platform / HERE / NEXCO / Geofabrik）のみクライアントとして HTTPS 利用する。

### 2.2 ネットワーク構成
- **ネットワーク図概要**:
```mermaid
flowchart LR
    LocalClient["ローカルブラウザ / 外部ダッシュボード"] -->|"HTTP (127.0.0.1:設定ポート)"| App["drive-route サービス"]
    LocalClient -->|"HTTPS (地図タイル・Leaflet CDN)"| MapTiles["OpenStreetMap タイル / CDN"]
    RemoteClient["別端末ブラウザ"] -->|"HTTPS"| Proxy["利用者管理リバースプロキシ"]
    RemoteClient -->|"HTTPS (地図タイル・Leaflet CDN)"| MapTiles
    Proxy -->|"HTTP (127.0.0.1:設定ポート)"| App
    App -->|"HTTPS (TCP 443)"| ExtAPI["外部API群<br/>(Google / HERE / NEXCO / Geofabrik)"]
```
- **セグメント・セキュリティグループ**:
  - インバウンド: 既定でループバックアドレス（`127.0.0.1`）上の設定可能ポート（環境変数 `DRIVE_ROUTE_PORT`、既定値 `8785`）のみ待ち受け、外部インターフェースへ直接公開しない。
  - 別端末アクセスが必要な場合は、利用者が管理するリバースプロキシ（TLS終端・アクセス制御）経由で接続する。
  - アウトバウンド: サーバーから外部 API・PBF 取得向け HTTPS（TCP 443）、およびクライアントブラウザから OpenStreetMap タイルサーバー・Leaflet CDN 向け HTTPS（TCP 443）を使用する。

### 2.3 ソフトウェア構成
- **OS・ミドルウェア・ランタイム**:
  - OS: Linux（systemd 対応ディストリビューション）
  - Python ランタイム: Python 3.12 以上（パッケージ管理・実行は `uv`）
  - データベース: SQLite 3（Python 標準ライブラリ `sqlite3`、外部 DB サーバー不要）
  - ASGI サーバー: Uvicorn 0.34 系
- **フレームワーク・ライブラリ**:

| 区分 | ライブラリ | バージョン方針 | 用途 |
|---|---|---|---|
| Web API | FastAPI | 0.115 系 | REST API ルーティング・依存性注入・OpenAPI |
| スキーマ・型検証 | Pydantic | 2.10 系 | 入出力 DTO・設定モデル・バリデーション |
| HTTP クライアント | httpx | 0.28 系 | 外部 API 呼び出し（タイムアウト・ストリーミング対応） |
| OSM PBF 解析 | osmium（pyosmium） | 4.0 系 | Geofabrik 日本 PBF の 2パス高速抽出 |
| フロントエンド地図 | Leaflet | 1.9.4（CDN配信） | 地図描画・ポリライン・マーカー・ポップアップ |
| テスト実行 | pytest / pytest-cov | pytest 8.x / pytest-cov 6.x | 単体・結合テスト（カバレッジ100%） |
| 静的解析・品質ゲート | ruff / mypy / vulture / deptry | ruff 0.9+ / mypy 1.14+ / vulture 2.14+ / deptry 0.22+ | 複雑度・型検査・デッドコード・未使用依存検出 |
| JS構文・重複検査 | Node.js / jscpd | Node.js 20 LTS / jscpd 4.x | `node --check` によるJS構文検査および重複検出 |

### 2.4 環境構成（本番 / 検証 / 開発）

| 環境 | 実行方式 | ポート・データ | 外部API |
|---|---|---|---|
| 本番環境 | systemd ユーザーサービス常駐＋systemd timer（月1回マスタ更新） | 設定ポート（既定 `8785`）・本番 SQLite マスタ | 本番 API キー |
| 検証環境 | 同一 Linux 端末上の別ポート手動起動（例: `DRIVE_ROUTE_PORT=8786`） | 別ポート・本番同等マスタ | 本番 API キー（実機疎通） |
| 開発環境 | `uv run pytest` によるローカル実行 | テスト用インメモリ / 一時 SQLite マスタ | モック（外部通信なし） |

---

## 3. アプリケーションアーキテクチャ

### 3.1 アーキテクチャ概要図

```mermaid
flowchart TB
    subgraph Entry["入口層（Presentation / Interface）"]
        WebUI["frontend/<br/>(index.html / app.js / style.css)"]
        API["backend/api/<br/>(FastAPI ルータ・認証)"]
        CLI["backend/cli/<br/>(argparse CLI)"]
        Batch["backend/batch/<br/>(マスタ更新バッチ)"]
    end

    subgraph Core["業務層（Application / Domain）"]
        Scenario["backend/scenario/<br/>(ユースケース調整)"]
        Service["backend/service/<br/>(純粋ロジック: 本線探索・簡略化・分類)"]
    end

    subgraph Infra["基盤層（Infrastructure）"]
        Repo["backend/repository/<br/>(外部API / SQLite / 設定IO)"]
        Entity["backend/entity/ & backend/dto/<br/>(型付きモデル・不変データ)"]
    end

    WebUI -->|HTTP + Bearer| API
    API --> Scenario
    CLI --> Scenario
    Batch --> Scenario
    Scenario --> Service
    Scenario --> Repo
    Service --> Entity
    Repo --> Entity
```

3つの入口（Web API・CLI・マスタ更新バッチ）が共通の `scenario` / `service` / `repository` / `entity`・`dto` 層を利用し、ビジネスロジックと外部連携仕様の二重管理を防ぐ。

### 3.2 レイヤー構成・責務分担

| レイヤー | パッケージ | 責務 | 禁止事項 |
|---|---|---|---|
| 入口層 | `backend/api/`, `backend/cli/`, `backend/batch/` | HTTP/CLI引数解析、Bearer認証、DTO変換、終了コード・HTTPステータス変換 | 業務ロジック・SQL・外部HTTP通信の直接記述 |
| シナリオ層 | `backend/scenario/` | 複数サービス・リポジトリの協調（例: 標準ルート＋並列経由地ルートの統合、規制取得＋本線解決） | HTTP/CLI固有オブジェクトへの依存 |
| サービス層 | `backend/service/` | 純粋な業務ロジック（Dijkstra本線探索、Douglas-Peucker簡略化、渋滞分類、重複排除、区間IC抽出） | 外部HTTP通信・ファイルIO・グローバル可変状態 |
| リポジトリ層 | `backend/repository/` | 外部API通信（Google / HERE / NEXCO / Geofabrik）、SQLite読み書き、設定・クレデンシャル読み込み | 業務判断（優先順位計算・要約文生成など） |
| エンティティ・DTO層 | `backend/entity/`, `backend/dto/` | Pydantic モデルおよび dataclass による型付きデータ表現 | 上位層（`api`/`scenario`/`service`/`repository`）への依存 |

### 3.3 モジュール・コンポーネント分割方針
- **1ファイル1責務**: 外部連携先ごと（`google_routes_client.py`、`here_flow_client.py`、`here_geocode_client.py`、`ihighway_client.py`、`pbf_downloader.py`、`highway_master_repo.py`）にリポジトリを分離する。
- **純粋関数の独立**: ポリライン展開、Douglas-Peucker 頂点簡略化、Dijkstra 本線探索、IC名抽出・正規化は IO 非依存の純粋関数モジュールとして切り出し、単体テストカバレッジ 100% を容易にする。
- **依存の向き**: 常に上位から下位への一方向のみとし、下位から上位を呼び出す必要がある場合は Protocol を下位に定義する。

### 3.4 共通部品・ライブラリ一覧

| 共通部品 | 配置 | 責務・再利用範囲 |
|---|---|---|
| 設定・クレデンシャルローダ | `backend/repository/config.py` | `$HOME/.config/drive-route/` および環境変数からポート・APIキー・Bearerトークン・マスタパスを読み込む（API・CLI・バッチ共通） |
| Bearer認証依存関数 | `backend/api/auth.py` | FastAPI `Depends` として全業務APIへ適用し、定数時間比較（`hmac.compare_digest`）でトークン検証を行う |
| 構造化ロガー | `backend/common/logging.py` | アクセスログ・処理時間・未解決IC警告・エラーをJSONまたはキー値形式で標準エラー出力へ出力（機密値マスク付き） |
| 共通例外体系 | `backend/common/errors.py` | `ValidationError` / `ExternalApiError` / `MasterNotReadyError` 等のドメイン例外を定義し、API層・CLI層で統一変換する |

## 4. 機能設計

### 4.1 機能一覧（要件定義との対応）

| 機能ID | 機能名 | 対応要件ID | 優先度 | 入口 |
|---|---|---|---|---|
| FN-001 | 複数ルート・経由地比較 | REQ-001〜REQ-005 | Must | Web API / CLI |
| FN-002 | リアルタイム渋滞表示 | REQ-006〜REQ-009 | Must | Web API / CLI |
| FN-003 | 高速道路規制表示 | REQ-010〜REQ-014 | Must | Web API / CLI |
| FN-004 | 外部埋め込み・URL起動 | REQ-015〜REQ-016 | Must | Web HTML |
| FN-005 | 外部連携用CLI | REQ-017〜REQ-019 | Must | CLI |
| FN-006 | 高速道路マスタ定期更新 | REQ-020〜REQ-022 | Must | バッチCLI |
| FN-007 | API認証・ヘルスチェック | REQ-023〜REQ-024 | Must | Web API |

### 4.2 機能詳細設計

#### 4.2.1 FN-001 複数ルート・経由地比較
- **処理フロー**:
  1. `RouteCompareRequest`（`origin`, `destination`, `vias`）を Pydantic で検証する（`origin`・`destination` は非空・100文字以内、`vias` は最大3件・空文字要素は除去）。
  2. Google Routes API キーの存在を確認する（未設定なら `ConfigError`）。
  3. 標準ルート照会（`computeAlternativeRoutes=true`）と、指定された各経由地ごとの個別照会（`intermediates=[via]`、`computeAlternativeRoutes=false`、最大3件）を並列実行（`ThreadPoolExecutor`、タイムアウト各15秒）する。
  4. 取得した `encodedPolyline` を緯度経度列へ展開し、標準ルートの先頭をメイン（最速基準）として全ルートの `delay_seconds` および `diff_from_primary_seconds` を算出する。
  5. 日本語要約文（`summary_text`）を生成し、`RouteCompareResponse` として返却する。
- **入力・出力定義**:
  - 入力: `origin: str`, `destination: str`, `vias: list[str]`（0〜3件）, `avoid_highways: bool`（既定false）, `avoid_tolls: bool`（既定false）
  - 出力: `origin: GeoPoint`, `destination: GeoPoint`, `routes: list[RouteOption]`, `warnings: list[str]`, `summary_text: str`
- **ビジネスルール・条件分岐**:
  - `lat,lng` 形式にパースできる場合は `location.latLng`、それ以外は `address` として Google Routes API へ直接渡す（`regionCode="JP"`, `languageCode="ja"`）。
  - 経由地ルートのラベルは `via_label`（例: `湾岸線経由`）として区別し、標準ルート群の後ろに並列配置する。
- **エラー処理・例外仕様**:
  - 入力不正: HTTP 400（`E-1001`）。
  - APIキー未設定: HTTP 503（`E-2001`）。
  - 外部APIエラー・タイムアウト・0件応答（標準ルート失敗時）: OSRM 等へフォールバックせず HTTP 502（`E-3001`）と日本語エラーメッセージを返す。
  - 一部経由地ルートのみ失敗した場合（標準ルート成功時）: 標準ルートおよび成功した経由地ルートを HTTP 200 で返却し、失敗した経由地と原因を `warnings` 配列へ含めて画面・CLI へ警告表示する。

#### 4.2.2 FN-002 リアルタイム渋滞表示
- **処理フロー**:
  1. `bbox`（`south,west,north,east`）を検証する（`south < north` かつ `west < east`）。
  2. 幅または高さが `3.0` 度超の場合は外部 API を呼ばず `omitted_reason` 付きで空配列を返す。
  3. 幅または高さが `0.96` 度超の場合は中心基準で `0.96` 度以内へクランプする。
  4. 最大スパンに応じて `functionalClasses` を選択する（`> 0.55°` → `"1"`、`> 0.25°` → `"1,2"`、`<= 0.25°` → `"1,2,3"`）。
  5. HERE Traffic Flow API v7 へ問い合わせ、`jamFactor`・`traversability` からレベル分類（`closed` / `jam` / `crowded`、4.0未満除外）し、`(functional_class ASC, severity_rank ASC, -jam_factor)` 順で上位 800 区間を返す。
- **入力・出力定義**:
  - 入力: `bbox: str`（必須）
  - 出力: `source: str`, `total_count: int`, `omitted_reason: str | None`, `segments: list[TrafficFlowSegment]`
- **エラー処理・例外仕様**:
  - BBOX 形式不正: HTTP 400（`E-1002`）。
  - HERE API キー未設定または通信エラー時は HTTP 200 で空配列＋`omitted_reason` に警告文を返し、他機能の画面表示を阻害しない。

#### 4.2.3 FN-003 高速道路規制表示
- **処理フロー**:
  1. NEXCO iHighway 公開 JSON を取得する（タイムアウト12秒）。
  2. `bbox` 指定時は NEXCO 9エリア境界（`AREA_BOUNDS`）と重ならないエリアを事前スキップする。
  3. `road`・`area`・`kind`（`major` は `closed, ramp, accident, jam, snowTires`、`closed` 指定時は `closed` と `ramp` の両方を含む）で絞り込み、`(road_name, direction, section, kind)` で重複排除し、種別優先度順に並べる。
  4. 各事象の `section` 文字列から施設名を抽出する（`→`/`〜`/`～` があれば最大2施設、なければ単一地点として最大1施設、`SA・スマートIC` 等は1施設扱い）。
  5. サービス起動時に SQLite から最小列のみをインメモリ展開したローカル高速道路マスタ（無向重み付きグラフ：`motorway=1.0`, `motorway_link=1.5`）を用いて、対象エリア境界（`AREA_BOUNDS`）内かつ接続リンクの路線名・路線番号が一致する施設ノードを優先特定し、2施設なら Dijkstra 法で高速道路本線経路を探索して Douglas-Peucker 法（許容誤差 `0.0005` 度）で簡略化する。1施設なら単一座標を返す。
  6. 解決できなかった施設名は警告ログ（`UNRESOLVED_FACILITY`）へ記録し、処理は継続する。
  7. `bbox` 指定時は座標が範囲内に入る事象のみ抽出し、`limit` 件以内で返却する。
- **入力・出力定義**:
  - 入力: `road: str | None`, `area: str | None`, `kind: str | None`, `bbox: str | None`, `limit: int`（1〜200、既定50）
  - 出力: `source: str`, `updated_at_jst: str`, `total_count: int`, `items: list[RegulationItem]`
- **エラー処理・例外仕様**:
  - BBOX 形式不正: HTTP 400（`E-1002`）。
  - iHighway 通信・解析エラー: HTTP 502（`E-3002`）。

#### 4.2.4 FN-004 外部埋め込み・URL起動
- **処理フロー**:
  1. `GET /` 受信時、`frontend/app.js` および `frontend/style.css` の更新時刻（`mtime`）からバージョン文字列を生成する。
  2. `frontend/index.html` テンプレートへバージョン文字列とループバック用 Bearer トークン設定を埋め込んで返却する。
  3. ブラウザ側初期化時に `URLSearchParams` から `origin`・`destination`・`via`（複数可）を読み取り、`origin` と `destination` が両方非空なら検索フォームへ反映して自動でルート比較 API を実行する。
- **エラー処理・例外仕様**:
  - クエリ不正時はフォーム入力値のみ反映し、画面上のステータス領域へエラーメッセージを表示する。

#### 4.2.5 FN-005 外部連携用CLI
- **処理フロー**:
  1. `drive-route` CLI（サブコマンド `compare` / `flow` / `regulations`）の引数を解析する。
     - `compare`: `--origin`（必須）、`--destination`（必須）、`--via`（任意・最大3回指定可）、`--avoid-highways`（任意）、`--avoid-tolls`（任意）、`--json`
     - `flow`: `--place`（必須・地名または `lat,lng`）、`--radius-km`（任意・既定20・最大45）、`--limit`（任意・既定8）、`--json`
     - `regulations`: `--road`（任意）、`--area`（任意）、`--kind`（任意）、`--limit`（任意・既定8）、`--json`
  2. `flow` で `--place` が緯度経度でない場合は HERE Geocoding API（`IF-005`）で座標へ変換し、半径から BBOX を生成して `FN-002` のシナリオ層を実行し、道路名単位で集約する。HERE API キー未設定・通信エラー時は CLI ではエラーとして終了コード `1` を返す。
  3. `compare` は `FN-001`、`regulations` は `FN-003` の共通シナリオ層を実行する。
  4. `--json` 指定時は構造化 JSON を標準出力へ出し、未指定時は箇条書き＋最終行に音声読み上げ向け要約文を出力する。
- **エラー処理・例外仕様**:
  - 例外捕捉時は、通常時は日本語エラーメッセージを標準出力へ、`--json` 指定時は `{"error_code": "E-xxxx", "detail": "..."}` を標準出力へ出力し、終了コード `1` で終了する（正常時は `0`）。

#### 4.2.6 FN-006 高速道路マスタ定期更新
- **処理フロー**:
  1. 稼働中マスタ（存在する場合）の `master_metadata.source_etag` および `built_at_utc` を読み込む。
  2. Geofabrik 日本 PBF へ条件付き GET（`If-None-Match` / `If-Modified-Since`）を実行し、HTTP 304 なら更新不要として正常終了する。
  3. HTTP 200 の場合、一時ディレクトリへストリーミング保存し、`osmium`（`pyosmium`）の 2パス抽出で一時 SQLite DB を構築する（Pass 1: `motorway` / `motorway_link` 収集、Pass 2: 必要ノード座標と `motorway_junction` / 高速近傍 `services`・`rest_area` 収集）。
  4. `facility_count >= 1000` かつ `link_count >= 50000` を検証する。不合格時は一時ファイルを破棄して終了コード `1` で終了する。
  5. 検証合格後、既存マスタを `.bak` へ退避し、一時 SQLite DB を本番マスタパスへアトミックリネームして正常終了する（バッチ本体はサービス再起動を行わず、常駐サービスへの反映は systemd ユニットの `ExecStartPost` または管理者手動再起動で行う）。
- **エラー処理・例外仕様**:
  - 通信エラー・PBF解析失敗・検証NG時は既存マスタを一切変更せず一時ファイルを削除し、エラーログ出力＋終了コード `1`。
  - サービス起動時に本番マスタが存在しない場合は `MasterNotReadyError` を出力して起動を停止する。

#### 4.2.7 FN-007 API認証・ヘルスチェック
- **処理フロー**:
  1. `GET /api/health` は認証なしで稼働状態（`status: "ok"`）およびロード済みマスタの `version_id`・`built_at_utc`・`facility_count`・`link_count` を返す。
  2. その他の `/api/*` は `Authorization: Bearer <token>` を定数時間比較（`hmac.compare_digest`）で検証し、不一致・欠落時は HTTP 401（`E-4001`）を返す。

---

## 5. 画面設計

### 5.1 画面一覧（画面ID・名称・概要・対象ユーザー）

| 画面ID | 画面名 | 概要 | 対象ユーザー |
|---|---|---|---|
| SCR-001 | ドライブ経路・渋滞・規制マップ画面 | 経路・経由地入力、複数ルート比較一覧、リアルタイム渋滞線、高速道路規制一覧・地図描画を統合表示する単一ページ画面 | 一般利用者 |

### 5.2 画面遷移図

```mermaid
stateDiagram-v2
    [*] --> 初期表示: GET /
    初期表示 --> 検索中: URLクエリ(origin/destination)あり
    初期表示 --> 待機中: URLクエリなし（規制・渋滞のみ描画）
    待機中 --> 検索中: 検索ボタン押下
    検索中 --> ルート比較中: POST /api/routes/compare 成功
    検索中 --> エラー表示: バリデーションNG / API失敗
    ルート比較中 --> ルート比較中: ルート選択 / 経由地追加削除 / 地図移動(350ms後再取得) / フィルタ・トグル操作
    ルート比較中 --> 検索中: 条件変更して再検索
    エラー表示 --> 検索中: 再検索
```

単一画面内で検索状態・選択ルート状態・地図BBOX連動状態を管理する。

### 5.3 画面詳細設計

#### 5.3.1 SCR-001 ドライブ経路・渋滞・規制マップ画面
- **レイアウト概要**:
  - CSS Grid による 2ペイン構成（左サイドバー `380px` 固定、右メインエリア `1fr` 全高）。
  - 左サイドバー上から: アプリヘッダ → 検索フォーム（出発地・目的地・動的経由地行・`＋経由地を追加`・`ルートを比較` ボタン）→ ルート比較パネル（ステータス・要約ボックス・ルートカード一覧）→ 規制・渋滞パネル（地図範囲連動チェック・渋滞線チェック・路線フィルタ・種別セレクト・色凡例・規制一覧）。
  - 右メインエリア: Leaflet 地図（OpenStreetMap タイル、`© OpenStreetMap contributors` クレジット表示）。
- **表示項目定義**:

| 項目ID | 項目名 | 型 | 必須/任意 | 初期値 | 備考 |
|---|---|---|---|---|---|
| `origin` | 出発地 | テキスト | 必須 | 空文字（URLクエリ優先） | 最大100文字、地名・道の駅・座標可 |
| `destination` | 目的地 | テキスト | 必須 | 空文字（URLクエリ優先） | 最大100文字 |
| `via[]` | 経由地（0〜3件） | テキスト配列 | 任意 | 0件（URLクエリ優先） | `＋経由地を追加` で追加、各行に削除ボタン、各最大100文字 |
| `avoid-highways` | 高速・有料回避 | チェックボックス | 任意 | `false`（URLクエリ優先） | ON時は `avoid_highways=true`・`avoid_tolls=true` で一般道ルートを比較 |
| `route-list` | ルート比較カード | 表示専用 | - | 空 | 色ドット・左5px色枠・ラベル・説明・所要時間・距離・メイン比差・遅延タグ |
| `bbox-only` | 地図範囲連動 | チェックボックス | 任意 | `true` | OFF時は全国規制対象 |
| `flow-enabled` | リアルタイム渋滞線 | チェックボックス | 任意 | `true` | HERE Flow v7 レイヤー切替 |
| `reg-road` | 規制路線フィルタ | テキスト | 任意 | 空文字 | 最大40文字・部分一致 |
| `reg-kind` | 規制種別フィルタ | セレクト | 任意 | `major` | `major` / 空（すべて） / `closed`（`closed`・`ramp`含む） / `accident` / `jam` / `snowTires` / `laneRestriction` |
| `reg-list` | 規制一覧 | 表示専用 | - | 取得結果 | 種別色バッジ・路線名・方向・区間・理由・通過時間 |

- **ルート配色・描画ルール**:
  - 地図色および規制色（黒・赤・橙・水色）と被らない暖色・寒色ミックスのパレット（`#1d4ed8` ロイヤルブルー、`#db2777` ビビッドマゼンタ、`#7c3aed` ディープパープル、`#0f766e` ディープティール、`#b45309` ディープアンバー、`#be123c` ディープローズ）を順に割り当てる。
  - 全ルート下に白縁取り（`#ffffff`）を敷き、選択ルートは実線太線（本体6px・白縁10px・不透明度0.98）で最前面、非選択ルートは破線（本体5px・白縁8px・不透明度0.86・`dashArray: "10, 8"`）で描画する。
- **高速道路規制・リアルタイム渋滞の描画ルール**:
  - 高速道路規制線は種別色（`closed`/`ramp`=`#111827`＋白縁8px、`jam`=`#ef4444`、`snowTires`=`#38bdf8`、その他=`#f97316`、線幅 4.5〜5px）で描画し、上り・内回りは進行方向左へ `+4.5px`、下り・外回りは `-4.5px` の画面ピクセル平行オフセットを適用して上下線を分離表示する。
  - 単一地点規制（座標1点）は対応種別色のサークルマーカー（半径6px・白枠2px）で描画し、区間線の中点にもポップアップ用マーカーを配置する。
  - リアルタイム渋滞線（HERE Flow v7）は `closed`=`#111827`、`jam`=`#ef4444`、`crowded`=`#f97316`（線幅 4px・不透明度 0.85）で描画し、サイドバーに4色の凡例（通行止め・渋滞・混雑/事故・冬用タイヤ）を常時表示する。
- **操作・イベント定義**:
  - `submit`（検索ボタン）: バリデーション後にボタンを `disabled` にして `POST /api/routes/compare` を実行し、完了後に地図を全ルート範囲へ `fitBounds` する。
  - `click`（ルートカード／ルート線）: 該当ルートを選択状態にし最前面へ移動する。
  - `moveend`（地図移動・ズーム）: 350ms デバウンス後に `GET /api/regulations` および（トグルON時）`GET /api/traffic/flow` を再取得してレイヤーを差し替える。
  - `click`（規制線・マーカー）: 路線名・方向・区間・種別・理由・通過時間をポップアップ表示する。
- **入力バリデーション仕様**:
  - `origin`・`destination`: トリム後1〜100文字。未入力時は検索を中断しエラーメッセージ表示。
  - `via[]`: 最大3件、各トリム後100文字以内（空欄行は送信対象から除外）。3件到達時は `＋経由地を追加` ボタンを無効化。
  - `reg-road`: 40文字以内。
- **権限・表示条件**:
  - 単一利用者前提のため権限による表示・操作の出し分けはなし。

---

## 6. データ設計

### 6.1 論理データモデル（ER図）

```mermaid
erDiagram
    MASTER_METADATA {
        text version_id PK
        text built_at_utc
        text source_url
        text source_etag
        integer facility_count
        integer link_count
    }
    HIGHWAY_NODES {
        integer node_id PK
        real latitude
        real longitude
    }
    HIGHWAY_LINKS {
        integer link_id PK
        integer from_node_id FK
        integer to_node_id FK
        text highway_type
        text road_ref
        text road_name
        real distance_m
    }
    HIGHWAY_FACILITIES {
        integer facility_id PK
        text normalized_name
        text raw_name
        text facility_type
        text road_ref
        integer node_id FK
        real latitude
        real longitude
    }

    HIGHWAY_NODES ||--o{ HIGHWAY_LINKS : "from_node_id / to_node_id"
    HIGHWAY_NODES ||--o{ HIGHWAY_FACILITIES : "node_id"
```

`highway_nodes` を頂点、`highway_links` を高速道路本線・ランプ辺、`highway_facilities` をIC/JCT/SA/PAの検索インデックスとして SQLite 単一ファイルに格納し、`master_metadata` で版数・鮮度・検証件数を管理する。

### 6.2 テーブル一覧（テーブルID・名称・概要・主キー）

| テーブルID | 物理テーブル名 | 概要 | 主キー |
|---|---|---|---|
| TBL-001 | `master_metadata` | マスタ生成日時・ソースETag・収録件数を保持（1行固定） | `version_id` |
| TBL-002 | `highway_nodes` | 高速道路ネットワーク頂点座標を保持 | `node_id` |
| TBL-003 | `highway_links` | 高速道路本線（`motorway`）およびランプ（`motorway_link`）辺を保持 | `link_id` |
| TBL-004 | `highway_facilities` | 正規化IC/JCT/SA/PA名と対応ノードID・座標を保持 | `facility_id` |

### 6.3 テーブル定義

#### 6.3.1 `master_metadata`（TBL-001）
| カラム名 | SQLite型 | 桁・範囲 | NOT NULL | デフォルト | 説明 |
|---|---|---|---|---|---|
| `version_id` | TEXT | 最大64文字 | YES | - | 構築日時由来ID（例: `20261221T030000Z`） |
| `built_at_utc` | TEXT | ISO 8601 | YES | - | UTC生成日時 |
| `source_url` | TEXT | 最大255文字 | YES | - | 取得元PBF URL |
| `source_etag` | TEXT | 最大128文字 | NO | NULL | 条件付きGET用ETag |
| `facility_count` | INTEGER | 0以上 | YES | - | 収録施設数（本番バッチ検証しきい値は `>= 1000`） |
| `link_count` | INTEGER | 0以上 | YES | - | 収録リンク数（本番バッチ検証しきい値は `>= 50000`） |

- インデックス: 主キーのみ。制約: `CHECK (facility_count >= 0 AND link_count >= 0)`。

#### 6.3.2 `highway_nodes`（TBL-002）
| カラム名 | SQLite型 | 桁・範囲 | NOT NULL | デフォルト | 説明 |
|---|---|---|---|---|---|
| `node_id` | INTEGER | 64bit整数 | YES | - | OSMノードID（主キー） |
| `latitude` | REAL | -90.0〜90.0 | YES | - | 緯度（小数点5桁丸め） |
| `longitude` | REAL | -180.0〜180.0 | YES | - | 経度（小数点5桁丸め） |

- インデックス: 主キーのみ（起動時に全量ロードしてメモリ辞書化）。

#### 6.3.3 `highway_links`（TBL-003）
| カラム名 | SQLite型 | 桁・範囲 | NOT NULL | デフォルト | 説明 |
|---|---|---|---|---|---|
| `link_id` | INTEGER | AUTOINCREMENT | YES | - | リンクID（主キー） |
| `from_node_id` | INTEGER | 64bit整数 | YES | - | 始点ノードID |
| `to_node_id` | INTEGER | 64bit整数 | YES | - | 終点ノードID |
| `highway_type` | TEXT | 最大20文字 | YES | - | `motorway` または `motorway_link` |
| `road_ref` | TEXT | 最大32文字 | NO | `''` | 路線番号（例: `E18`） |
| `road_name` | TEXT | 最大100文字 | NO | `''` | 路線名（例: `上信越自動車道`） |
| `distance_m` | REAL | > 0.0 | YES | - | 辺長（メートル） |

- インデックス: `idx_links_from (from_node_id)`、`idx_links_to (to_node_id)`（部分検証・デバッグ照会用）。
- 外部キー: `from_node_id REFERENCES highway_nodes(node_id)`、`to_node_id REFERENCES highway_nodes(node_id)`。

#### 6.3.4 `highway_facilities`（TBL-004）
| カラム名 | SQLite型 | 桁・範囲 | NOT NULL | デフォルト | 説明 |
|---|---|---|---|---|---|
| `facility_id` | INTEGER | AUTOINCREMENT | YES | - | 施設ID（主キー） |
| `normalized_name` | TEXT | 最大100文字 | YES | - | NFKC正規化・空白除去済みの検索用名称 |
| `raw_name` | TEXT | 最大100文字 | YES | - | OSM元名称 |
| `facility_type` | TEXT | 最大24文字 | YES | - | `motorway_junction` / `services` / `rest_area` |
| `road_ref` | TEXT | 最大32文字 | NO | `''` | 接続本線の路線番号 |
| `node_id` | INTEGER | 64bit整数 | YES | - | グラフ上の対応ノードID |
| `latitude` | REAL | -90.0〜90.0 | YES | - | 緯度 |
| `longitude` | REAL | -180.0〜180.0 | YES | - | 経度 |

- インデックス: `idx_fac_norm (normalized_name)`（IC名検索高速化）、`idx_fac_bbox (latitude, longitude)`（エリア境界絞り込み用）。
- 外部キー: `node_id REFERENCES highway_nodes(node_id)`。

### 6.4 マスタデータ設計（初期データ・コード値）
- **規制種別コード（コード定数）**:
  - `closed`: 通行止め（優先度1、色 `#111827`＋白縁、`major` 対象）
  - `ramp`: IC/ランプ閉鎖（優先度2、色 `#111827`＋白縁、`major` 対象）
  - `accident`: 事故（優先度3、色 `#f97316`、`major` 対象）
  - `jam`: 渋滞（優先度4、色 `#ef4444`、`major` 対象）
  - `snowTires`: 冬用タイヤ規制（優先度5、色 `#38bdf8`、`major` 対象）
  - `laneRestriction`: 車線規制（優先度6、色 `#f97316`）
  - `speed`: 速度規制（優先度7、色 `#f97316`）
  - `underRegulation`: その他規制（優先度8、色 `#f97316`）
- **NEXCO 9エリア境界（`AREA_BOUNDS`）**: `area01`（北海道）〜`area09`（九州）の緯度経度矩形を定数定義する。

### 6.5 データ量見積もり・増加予測
四国エリア（88.8MB PBF → SQLite 2.87MB、約2.5万ノード・約2.5万リンク・301施設）の実データ比率から全国 2.6GB PBF へ外挿した見積もりは以下の通り。

| 時点 | `highway_nodes` | `highway_links` | `highway_facilities` | SQLite 容量（1世代） | 2世代合計（本番＋バックアップ） |
|---|---:|---:|---:|---:|---:|
| 初期 | 約 50万行 | 約 55万行 | 約 4,500行 | 約 90 MB | 約 180 MB |
| 1年後 | 約 51万行 | 約 56万行 | 約 4,600行 | 約 93 MB | 約 186 MB |
| 5年後 | 約 58万行 | 約 63万行 | 約 5,000行 | 約 110 MB | 約 220 MB |

## 7. バッチ・帳票設計

### 7.1 バッチ一覧（バッチID・名称・概要・起動タイミング）

| バッチID | バッチ名 | 概要 | 起動タイミング | 実行環境 |
|---|---|---|---|---|
| BAT-001 | 高速道路マスタ定期更新バッチ | Geofabrik 日本 PBF から高速道路本線グラフと IC/JCT/SA/PA マスタ（SQLite）を再構築・検証・原子的差替する | 毎月1日 03:00（systemd timer）および管理者による手動実行 | ローカル Linux 端末（`uv run`） |

### 7.2 バッチ詳細設計

#### 7.2.1 BAT-001 高速道路マスタ定期更新バッチ
- **処理フロー**:
```mermaid
flowchart TD
    A["バッチ開始（タイムアウト2時間）"] --> B["既存SQLiteのETag読込"]
    B --> C["Geofabrik日本PBFへ条件付きGET"]
    C -->|HTTP 304| D["更新なしのため正常終了(0)"]
    C -->|通信エラー| R{"リトライ残あり？(最大2回)"}
    R -->|はい| C
    R -->|いいえ| F["既存マスタ維持・エラーログ出力・異常終了(1)"]
    C -->|HTTP 200| E["一時ディレクトリへPBF保存"]
    E --> G["pyosmium 2パス抽出で一時SQLite作成"]
    G --> H{"facility>=1000 かつ link>=50000？"}
    H -->|NG| I["一時ファイル削除・既存マスタ維持・異常終了(1)"]
    H -->|OK| J["現行SQLiteを.bakへ退避・一時SQLiteを原子的リネーム"]
    J --> K["正常終了(0) ※systemd側はExecStartPostで再起動"]
```
- **入出力ファイル定義**:
  - 入力: Geofabrik 日本 PBF（本番マスタと同一ディレクトリ配下の一時ディレクトリへストリーミング保存し、構築後に自動削除。同一ファイルシステム上での原子的リネームを保証する）
  - 出力: 本番マスタ `$HOME/.local/share/drive-route/highway_master.sqlite3`、直前バックアップ `$HOME/.local/share/drive-route/highway_master.sqlite3.bak`
- **実行スケジュール・依存関係**: 毎月1日 03:00 JST に systemd timer で起動。他バッチへの依存はなし。定期更新ユニットの `ExecStartPost` によりバッチ正常終了時（終了コード `0`）に Web サービスを再起動する（HTTP 304 時も月1回深夜実行のため再起動を許容する。初回手動構築時はサービス未起動のため再起動を実行しない）。定期実行時間帯（毎月1日 03:00〜05:00）と手動実行を重ねない運用とする。
- **エラー時の挙動・リカバリ方式**: ダウンロードの一時断は指数バックオフ（10秒→30秒）で最大2回リトライする。最終失敗・解析失敗・件数検証 NG 時は一時ファイルを削除し、既存マスタを一切変更せず終了コード `1` で終了する。

### 7.3 帳票一覧（帳票ID・名称・概要・出力タイミング）
- 該当なし（PDF・Excel 等の帳票出力機能はスコープ外）。

### 7.4 帳票レイアウト概要
- 該当なし。

---

## 8. 外部インタフェース設計

### 8.1 インタフェース一覧（IF-ID・連携先・方式・方向・タイミング）

| IF-ID | 連携先 | 方式 | 方向 | タイミング | タイムアウト / リトライ |
|---|---|---|---|---|---|
| IF-001 | Google Routes API（Pro枠） | HTTPS POST (JSON) | 双方向 | ルート比較実行時 | 15秒 / リトライなし |
| IF-002 | HERE Traffic Flow API v7 | HTTPS GET (JSON) | 双方向 | 地図移動・CLI `flow` 時 | 12秒 / リトライなし |
| IF-003 | NEXCO iHighway 公開JSON | HTTPS GET (JSON) | 受信 | 画面表示・地図移動・CLI `regulations` 時 | 12秒 / リトライなし |
| IF-004 | Geofabrik 日本 PBF | HTTPS GET (Binary) | 受信 | 月1回バッチ・手動更新時 | 接続15秒・読取120秒 / 指数バックオフ最大2回 |
| IF-005 | HERE Geocoding API | HTTPS GET (JSON) | 双方向 | CLI `flow` で地名指定時 | 8秒 / リトライなし |

#### 外部API連携詳細
- **IF-001 Google Routes API**: `POST https://routes.googleapis.com/directions/v2:computeRoutes`、ヘッダ `X-Goog-Api-Key`・`X-Goog-FieldMask`（`routes.routeLabels,routes.description,routes.distanceMeters,routes.duration,routes.staticDuration,routes.polyline.encodedPolyline,routes.legs.startLocation,routes.legs.endLocation`）、ボディに `origin`, `destination`, `intermediates`（経由地時1地点）, `travelMode="DRIVE"`, `routingPreference="TRAFFIC_AWARE_OPTIMAL"`, `languageCode="ja"`, `regionCode="JP"`。
- **IF-002 HERE Traffic Flow API v7**: `GET https://data.traffic.hereapi.com/v7/flow`、クエリ `in=bbox:west,south,east,north`, `locationReferencing=shape`, `functionalClasses`, `apiKey`。
- **IF-003 高速道路規制JSON**: 環境変数 `DRIVE_ROUTE_REGULATIONS_URL` または `$HOME/.config/drive-route/regulations.url` で指定された URL へ `GET`（認証不要、`User-Agent` 付与、未設定時は空一覧を返却）。
- **IF-004 Geofabrik 日本 PBF**: `GET https://download.geofabrik.de/asia/japan-latest.osm.pbf`（`If-None-Match` / `If-Modified-Since` 付与、環境変数でURL上書き可能）。
- **IF-005 HERE Geocoding API**: `GET https://geocode.search.hereapi.com/v1/geocode`、クエリ `q`, `in=countryCode:JPN`, `lang=ja`, `limit=1`, `apiKey`。

### 8.2 API 設計

#### 共通仕様（座標順序・エラーレスポンス）
- ポリライン座標列はすべて `[latitude, longitude]`（緯度・経度順の2要素配列）で統一する。
- 全エラー応答（HTTP 400 / 401 / 502 / 503）は `{"error_code": "E-xxxx", "detail": "<日本語エラーメッセージ>"}` 形式で統一する。

#### 8.2.1 `GET /api/health`（ヘルスチェック）
- **認証方式**: 不要
- **レスポンス（HTTP 200）**:
  - `{"status": "ok", "master": {"version_id": str, "built_at_utc": str, "facility_count": int, "link_count": int}}`

#### 8.2.2 `POST /api/routes/compare`（複数ルート・経由地比較）
- **認証方式**: `Authorization: Bearer <token>`（必須）
- **リクエストボディ（JSON）**:
  - `origin: str`（必須・1〜100文字）、`destination: str`（必須・1〜100文字）、`vias: list[str]`（任意・0〜3件・各100文字以内）、`avoid_highways: bool`（任意・既定false）、`avoid_tolls: bool`（任意・既定false）
- **レスポンス**:
  - HTTP 200:
    - `origin: {label: str, latitude: float, longitude: float}`
    - `destination: {label: str, latitude: float, longitude: float}`
    - `routes: list[{label: str, description: str, distance_km: float, duration_seconds: int, static_duration_seconds: int, delay_seconds: int, diff_from_primary_seconds: int, is_primary: bool, points: list[[float, float]]}]`
    - `warnings: list[str]`（一部経由地取得失敗時の警告）
    - `summary_text: str`
  - HTTP 400 (`E-1001`): 入力バリデーション不正
  - HTTP 401 (`E-4001`): Bearer 認証エラー
  - HTTP 502 (`E-3001`): Google Routes API 通信エラー・0件応答
  - HTTP 503 (`E-2001`): Google API キー未設定

#### 8.2.3 `GET /api/traffic/flow`（リアルタイム渋滞取得）
- **認証方式**: `Authorization: Bearer <token>`（必須）
- **クエリパラメータ**: `bbox`（必須、`south,west,north,east`）
- **レスポンス**:
  - HTTP 200:
    - `source: str`, `total_count: int`, `omitted_reason: str | null`
    - `segments: list[{level: "closed"|"jam"|"crowded", jam_factor: float, speed_kmh: float, free_flow_kmh: float, functional_class: int, points: list[[float, float]]}]`
  - HTTP 400 (`E-1002`): BBOX 不正
  - HTTP 401 (`E-4001`): Bearer 認証エラー

#### 8.2.4 `GET /api/regulations`（高速道路規制取得）
- **認証方式**: `Authorization: Bearer <token>`（必須）
- **クエリパラメータ**: `road`（任意）、`area`（任意）、`kind`（任意・`major` / `closed`（`ramp`含む） / その他種別コード）、`bbox`（任意）、`limit`（任意・1〜200・既定50）
- **レスポンス**:
  - HTTP 200:
    - `source: str`, `updated_at_jst: str`, `total_count: int`
    - `items: list[{area_name: str, road_name: str, direction: str, section: str, kind: str, kind_label: str, reason: str, jam_distance_km: float | null, passing_time: str | null, points: list[[float, float]]}]`
  - HTTP 400 (`E-1002`): BBOX 不正
  - HTTP 401 (`E-4001`): Bearer 認証エラー
  - HTTP 502 (`E-3002`): iHighway 取得・解析エラー

#### 8.2.5 `GET /` および `GET /static/{filename}`（Web画面・静的アセット配信）
- **認証方式**: 不要（ループバック `127.0.0.1` 配信前提、`static/` は `app.js`・`style.css` のみ許可）
- **クエリパラメータ（`GET /`）**: `origin`（任意）、`destination`（任意）、`via`（任意・複数可）、`avoid_highways`（任意）、`embed`（任意・`1` で地図全面の埋め込みレイアウト）、`zoom`（任意・絶対ズーム `4〜18`）、`zoom_offset`（任意・自動フィット後の相対ズーム増減 `-6〜+6`）、`pan_x`（任意・東西方向の表示位置移動 `-10〜+10`、東/右が正）、`pan_y`（任意・南北方向の表示位置移動 `-10〜+10`、南/下が正）
- **レスポンス**: HTTP 200（`GET /` は `text/html; charset=utf-8` かつ `Cache-Control: no-store` を付与し、静的アセットバージョンおよび起動時 Bearer トークンを埋め込んだ HTML を返却）。

### 8.3 ファイル連携設計
- **設定・クレデンシャルファイル（`$HOME/.config/drive-route/` 配下）**:
  - 形式: プレーンテキスト（1行1値、文字コード UTF-8、改行コード LF、ファイル権限 `600`）
  - ファイル名: `api_token`（Bearerトークン、未存在時は初回起動時に `secrets.token_urlsafe(32)` で権限 `600` 自動生成）、`google-routes.api-key`、`here.api-key`、`regulations.url`（任意・高速道路規制JSONエンドポイント）
  - 各値は対応する環境変数（`DRIVE_ROUTE_API_TOKEN`, `GOOGLE_ROUTES_API_KEY`, `HERE_API_KEY`, `DRIVE_ROUTE_REGULATIONS_URL`）で上書き可能。
- **PBFバイナリ（`IF-004`）**: OpenStreetMap 標準 Protocolbuffer Binary Format（`osmium` ライブラリで直接ストリーム解析）。

---

## 9. 共通設計

### 9.1 認証・認可設計
- **認証方式**: ステートレス Bearer トークン認証（`Authorization: Bearer <token>`）。トークン比較はタイミング攻撃防止のため `hmac.compare_digest` を使用する。
- **セッション管理方式**: セッション・Cookie は使用しない（ステートレス）。
- **権限モデル**: 単一利用者（本人）前提のためロール・RBAC は設けない。

### 9.2 ログ設計
- **ログ種別・出力内容・フォーマット**:
  - 出力先: 標準エラー出力（`stderr`）へ 1行1イベントの構造化ログ（JSON形式）を出力する。
  - アクセスログ: `timestamp`, `level`, `event="http_access"`, `method`, `path`, `status`, `elapsed_ms`
  - 業務・警告ログ: `event="unresolved_facility"`（未解決IC名・路線名・エリア名）、`event="master_updated"`（更新件数・所要時間）
  - エラーログ: `event="error"`, `error_code`, `detail`, `target_url`（APIキー等のクエリパラメータは必ず `[REDACTED]` にマスクする）
- **保管期間・ローテーション方針**: systemd journald のシステム標準ローテーションに委ねる（既定で30日または容量上限管理）。

### 9.3 エラーハンドリング設計
- **エラーコード体系**:

| コード帯 | 区分 | 代表HTTPコード | 例 |
|---|---|---|---|
| `E-1xxx` | 入力・バリデーションエラー | 400 | `E-1001` 必須項目・文字数不正、`E-1002` BBOX形式不正 |
| `E-2xxx` | 設定・マスタ準備不備 | 503 / 起動停止 | `E-2001` APIキー未設定、`E-2002` ローカルマスタ未構築 |
| `E-3xxx` | 外部API・データソース障害 | 502 | `E-3001` Google Routes 失敗、`E-3002` iHighway 失敗、`E-3003` HERE Geocode 失敗 |
| `E-4xxx` | 認証エラー | 401 | `E-4001` Bearerトークン欠落・不一致 |

- **ユーザー向けエラーメッセージ方針**: すべてのエラー応答（API `detail` および CLI 標準出力）に原因と対処のヒントを含む簡潔な日本語メッセージを返し、スタックトレースや機密値は含めない。
- **例外の伝播・ログ出力ルール**: `repository`・`service` 層はドメイン例外（`DriveRouteError` 派生）を送出し、入口層（FastAPI 例外ハンドラ / CLI `main` / バッチ `main`）で一括捕捉してエラーログ出力と HTTP ステータス／終了コード変換を行う。

### 9.4 国際化・多言語対応
- 日本語（`ja`）固定とし、多言語対応は行わない。

## 10. 非機能設計

### 10.1 性能設計
- **目標レスポンスタイムと達成方式**:
  - ルート比較（経由地なし 5.0秒以内／経由地最大3件 10.0秒以内）: `ThreadPoolExecutor` により標準ルートと各経由地ルートを並列照会して待機時間を短縮する。
  - リアルタイム渋滞（3.0秒以内）: フロントエンドで `moveend` に 350ms デバウンスを設け、広域（3.0度超）は API 呼び出しを省略し、0.96度クランプ＋道路クラス優先＋上限 800 区間で転送・描画量を抑制する。
  - 高速道路規制（3.0秒以内・1区間本線探索 100ms 以内）: サービス起動時に SQLite 高速道路マスタをメモリ上の隣接リストへ展開し、Dijkstra 法＋Douglas-Peucker 頂点簡略化（0.0005度）で高速に本線ポリラインを生成する。
  - ヘルスチェック（100ms 以内）: メモリ上のメタ情報のみを返却し、外部通信・ディスク IO を行わない。
- **スケールアウト・スケールアップ方針**: 個人利用のローカル単一プロセス構成のため水平スケールアウトは行わない。データ量増加に対しては必要に応じて実行端末のメモリ・ディスクを拡張する垂直スケールのみで対応する。

### 10.2 可用性・冗長化設計
- **冗長構成**: ロードバランサー・クラスタ構成は設けず、単一プロセス常駐とする。systemd ユーザーサービスの `Restart=on-failure`（`RestartSec=3`）により異常終了時の自動復旧を担保する。
- **バックアップ・リストア方式**:
  - RTO 目標 15分以内・RPO 目標（マスタ最大1ヶ月前バックアップ）を満たすため、月1回マスタ更新成功時に現行 SQLite を `.bak` ファイルとして1世代自動退避する。
  - マスタ異常時は `.bak` を本番パスへ戻してサービスを再起動するだけで復旧できる。

### 10.3 障害・監視設計
- **監視項目・アラート基準**:
  - 死活・マスタ鮮度監視: `GET /api/health` で `status == "ok"` および `master.built_at_utc` を確認する。
  - 性能・エラー監視: 個人利用のため自動アラート通知・常時メトリクス収集は設けず、異常時に構造化ログ（`elapsed_ms`, `error_code`, `unresolved_facility`）を `journalctl` で確認する。
- **障害検知〜復旧フロー**: 13.5 障害対応フローに従う。

---

## 11. セキュリティ設計

### 11.1 通信暗号化
- **外部API通信**: `httpx` の標準 TLS 検証（TLS 1.2 以上・OS CA バンドルによる証明書検証）を使用し、証明書検証の無効化を禁止する。
- **端末間通信**: 本アプリはループバック（`127.0.0.1`）で待ち受け、別端末から閲覧する場合は利用者管理のリバースプロキシ側で TLS 終端・証明書管理を行う。

### 11.2 データ暗号化
- 本システムの SQLite マスタには公開オープンデータ（OSM 高速道路形状・施設名）のみを格納し、個人情報・機密データは保存しない。
- API キーおよび Bearer トークンは `$HOME/.config/drive-route/` 配下にファイル権限 `600`（所有者のみ読み書き可能）で保管し、ログ出力時はクエリパラメータ・ヘッダ値を `[REDACTED]` にマスクする。

### 11.3 脆弱性対策
- **SQLインジェクション**: SQLite クエリはすべてプレースホルダによるパラメータバインドを使用し、文字列結合による SQL 生成を禁止する。
- **XSS（クロスサイトスクリプティング）**: フロントエンドのサイドバー描画は `textContent` および DOM 生成 API（`document.createElement`）を使用し、Leaflet ポップアップへ埋め込む外部文字列（iHighway 路線名・区間・理由等）は専用エスケープ関数で HTML エスケープする。
- **CSRF**: Cookie・セッションを使用せず `Authorization: Bearer` ヘッダのみで認証するため、Cookie ベースの CSRF 攻撃は成立しない。
- **パストラバーサル**: 静的ファイル配信は固定ディレクトリ（`frontend/` 配下の許可ファイルのみ）に限定する。

### 11.4 不正アクセス対策
- 待ち受けアドレスを既定で `127.0.0.1` に限定し、外部ネットワークへ直接露出しない。WAF は導入しない。
- 業務 API すべてに定数時間比較（`hmac.compare_digest`）による Bearer 認証を適用する。

### 11.5 監査ログ・証跡管理
- 全 API リクエストのアクセスログ（日時・メソッド・パス・HTTPステータス・処理時間）およびエラー・認証失敗（HTTP 401）を標準エラー出力へ構造化ログとして記録し、systemd journald の既定ローテーション（30日目安）で保持する。

---

## 12. 移行設計

### 12.1 移行対象・移行方式の概要
- 本システムは新規構築であり、既存データベースからの業務データ移行は発生しない。
- 移行対象は「設定ファイル（APIキー・トークン）の配置」「初回ローカル高速道路マスタの構築」「外部ツール・ダッシュボード接続先の設定」の3点とする。

### 12.2 データ移行設計
- 既存業務データの移行はなし。ローカル高速道路マスタは初回導入時に `BAT-001` を実行して Geofabrik 日本 PBF から新規構築する。

### 12.3 移行手順・スケジュール
1. `$HOME/.config/drive-route/` を作成し、`google-routes.api-key` と `here.api-key` を権限 `600` で配置する。
2. マスタ更新コマンド（`BAT-001`）を手動実行し、初回 SQLite マスタを構築する。
3. 検証用ポート（例: `DRIVE_ROUTE_PORT=8786`）でサービスを起動し、画面表示・ルート比較・経由地比較・渋滞線・高速道路規制・CLI 実行をリハーサル確認する。
4. systemd ユーザーサービス（`drive-route.service`）および月1回タイマー（`drive-route-master-update.timer`）を有効化・起動する。
5. 外部ダッシュボード・外部ツールの接続先を本システムの URL および CLI へ切り替える。

### 12.4 並行運用・カットオーバー方式
- 長期の並行運用は行わず、手順3のリハーサル確認後に一括カットオーバーする。問題発生時は外部ツールの接続先設定を元へ戻し、サービスを停止する。

### 12.5 移行リハーサル・確認方法
- 検証ポート起動状態で `GET /api/health` が `status: "ok"` とマスタ件数（`facility_count >= 1000`, `link_count >= 50000`）を返すこと、および代表区間（名古屋駅→軽井沢駅、上信越道・中央道の規制線）が正常描画されることを確認する。

---

## 13. 運用・保守設計

### 13.1 システム起動・停止手順
- 起動: `systemctl --user start drive-route.service`
- 停止: `systemctl --user stop drive-route.service`
- 再起動: `systemctl --user restart drive-route.service`
- 状態確認: `systemctl --user status drive-route.service` および `curl -s http://127.0.0.1:8785/api/health`
- 手動マスタ更新: `uv run python -m backend.batch.update_highway_master`

### 13.2 定常監視・アラート対応フロー
- 月1回の自動マスタ更新（`drive-route-master-update.timer`）の成否および未解決ICログを `journalctl --user -u drive-route-master-update.service -n 50` および `journalctl --user -u drive-route.service | grep unresolved_facility` で確認する。

### 13.3 バックアップ・リストア手順
- バックアップは `BAT-001` 成功時に `$HOME/.local/share/drive-route/highway_master.sqlite3.bak` へ自動保存される。
- リストア手順:
  1. `systemctl --user stop drive-route.service`
  2. `cp $HOME/.local/share/drive-route/highway_master.sqlite3.bak $HOME/.local/share/drive-route/highway_master.sqlite3`
  3. `systemctl --user start drive-route.service`
  4. `GET /api/health` で復旧を確認する。

### 13.4 パッチ適用・バージョンアップ手順
- 変更ブランチで修正・自動テスト（カバレッジ100%）・コード品質ゲート（違反0件）を通過させ、メインブランチへ取り込んだ後、`uv sync` と `systemctl --user restart drive-route.service` で反映する。

### 13.5 障害対応フロー

| レベル | 症状の例 | 初動対応 |
|---|---|---|
| L1（軽微） | 未解決ICの警告ログ出力、一部規制の1点表示 | 次回マスタ更新または表記正規化ルール追加を Issue 化して計画改修 |
| L2（中） | 外部API（Google / HERE / iHighway）の一時エラー・無料枠上限 | ログの `error_code` と各APIコンソールを確認し、キー見直しまたは外部復旧待ち |
| L3（重大） | サービス起動不能、マスタ破損、画面表示不可 | `journalctl` で原因確認し、プロセス再起動または `.bak` からのリストアで 15分以内に復旧 |

```mermaid
flowchart TD
    A["障害検知"] --> B["/api/health と journalctl ログ確認"]
    B --> C{"障害レベル判定"}
    C -->|L3: 起動不能・マスタ破損| D["サービス再起動 または .bakリストア"]
    C -->|L2: 外部APIエラー| E["APIコンソール確認・キー見直し"]
    C -->|L1: 未解決IC等| F["Issue起票して計画改修"]
    D --> G["/api/health と画面疎通で復旧確認"]
    E --> G
```

---

## 14. テスト方針・計画

### 14.1 テスト種別と担当

| テスト種別 | 対象・内容 | 担当 | 実施要否 |
|---|---|---|---|
| 単体テスト | Python 全モジュールの関数・クラス（外部APIモック）、JS 構文チェック | 開発担当 | 必須 |
| 結合テスト | FastAPI `TestClient` と軽量テスト SQLite マスタによる全API・認証・CLI一貫検証 | 開発担当 | 必須 |
| システムテスト | ローカル検証環境での実外部API・実SQLiteマスタ疎通およびバッチ実行確認 | 開発担当 | 必須 |
| 負荷テスト | 同時多数アクセスによる高負荷検証 | - | 不要（個人利用のため対象外） |
| セキュリティテスト | 認証拒否（401）・HTMLエスケープ・SQLバインド・機密ログマスクの自動テスト検証 | 開発担当 | 必須（単体・結合に包含） |
| 受入テスト（UAT） | 要件定義書 `REQ-001`〜`REQ-024` 全24項目の実機画面・CLI確認 | プロダクトオーナー（本人） | 必須 |

### 14.2 テスト環境・ツール
- **開発・CI環境**: `uv run pytest --cov=backend --cov-report=term-missing --cov-fail-under=100`、`node --check frontend/app.js`、品質ゲートツール（`ruff`, `mypy --strict`, `jscpd`, `vulture`, `deptry`）。
- **テストデータ**: 外部API応答は固定JSONフィクスチャ、高速道路マスタは主要3区間を含む軽量テスト SQLite をテスト実行時に動的生成する。

### 14.3 テスト完了基準
- 単体・結合・セキュリティ自動テストの合格率 100%（失敗・スキップ 0件）。
- バックエンド自動テストカバレッジ 100%。
- コード品質ゲート（大きさ・規約・重複・デッドコード）の違反 0件。
- UAT（`REQ-001`〜`REQ-024`）の全24項目合格、重大度高・中の未解決不具合 0件。

### 14.4 テストスケジュール概要
1. **実装完了時**: 単体テスト・結合テスト・品質ゲートを完了。
2. **システム結合時**: 検証ポートで実外部API・実SQLiteマスタによるシステムテストを実施。
3. **リリース前**: プロダクトオーナーによる UAT（全24要件）を実施し、合格後に本番カットオーバー。
