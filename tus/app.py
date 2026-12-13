"""The loopback-only local service."""

import re
from contextlib import asynccontextmanager, closing, contextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from .access import COOKIE, LIVE_ID, SAFE_METHODS, SESSION_SECONDS, access_db, check, csrf_for, enroll, redeem_pair, require, scope_for
from .attempts import agents, download, upload
from .commands import detail, receipt, submit, summaries
from .directory import directory
from .management import overview
from .devices import confirm, inventory, session_view
from .db import connect, home_lock, migrate, record_audit
from .evidence import PREVIEW_TYPES, commission_detail, read_preview


HOST = "127.0.0.1"
PORT = 8765


class PairBody(BaseModel):
    code: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")


def _preview_response(content: bytes, media_type: str, byte_range: str | None) -> Response:
    headers = {"X-Content-Type-Options": "nosniff"}
    if media_type == "text/plain":
        return Response(content, media_type=media_type, headers=headers)
    headers["Accept-Ranges"] = "bytes"
    if byte_range is None:
        return Response(content, media_type=media_type, headers=headers)
    size = len(content)
    match = re.fullmatch(r"bytes=([0-9]{0,20})-([0-9]{0,20})", byte_range)
    if match and size and any(match.groups()):
        first, last = match.groups()
        if first:
            start = int(first)
            end = min(int(last), size - 1) if last else size - 1
        else:
            start = max(0, size - int(last))
            end = size - 1
        if start <= end:
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"
            return Response(content[start:end + 1], status_code=206, media_type=media_type, headers=headers)
    headers["Content-Range"] = f"bytes */{size}"
    return Response(status_code=416, headers=headers)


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

    def denied(action: str, target: str, principal=None) -> None:
        with access_db(home) as db:
            record_audit(db, action, target, "denied", actor=principal.actor if principal else None,
                         device=principal.device if principal else None)

    @contextmanager
    def audited_read(principal, target, action="read"):
        try:
            with access_db(home) as db:
                yield db
        except HTTPException as exc:
            # Close any read transaction before writing a separate denial.
            if exc.status_code in (401, 403) or action == "receipt.lookup":
                denied(action, target, principal)
            raise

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
        status = 403 if request.url.path == "/api/pair" else 422
        return JSONResponse({"detail": "Request is invalid."}, status_code=status)

    web = Path(__file__).with_name("web")

    @app.get("/")
    def index():
        return FileResponse(web / "index.html", headers={
            "Content-Security-Policy": (
                "default-src 'self'; media-src blob:; object-src 'none'; base-uri 'none'; "
                "frame-ancestors 'none'; form-action 'none'"
            ),
            "Referrer-Policy": "no-referrer",
        })

    @app.get("/{module}.js")
    def script(module: str):
        if module not in {"main", "work", "agents", "operator", "management", "impact"}:
            raise HTTPException(404, "Unknown module.")
        return FileResponse(web / f"{module}.js", media_type="text/javascript")

    @app.get("/desk.css")
    def stylesheet():
        return FileResponse(web / "desk.css", media_type="text/css")

    @app.post("/api/pair")
    def pair(body: PairBody, response: Response):
        session, proof, role = redeem_pair(home, body.code)
        response.set_cookie(
            COOKIE, session, httponly=True, samesite="strict", max_age=SESSION_SECONDS,
        )
        return {"role": role, "proof": proof}

    @app.get("/api/session")
    def session(request: Request):
        principal = require(request, "read", "session")
        with audited_read(principal, "session") as db:
            return {**session_view(db, principal), "csrf": csrf_for(request.cookies[COOKIE])}

    @app.get("/api/management")
    def management(request: Request):
        principal = require(request, "management", "management")
        with audited_read(principal, "management", "management") as db:
            db.execute("BEGIN")
            return overview(db, principal)

    @app.get("/api/devices")
    def devices(request: Request):
        principal = require(request, "enroll", "device")
        with audited_read(principal, "device", "enroll") as db:
            db.execute("BEGIN")
            return inventory(db, principal)

    @app.post("/api/confirm")
    def confirmation(request: Request, body: dict):
        principal = require(request, "read", "commands")
        return confirm(home, principal, body)

    @app.post("/api/enroll")
    def enroll_device(request: Request, body: dict):
        principal = require(request, "enroll", "device")
        return {"code": enroll(home, principal, body)}

    @app.post("/api/commands")
    def command(request: Request, body: dict):
        principal = require(request, "read", "commands")
        return submit(home, principal, body)

    @app.get("/api/receipts/{request_id}")
    def read_receipt(request: Request, request_id: str):
        principal = require(request, "read", "receipt")
        with audited_read(principal, "receipt", "receipt.lookup") as db:
            return receipt(db, principal, request_id)

    @app.get("/api/agents")
    def read_agents(request: Request, commission: str | None = None):
        if commission is not None and not LIVE_ID.fullmatch(commission):
            raise HTTPException(422, "Invalid commission.")
        principal = require(request, "read", commission or "desk")
        with audited_read(principal, commission or "desk") as db:
            return agents(db, principal, commission)

    @app.post("/api/commissions/{commission_id}/evidence")
    async def store_file(request: Request, commission_id: str, attempt: str, name: str):
        target = commission_id if LIVE_ID.fullmatch(commission_id) else "unknown-commission"
        principal = await run_in_threadpool(require, request, "evidence.upload", target)
        content = await request.body()
        try:
            return await run_in_threadpool(upload, home, principal, target, attempt, name, content)
        except HTTPException:
            await run_in_threadpool(denied, "evidence.store", target, principal)
            raise

    @app.get("/api/commissions/{commission_id}/evidence/{key}")
    def read_file(request: Request, commission_id: str, key: str):
        if not LIVE_ID.fullmatch(commission_id):
            raise HTTPException(404, "Commission unavailable.")
        principal = require(request, "read", commission_id)
        with audited_read(principal, commission_id) as db:
            content = download(db, principal, commission_id, key)
        return Response(content, media_type="application/octet-stream",
                        headers={"X-Content-Type-Options": "nosniff", "Content-Disposition": "attachment"})

    @app.get("/api/directory")
    def roster(request: Request):
        principal = require(request, "read", "directory")
        with audited_read(principal, "directory") as db:
            db.execute("BEGIN")
            check(db, principal, "read", "directory")
            return directory(db)

    @app.get("/api/desk")
    def desk(request: Request):
        principal = require(request, "read", "desk")
        with audited_read(principal, "desk") as db:
            db.execute("BEGIN")
            rows = summaries(db, principal)
            restricted = scope_for(db, principal) is not None
            backup_time = db.execute("SELECT last_verified_backup FROM recovery_state").fetchone()[0]
        if restricted:
            return {"commissions": rows}
        record = commission_detail(home)
        rows.insert(0, {field: record[field] for field in ("id", "title", "status", "version")})
        return {"commissions": rows, "last_verified_backup": backup_time,
                "discovery": {"kdspy": "observed", "query": "unverified"}}

    @app.get("/api/commissions/{commission_id}")
    def commission(request: Request, commission_id: str):
        known = commission_id == "CL01" or LIVE_ID.fullmatch(commission_id)
        principal = require(request, "read", commission_id if known else "unknown-commission")
        if not known:
            raise HTTPException(404, "Commission not found.")
        if commission_id == "CL01":
            return commission_detail(home)
        with audited_read(principal, commission_id) as db:
            return detail(db, principal, commission_id)

    @app.get("/api/evidence/{asset_id}")
    def evidence(request: Request, asset_id: str):
        principal = require(request, "read", "evidence-preview")
        media_type = PREVIEW_TYPES.get(asset_id)
        if media_type is None:
            raise HTTPException(404, "Evidence preview not found.")
        status, content = read_preview(home, asset_id)
        if status == "changed":
            raise HTTPException(409, "Evidence differs from the verified original.")
        if status != "verified":
            raise HTTPException(404, "Evidence preview is unavailable.")
        with audited_read(principal, "evidence-preview") as db:
            check(db, principal, "read", "evidence-preview")
        return _preview_response(content, media_type, request.headers.get("Range"))

    return app
