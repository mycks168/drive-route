"""設定およびクレデンシャル読み込みリポジトリ。"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import secrets

DEFAULT_PORT = 8785
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PBF_URL = "https://download.geofabrik.de/asia/japan-latest.osm.pbf"
DEFAULT_CONFIG_DIR = Path.home() / ".config" / "drive-route"
DEFAULT_DATA_DIR = Path.home() / ".local" / "share" / "drive-route"
DEFAULT_MASTER_FILENAME = "highway_master.sqlite3"
CREDENTIAL_FILE_MODE = 0o600


@dataclass(frozen=True)
class AppSettings:
    """アプリケーション実行設定。"""

    host: str
    port: int
    config_dir: Path
    master_db_path: Path
    pbf_url: str


def load_app_settings() -> AppSettings:
    """環境変数と既定値からアプリケーション設定を構築する。"""
    host = os.environ.get("DRIVE_ROUTE_HOST", DEFAULT_HOST).strip() or DEFAULT_HOST
    raw_port = os.environ.get("DRIVE_ROUTE_PORT", str(DEFAULT_PORT)).strip()
    port = int(raw_port) if raw_port.isdigit() else DEFAULT_PORT
    config_dir = Path(os.environ.get("DRIVE_ROUTE_CONFIG_DIR", str(DEFAULT_CONFIG_DIR)))
    master_path = Path(
        os.environ.get("DRIVE_ROUTE_MASTER_DB", str(DEFAULT_DATA_DIR / DEFAULT_MASTER_FILENAME))
    )
    pbf_url = os.environ.get("DRIVE_ROUTE_PBF_URL", DEFAULT_PBF_URL).strip() or DEFAULT_PBF_URL
    return AppSettings(
        host=host,
        port=port,
        config_dir=config_dir,
        master_db_path=master_path,
        pbf_url=pbf_url,
    )


def _read_secret_file(path: Path) -> str | None:
    """クレデンシャルファイルから1行目を安全に読み込む。"""
    if not path.is_file():
        return None
    content = path.read_text(encoding="utf-8").strip()
    return content or None


def resolve_bearer_token(config_dir: Path = DEFAULT_CONFIG_DIR) -> str:
    """Bearerトークンを取得し、未存在時は権限600で自動生成して保存する。"""
    env_token = os.environ.get("DRIVE_ROUTE_API_TOKEN", "").strip()
    if env_token:
        return env_token
    token_path = config_dir / "api_token"
    existing = _read_secret_file(token_path)
    if existing:
        return existing
    config_dir.mkdir(parents=True, exist_ok=True)
    generated = secrets.token_urlsafe(32)
    token_path.write_text(generated + "\n", encoding="utf-8")
    token_path.chmod(CREDENTIAL_FILE_MODE)
    return generated


def resolve_google_routes_key(config_dir: Path = DEFAULT_CONFIG_DIR) -> str | None:
    """Google Routes API キーを環境変数または設定ファイルから取得する。"""
    env_key = os.environ.get("GOOGLE_ROUTES_API_KEY", "").strip()
    if env_key:
        return env_key
    return _read_secret_file(config_dir / "google-routes.api-key")


def resolve_here_api_key(config_dir: Path = DEFAULT_CONFIG_DIR) -> str | None:
    """HERE API キーを環境変数または設定ファイルから取得する。"""
    env_key = os.environ.get("HERE_API_KEY", "").strip()
    if env_key:
        return env_key
    return _read_secret_file(config_dir / "here.api-key")


def resolve_regulations_url(config_dir: Path = DEFAULT_CONFIG_DIR) -> str | None:
    """高速道路規制JSONの取得URLを環境変数または設定ファイルから取得する。"""
    env_url = os.environ.get("DRIVE_ROUTE_REGULATIONS_URL", "").strip()
    if env_url:
        return env_url
    return _read_secret_file(config_dir / "regulations.url")
