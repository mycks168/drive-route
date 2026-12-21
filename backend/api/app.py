"""FastAPI アプリケーションおよび全エンドポイント定義。"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
import time

from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

from backend.api.auth import verify_bearer_header
from backend.common.errors import DriveRouteError, InputValidationError
from backend.common.logging import log_event
from backend.dto.request.models import RouteCompareRequest
from backend.dto.response.models import (
    ErrorResponse,
    HealthResponse,
    MasterInfoResponse,
    RegulationListResponse,
    RouteCompareResponse,
    TrafficFlowResponse,
)
from backend.entity.models import MasterMetadata
from backend.repository.config import DEFAULT_CONFIG_DIR
from backend.scenario.regulations import RegulationQuery, get_regulations
from backend.scenario.route_compare import compare_routes
from backend.scenario.traffic_flow import get_traffic_flow_for_bbox
from backend.service.highway_graph import HighwayGraph

DEFAULT_FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
ALLOWED_STATIC_FILES: dict[str, str] = {
    "app.js": "application/javascript; charset=utf-8",
    "style.css": "text/css; charset=utf-8",
}


@dataclass(frozen=True)
class AppContext:
    """APIアプリケーションが保持する不変の実行コンテキスト。"""

    bearer_token: str
    config_dir: Path
    frontend_dir: Path
    master_metadata: MasterMetadata
    highway_graph: HighwayGraph


def _compute_static_version(frontend_dir: Path) -> str:
    """静的ファイル更新時刻からキャッシュバスター文字列を生成する。"""
    mtimes = [
        int((frontend_dir / name).stat().st_mtime)
        for name in ALLOWED_STATIC_FILES
        if (frontend_dir / name).is_file()
    ]
    return str(max(mtimes)) if mtimes else "1"


def _render_index_html(frontend_dir: Path, bearer_token: str) -> str:
    """index.html テンプレートへバージョンとトークンを埋め込む。"""
    template = (frontend_dir / "index.html").read_text(encoding="utf-8")
    version = _compute_static_version(frontend_dir)
    return template.replace("__STATIC_VERSION__", version).replace("__API_TOKEN__", bearer_token)


def _register_middleware_and_errors(app: FastAPI) -> None:
    """アクセスログミドルウェアと共通エラーハンドラを登録する。"""

    @app.middleware("http")
    async def access_log_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        """全リクエストの処理時間とステータスを構造化ログへ記録する。"""
        start = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 1)
        log_event(
            "INFO",
            "http_access",
            method=request.method,
            path=request.url.path,
            status=response.status_code,
            elapsed_ms=elapsed_ms,
        )
        return response

    @app.exception_handler(DriveRouteError)
    async def handle_domain_error(_request: Request, exc: DriveRouteError) -> JSONResponse:
        """ドメイン例外を共通エラーJSON形式へ変換する。"""
        log_event("ERROR", "domain_error", error_code=exc.error_code, detail=exc.detail)
        body = ErrorResponse(error_code=exc.error_code, detail=exc.detail)
        return JSONResponse(status_code=exc.status_code, content=body.model_dump())

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        """FastAPI リクエスト検証エラーを E-1001 へ統一変換する。"""
        detail = "; ".join(str(err.get("msg", "入力が不正です")) for err in exc.errors())
        log_event("WARNING", "validation_error", error_code="E-1001", detail=detail)
        body = ErrorResponse(error_code="E-1001", detail=detail)
        return JSONResponse(status_code=400, content=body.model_dump())


def _register_static_routes(app: FastAPI, context: AppContext) -> None:
    """HTML配信・静的アセット・ヘルスチェックの公開ルートを登録する。"""

    @app.get("/", response_class=HTMLResponse)
    def get_index() -> HTMLResponse:
        """Web画面HTMLを Cache-Control: no-store 付きで配信する。"""
        html = _render_index_html(context.frontend_dir, context.bearer_token)
        return HTMLResponse(content=html, headers={"Cache-Control": "no-store"})

    @app.get("/static/{filename}")
    def get_static_file(filename: str) -> FileResponse:
        """許可された静的アセットのみを配信する（パストラバーサル防止）。"""
        media_type = ALLOWED_STATIC_FILES.get(filename)
        if media_type is None:
            raise InputValidationError(f"許可されていない静的ファイルです: {filename}", "E-1001")
        file_path = context.frontend_dir / filename
        if not file_path.is_file():
            raise InputValidationError(f"静的ファイルが見つかりません: {filename}", "E-1001")
        return FileResponse(path=file_path, media_type=media_type)

    @app.get("/api/health", response_model=HealthResponse)
    def get_health() -> HealthResponse:
        """稼働状態およびロード済み高速道路マスタ情報を返す。"""
        meta = context.master_metadata
        return HealthResponse(
            status="ok",
            master=MasterInfoResponse(
                version_id=meta.version_id,
                built_at_utc=meta.built_at_utc,
                facility_count=meta.facility_count,
                link_count=meta.link_count,
            ),
        )


def _register_protected_routes(app: FastAPI, context: AppContext) -> None:
    """Bearer認証が必要な業務APIルートを登録する。"""

    async def require_auth(authorization: str | None = Header(default=None)) -> None:
        """保護対象エンドポイントで Bearer 認証を強制する依存関数。"""
        verify_bearer_header(authorization, context.bearer_token)

    @app.post("/api/routes/compare", response_model=RouteCompareResponse, dependencies=[Depends(require_auth)])
    def post_compare_routes(payload: RouteCompareRequest) -> RouteCompareResponse:
        """複数ルート・経由地並列比較を実行する。"""
        return compare_routes(payload, config_dir=context.config_dir)

    @app.get("/api/traffic/flow", response_model=TrafficFlowResponse, dependencies=[Depends(require_auth)])
    def get_flow(bbox: str = Query(..., min_length=7, max_length=80)) -> TrafficFlowResponse:
        """地図表示範囲のリアルタイム渋滞線を取得する。"""
        return get_traffic_flow_for_bbox(bbox, config_dir=context.config_dir)

    @app.get("/api/regulations", response_model=RegulationListResponse, dependencies=[Depends(require_auth)])
    def get_regs(
        road: str | None = Query(default=None, max_length=40),
        area: str | None = Query(default=None, max_length=20),
        kind: str | None = Query(default=None, max_length=32),
        bbox: str | None = Query(default=None, max_length=80),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> RegulationListResponse:
        """高速道路規制一覧と本線ポリラインを取得する。"""
        query = RegulationQuery(road=road, area=area, kind=kind, bbox_text=bbox, limit=limit)
        return get_regulations(query, context.highway_graph, config_dir=context.config_dir)


def create_app(context: AppContext) -> FastAPI:
    """AppContext を注入した FastAPI アプリケーションを生成する。"""
    app = FastAPI(title="drive-route", version="1.0.0")
    _register_middleware_and_errors(app)
    _register_static_routes(app, context)
    _register_protected_routes(app, context)
    return app


def create_default_app(
    bearer_token: str,
    master_metadata: MasterMetadata,
    highway_graph: HighwayGraph,
    config_dir: Path = DEFAULT_CONFIG_DIR,
    frontend_dir: Path = DEFAULT_FRONTEND_DIR,
) -> FastAPI:
    """テストおよび起動処理から簡潔に FastAPI アプリを組み立てるヘルパー。"""
    context = AppContext(
        bearer_token=bearer_token,
        config_dir=config_dir,
        frontend_dir=frontend_dir,
        master_metadata=master_metadata,
        highway_graph=highway_graph,
    )
    return create_app(context)
