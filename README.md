# drive-route

出発地・目的地・任意経由地（最大3件）からリアルタイム渋滞込みの複数ルートを比較し、地図表示範囲のリアルタイム渋滞・混雑線および高速道路の通行止め・事故・渋滞・冬用タイヤ規制を1画面またはCLIで確認する単独Webアプリケーションです。

## 使い方

### 1. APIキーの準備

Google Routes API キーおよび HERE API キーを `$HOME/.config/drive-route/` 配下（パーミッション `600`）へ配置します（環境変数 `GOOGLE_ROUTES_API_KEY`・`HERE_API_KEY` でも指定できます）。

```bash
mkdir -p ~/.config/drive-route
printf '%s\n' '<YOUR_GOOGLE_ROUTES_API_KEY>' > ~/.config/drive-route/google-routes.api-key
printf '%s\n' '<YOUR_HERE_API_KEY>' > ~/.config/drive-route/here.api-key
chmod 600 ~/.config/drive-route/google-routes.api-key ~/.config/drive-route/here.api-key
```

高速道路の規制・通行止め一覧を表示する場合は、取得先 JSON の URL を `$HOME/.config/drive-route/regulations.url`（または環境変数 `DRIVE_ROUTE_REGULATIONS_URL`）に設定します（未設定時は規制一覧をスキップします）。

### 2. 初回高速道路マスタの構築

初回起動前に高速道路マスタ更新コマンドを実行します（月1回の定期更新も同じコマンドで実行できます）。

```bash
uv run drive-route-update-master
```

### 3. Webアプリの起動

```bash
uv run drive-route-server
```

ブラウザで `http://127.0.0.1:8785/` を開きます（ポート番号は環境変数 `DRIVE_ROUTE_PORT` で変更できます）。

URLクエリで出発地・目的地・経由地を指定すると、開いた直後にルート比較を自動実行します（外部ダッシュボードへの埋め込み表示でも利用できます）。

```text
http://127.0.0.1:8785/?origin=名古屋駅&destination=軽井沢駅
http://127.0.0.1:8785/?origin=さいたま市&destination=静岡駅&via=首都高速湾岸線
```

### 4. CLIからの実行

```bash
# 複数ルート・経由地比較（一般道のみは --avoid-highways --avoid-tolls を付与）
uv run drive-route compare --origin 名古屋駅 --destination 軽井沢駅 --via 富山駅
uv run drive-route compare --origin 名古屋駅 --destination バンテリンドームナゴヤ --avoid-highways --avoid-tolls

# 指定地点周辺のリアルタイム渋滞・混雑
uv run drive-route flow --place 名古屋駅 --radius-km 20

# 高速道路の規制・通行止め・冬用タイヤ規制
uv run drive-route regulations --road 上信越道 --kind snowTires
```

`--json` を付けると構造化JSONで出力します。

### 制約・注意事項

- 高速道路の規制理由一覧は NEXCO3社および本四高速が対象です（首都高速・名古屋高速など都市高速の規制理由テキストは含まれません。ルート所要時間比較とリアルタイム渋滞線には都市高速も含まれます）。
- 高速道路規制データは私的利用の範囲で使用してください。
- 地図データおよびタイルは OpenStreetMap（© OpenStreetMap contributors, ODbL）を利用しています。
- 運転中の画面操作・注視は行わず、停車中の操作または音声アシスタント経由で利用してください。
