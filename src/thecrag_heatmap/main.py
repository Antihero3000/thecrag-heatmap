from contextlib import asynccontextmanager
from ipaddress import ip_address
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from thecrag_heatmap import queries
from thecrag_heatmap.api_client import APIError
from thecrag_heatmap.config import Settings
from thecrag_heatmap.database import Database, SyncBusy
from thecrag_heatmap.queries import Filters
from thecrag_heatmap.sync import Synchronizer

FilterParams = Annotated[Filters, Depends()]


def create_app(settings=None):
    @asynccontextmanager
    async def lifespan(app):
        config = settings or Settings.load()
        app.state.db = Database(config.db_path)
        app.state.sync = Synchronizer(app.state.db, config.api_key)
        yield

    app = FastAPI(title="thecrag-heatmap", lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    @app.get("/api/ascents")
    def ascents(request: Request, filters: FilterParams, geocoded: bool = False,
                limit: Annotated[int, Query(ge=1, le=1000)] = 100,
                offset: Annotated[int, Query(ge=0, le=9223372036854775807)] = 0):
        return queries.ascents(request.app.state.db, filters, geocoded, limit, offset)

    @app.get("/api/heatmap")
    def heatmap(request: Request, filters: FilterParams):
        return queries.heatmap(request.app.state.db, filters)

    @app.get("/api/stats")
    def stats(request: Request, filters: FilterParams):
        return queries.stats(request.app.state.db, filters)

    @app.get("/api/filters")
    def filter_options(request: Request):
        return queries.filter_options(request.app.state.db)

    @app.get("/api/sync/status")
    def status(request: Request):
        running = request.app.state.sync.running()
        return {**request.app.state.db.status(), "running": running}

    @app.post("/api/sync")
    def synchronize(request: Request):
        try:
            loopback = ip_address(request.client.host).is_loopback if request.client else False
        except ValueError:
            loopback = False
        origin = request.headers.get("origin")
        local_origin = f"{request.url.scheme}://{request.headers['host']}"
        if (
            not loopback or (origin is not None and origin != local_origin)
            or request.headers.get("x-thecrag-sync") != "1"
        ):
            raise HTTPException(403, "Sync requires a local request.")
        try:
            return request.app.state.sync.run()
        except SyncBusy as exc:
            raise HTTPException(409, str(exc)) from None
        except APIError as exc:
            raise HTTPException(502, str(exc)) from None

    app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True), name="ui")
    return app


app = create_app()
