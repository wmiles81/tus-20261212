"""The loopback-only local service."""

from contextlib import asynccontextmanager, closing
from dataclasses import asdict
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from .access import COOKIE, SAFE_METHODS, SESSION_SECONDS, access_db, csrf_for, redeem_pair, require
from .db import connect, home_lock, migrate, record_audit


HOST = "127.0.0.1"
PORT = 8765


class PairBody(BaseModel):
    code: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")


def create_app(home: Path, *, port: int = PORT) -> FastAPI:
    authority = f"{HOST}:{port}"
    origin = f"http://{authority}"

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        with home_lock(home):
            with closing(connect(home)) as db:
                migrate(db)
            yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.home = home

    def denied(action: str, target: str) -> None:
        with access_db(home) as db:
            record_audit(db, action, target, "denied")

    @app.middleware("http")
    async def local_boundary(request: Request, call_next):
        if request.headers.getlist("Host") != [authority]:
            await run_in_threadpool(denied, "http-host", "local-service")
            response = JSONResponse({"detail": "Host denied."}, status_code=403)
        elif request.method not in SAFE_METHODS and request.headers.getlist("Origin") != [origin]:
            await run_in_threadpool(denied, "http-origin", "local-service")
            response = JSONResponse({"detail": "Origin denied."}, status_code=403)
        else:
            response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError):
        await run_in_threadpool(denied, "http-validation", "local-service")
        return JSONResponse({"detail": "Request is invalid."}, status_code=422)

    @app.post("/api/pair")
    def pair(body: PairBody, response: Response):
        session = redeem_pair(home, body.code)
        response.set_cookie(
            COOKIE, session, httponly=True, samesite="strict", max_age=SESSION_SECONDS,
        )
        return {"role": "owner"}

    @app.get("/api/session")
    def session(request: Request):
        principal = require(request, "read", "session")
        return {**asdict(principal), "csrf": csrf_for(request.cookies[COOKIE])}

    return app
