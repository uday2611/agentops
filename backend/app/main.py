import asyncio
import logging
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from time import monotonic, time

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.cors import CORSMiddleware

from . import analytics, api, auth_api, demo, reports
from .core import Session, redis_client, settings
from .models import Execution
from .security import access_workspace, session_from_access
from .starters import backfill_starters
from .worker import configure_telemetry, work

logging.basicConfig(level=logging.INFO, format="%(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(_):
    configure_telemetry()
    with Session.begin() as db:
        backfill_starters(db)
    worker = asyncio.create_task(work(1)) if settings.inline_worker else None
    try:
        yield
    finally:
        if worker:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)


app = FastAPI(title="AgentOps", version="1.0.0", lifespan=lifespan)
origins = [value.strip() for value in settings.cors_origins.split(",") if value.strip()]
for router in (auth_api.router, api.router, analytics.router, reports.router, demo.router):
    app.include_router(router, prefix="/api/v1")


def error(status, message, details=None):
    return JSONResponse({"error": {"message": message, "details": details}}, status_code=status)


@app.exception_handler(StarletteHTTPException)
async def http_error(_, exception):
    return error(exception.status_code, exception.detail)


@app.exception_handler(RequestValidationError)
async def invalid_request(_, exception):
    return error(422, "Request validation failed", [{"field": list(item["loc"]), "type": item["type"]}
                                                    for item in exception.errors()])


@app.exception_handler(Exception)
async def unhandled(_, exception):
    logging.getLogger("agentops").error("Unhandled request error: %s", type(exception).__name__)
    return error(500, "The request could not be completed")


local_limits = defaultdict(deque)


def limited(identity, group, limit):
    client = redis_client()
    if client:
        try:
            key = f"agentops:limit:{group}:{identity}:{int(time() // 60)}"
            with client.pipeline() as queue:
                count, _ = queue.incr(key).expire(key, 65).execute()
            return count > limit
        except Exception:
            pass
    stamp = monotonic()
    if len(local_limits) > 2048:
        stale = [key for key, values in local_limits.items() if not values or values[-1] < stamp - 60]
        for key in stale:
            del local_limits[key]
        if len(local_limits) > 4096:
            return True
    values = local_limits[(group, identity)]
    while values and values[0] < stamp - 60:
        values.popleft()
    if len(values) >= limit:
        return True
    values.append(stamp)
    return False


@app.middleware("http")
async def protect_request(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/v1"):
        is_auth = path in {"/api/v1/auth/login", "/api/v1/auth/register"}
        identity = request.client.host if request.client else "unknown"
        if await asyncio.to_thread(limited, identity, "auth" if is_auth else "api", 15 if is_auth else 600):
            return error(429, "Too many requests. Try again shortly.")
        if request.method in {"POST", "PUT", "PATCH"}:
            maximum = 2_100_000
            length = request.headers.get("content-length")
            if length and (not length.isdecimal() or len(length) > 10 or int(length) > maximum):
                return error(413, "Request exceeds the size limit")
            data = bytearray()
            async for part in request.stream():
                if len(data) + len(part) > maximum:
                    return error(413, "Request exceeds the size limit")
                data.extend(part)
            request._body = bytes(data)
    response = await call_next(request)
    if path.startswith("/api/v1"):
        response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=True,
                   allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
                   allow_headers=["authorization", "content-type", "x-workspace-id"])


@app.get("/healthz")
def health():
    from sqlalchemy import text
    with Session() as db:
        db.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.websocket("/api/v1/ws/executions/{id}")
async def execution_socket(socket: WebSocket, id: str):
    origin = socket.headers.get("origin")
    scheme = "https" if socket.url.scheme == "wss" else "http"
    if origin and origin not in origins and origin != f"{scheme}://{socket.url.netloc}":
        await socket.close(code=1008)
        return
    await socket.accept()
    subscriber = redis_connection = None
    try:
        data = await asyncio.wait_for(socket.receive_json(), timeout=5)
        if not isinstance(data, dict) or not isinstance(data.get("token"), str) or not isinstance(data.get("workspace_id"), str):
            await socket.close(code=1008)
            return
        workspace_id = data["workspace_id"]
        token = data["token"]
        if settings.redis_url:
            from redis.asyncio import Redis
            redis_connection = Redis.from_url(settings.redis_url, socket_connect_timeout=1, socket_timeout=2)
            subscriber = redis_connection.pubsub()
            try:
                await subscriber.subscribe(f"agentops:{workspace_id}")
            except Exception:
                await subscriber.aclose()
                subscriber = None
        previous = None
        while True:
            with Session() as db:
                user = session_from_access(db, token)
                access_workspace(db, user, workspace_id)
                row = db.get(Execution, id)
                if not row or row.workspace_id != workspace_id:
                    raise HTTPException(404)
                snapshot = api.trace_payload(db, row)
                from fastapi.encoders import jsonable_encoder
                payload = jsonable_encoder(snapshot)
            if payload != previous:
                await socket.send_json(payload)
                previous = payload
            if payload["status"] in {"COMPLETED", "FAILED", "CANCELLED", "TIMED_OUT"}:
                await socket.close()
                return
            if subscriber is not None:
                try:
                    await subscriber.get_message(ignore_subscribe_messages=True, timeout=1)
                except Exception:
                    await subscriber.aclose()
                    subscriber = None
            else:
                try:
                    await asyncio.wait_for(socket.receive_text(), timeout=0.7)
                except TimeoutError:
                    pass
    except (HTTPException, TimeoutError, ValueError):
        await socket.close(code=1008)
    except WebSocketDisconnect:
        pass
    finally:
        if subscriber is not None:
            await subscriber.aclose()
        if redis_connection is not None:
            await redis_connection.aclose()
