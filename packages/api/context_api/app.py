"""FastAPI application factory mounting REST and event routes, FastMCP, CORS, and static UI."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from context_core.exceptions import ContextLakeError
from context_core.models import ActorMode, ChannelMode
from context_core.org import OrgDirectory
from context_mcp.curation_tools import asks_first
from context_mcp.agent_server import create_agent_mcp_server
from context_mcp.server import create_primitive_mcp_server

from context_api.auth import ApiAuthMode
from context_api.bootstrap import AppRuntimeContext, build_runtime_context_sync
from context_api.claim_routes import router as claim_router
from context_api.conflict_routes import router as conflict_router
from context_api.entity_routes import router as entity_router
from context_api.graph_routes import router as graph_router
from context_api.memory_routes import router as memory_router
from context_api.page_routes import router as page_router
from context_api.proposal_routes import router as proposal_router
from context_api.record_routes import router as record_router
from context_api.system_routes import router as system_router
from context_api.topic_routes import router as topic_router
from context_api.versioning_routes import AttributionMiddleware
from context_api.versioning_routes import router as versioning_router
from context_api.vocabulary_routes import router as vocabulary_router
from context_api.wiki_routes import router as wiki_router
from context_api.layers_routes import router as layers_router
from context_api.tools_routes import router as tools_router
from context_api.tokens_routes import router as tokens_router
from context_api.agent_routes import router as agent_router
from context_api.start_routes import router as start_router
from context_api.agents_routes import router as agents_router
from context_api.curation_routes import router as curation_router
from context_api.usage_routes import router as usage_router
from context_api.viewer_routes import router as viewer_router


SWAGGER_UI = Path(__file__).resolve().parent / "swagger_ui"


def _add_api_docs(app: FastAPI) -> None:
    """The API reference at /docs, from files in this package. A reader's browser contacts nobody but the lake."""
    app.mount("/docs/files", StaticFiles(directory=str(SWAGGER_UI)), name="docs-files")

    # Addresses are relative to the page, so they work under any ECL_BASE_PATH
    @app.get("/docs", include_in_schema=False)
    async def api_docs() -> HTMLResponse:
        return get_swagger_ui_html(
            openapi_url="openapi.json",
            title=f"{app.title}: API",
            swagger_js_url="docs/files/swagger-ui-bundle.js",
            swagger_css_url="docs/files/swagger-ui.css",
            swagger_favicon_url="docs/files/favicon-32x32.png",
            swagger_ui_parameters={"validatorUrl": None},  # by default it sends this page's address to swagger.io
        )

    @app.get("/redoc", include_in_schema=False)
    async def old_api_docs() -> RedirectResponse:
        return RedirectResponse("docs")


def create_app(
    *,
    runtime: AppRuntimeContext | None = None,
    repo_root: Path | str | None = None,
    db_path: Path | str | None = None,
    runtime_dir: Path | str | None = None,
    auth_mode: ApiAuthMode | None = None,
    default_user_id: str | None = "user:fund-steward",
    default_actor_mode: ActorMode = "obo",
    default_channel_mode: ChannelMode = "direct",
    seed_fixtures: bool = True,
    ephemeral: bool = False,
    portal_app: str | None = None,
    portal_prefix: str | None = None,
    sign_in_module: str | None = None,
    storage_module: str | None = None,
    org_config: Path | str | None = None,
    org: OrgDirectory | None = None,
) -> FastAPI:
    """Create the configured Enterprise Context Lake FastAPI application (OpenAPI 3.1)."""
    asks_first()  # a mistyped ECL_ASSISTANT_CHANGES stops the server here, not at someone's first request
    ctx = runtime or build_runtime_context_sync(
        repo_root=repo_root,
        db_path=db_path,
        runtime_dir=runtime_dir,
        auth_mode=auth_mode,
        default_user_id=default_user_id,
        default_actor_mode=default_actor_mode,
        default_channel_mode=default_channel_mode,
        seed_fixtures=seed_fixtures,
        ephemeral=ephemeral,
        portal_app=portal_app,
        portal_prefix=portal_prefix,
        sign_in_module=sign_in_module,
        storage_module=storage_module,
        org_config=org_config,
        org=org,
    )

    primitive_mcp = create_primitive_mcp_server(ctx.mcp_runtime)

    # Stateless Streamable HTTP JSON responses work cleanly across multi-worker Uvicorn, httpx, and FastMCP clients.
    primitive_http = primitive_mcp.http_app(path="/", stateless_http=True, json_response=True)
    agent_mcp = create_agent_mcp_server(ctx.mcp_runtime, ctx.agents)
    agent_http = agent_mcp.http_app(path="/", stateless_http=True, json_response=True)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with AsyncExitStack() as stack:
            await ctx.initialize()
            await stack.enter_async_context(primitive_http.lifespan(app))
            await stack.enter_async_context(agent_http.lifespan(app))
            try:
                yield
            finally:
                await ctx.close()

    app = FastAPI(
        title="Enterprise Context Lake",
        version="0.1.0",
        description=(
            "Bitemporal institutional knowledge substrate with fail-closed MNPI wall barriers, "
            "decoupled claim/evidence ACLs, N-way conflicts, and a FastMCP server."
        ),
        lifespan=lifespan,
        docs_url=None,  # FastAPI's own pages load their scripts from a public CDN: see _add_api_docs
        redoc_url=None,
    )
    _add_api_docs(app)

    app.state.runtime = ctx
    app.state.primitive_mcp = primitive_mcp
    app.state.agent_mcp = agent_mcp

    # The Vite dev server and local tooling, in mock mode only. With real sign-in, a page an assistant serves on the
    # person's own machine could otherwise act as them.
    if ctx.auth.auth_mode == "mock":
        app.add_middleware(
            CORSMiddleware,
            allow_origins=[
                "http://localhost:5173",
                "http://127.0.0.1:5173",
                "http://localhost:4173",
                "http://127.0.0.1:4173",
                "http://localhost:8000",
                "http://127.0.0.1:8000",
            ],
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=["ETag", "Content-Disposition"],
        )

    # Authoritative ADR-005 error envelope: { "error": { "code": "...", "message": "..." } }
    @app.exception_handler(ContextLakeError)
    async def _handle_domain_error(request: Request, exc: ContextLakeError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=exc.to_error_dict())

    @app.exception_handler(PermissionError)
    async def _handle_permission_error(request: Request, exc: PermissionError) -> JSONResponse:
        return JSONResponse(
            status_code=403,
            content={"error": {"code": "forbidden", "message": str(exc) or "Permission denied"}},
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "; ".join(
                        f"{'.'.join(str(p) for p in err.get('loc', ()))}: {err.get('msg', 'invalid')}"
                        for err in exc.errors()[:5]
                    ),
                }
            },
        )

    for router in (
        system_router,
        entity_router,
        topic_router,
        graph_router,
        claim_router,
        conflict_router,
        memory_router,
        versioning_router,
        vocabulary_router,
        wiki_router,
        layers_router,
        tokens_router,
        tools_router,
        agent_router,
        start_router,
        agents_router,
        curation_router,
        viewer_router,
        usage_router,
        page_router,
        proposal_router,
        record_router,
    ):
        app.include_router(router)
    app.add_middleware(AttributionMiddleware)

    app.mount("/mcp", primitive_http)
    app.mount("/agent-mcp", agent_http)

    # Enforce HTTP 401/503 auth & revocation on /mcp* and /agent-mcp* and eliminate trailing-slash 307 redirects on POST /mcp
    @app.middleware("http")
    async def _mcp_gate_and_slash_middleware(request: Request, call_next):
        path = request.scope.get("path", "")
        if path in ("/mcp", "/agent-mcp"):
            request.scope["path"] = path + "/"
            path = request.scope["path"]
        if path.startswith(("/mcp/", "/agent-mcp/")):
            try:
                if path.startswith("/mcp/"):
                    await ctx.auth.resolve_principal(request.headers, store=ctx.registry.store, surface="token")
                else:
                    await ctx.agents.resolve(request.headers)
            except ContextLakeError as exc:
                return JSONResponse(status_code=exc.status_code, content=exc.to_error_dict())
        return await call_next(request)

    # Optionally serve built frontend (`apps/web/dist`) if present
    dist_dir = ctx.repo_root / "apps" / "web" / "dist"
    index_html = dist_dir / "index.html"
    if dist_dir.is_dir() and index_html.is_file():
        # Approvals are clicks, so no other site may show this one inside itself and borrow a click
        unframed = {"Content-Security-Policy": "frame-ancestors 'self'", "X-Frame-Options": "SAMEORIGIN"}
        assets_dir = dist_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="web-assets")

        @app.get("/", include_in_schema=False, response_model=None)
        async def serve_spa_root() -> FileResponse:
            return FileResponse(str(index_html), headers=unframed)

        @app.get("/{spa_path:path}", include_in_schema=False, response_model=None)
        async def serve_spa_fallback(spa_path: str) -> FileResponse | JSONResponse:
            reserved = ("api/", "agent/", "agent-mcp", "mcp", "healthz", "llms.txt", "agents", "docs", "openapi.json", "redoc")
            if spa_path.startswith(reserved):
                return JSONResponse(
                    status_code=404,
                    content={"error": {"code": "not_found", "message": "Resource not found"}},
                )
            candidate = (dist_dir / spa_path).resolve()
            try:
                candidate.relative_to(dist_dir.resolve())
                if candidate.is_file():
                    return FileResponse(str(candidate), headers=unframed)
            except ValueError:
                pass
            return FileResponse(str(index_html), headers=unframed)

    return app
