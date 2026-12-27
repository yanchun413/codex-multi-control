"""Company-only loopback FastAPI. The agent initiates the outbound TLS connection."""

import base64
import json
import secrets
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from server import MAX_BODY, ROOT, STATIC, Runtime, valid_operation
from security import SESSION_SECONDS


def create_app(config=None, directory=ROOT, operations=None):
    cfg = config or json.loads((directory / ".config.json").read_text("utf-8-sig"))
    if (
        cfg["mode"] != "agent"
        or not cfg.get("companyDevice")
        or cfg["companyDevice"] != cfg["deviceId"]
    ):
        raise ValueError("仅限已绑定的公司电脑")
    runtime = Runtime({**cfg, "localAddresses": ["127.0.0.1"]}, directory, operations)
    auth = runtime.auth

    @asynccontextmanager
    async def lifespan(_):
        runtime.start_maintenance()
        if operations is None:
            runtime.operations.start_queue(runtime.maintenance_stop)
        if runtime.connector:
            runtime.connector.start()
        try:
            yield
        finally:
            runtime.maintenance_stop.set()
            if runtime.connector:
                runtime.connector.stop.set()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.middleware("http")
    async def headers(request, call_next):
        response = await call_next(request)
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
            }
        )
        return response

    def error(message, status):
        return JSONResponse({"error": message}, status)

    @app.api_route("/{path:path}", methods=["GET", "POST"])
    async def handle(request: Request, path: str):
        path = "/" + path
        method = request.method
        cookie = request.headers.get("cookie")
        body = None
        if method == "GET":
            if path == "/api/health":
                return {
                    "app": "codex-multi-control",
                    "version": "2.0.0",
                    "mode": "agent",
                    "cloudConnected": bool(runtime.connector and runtime.connector.status == "云端已连接"),
                }
            if path in STATIC:
                name, mime = STATIC["/manage/" if path == "/" else path]
                return FileResponse(ROOT / "web" / name, media_type=mime)
        else:
            if request.headers.get("origin") != "http://" + request.headers["host"]:
                return error("请从本机页面访问", 403)
            try:
                if (
                    not 0 < int(request.headers.get("content-length", 0)) <= MAX_BODY
                    or "transfer-encoding" in request.headers
                ):
                    return error("请求超过大小限制", 413)
                body = await request.json()
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                return error("请求格式错误", 400)
            if path == "/api/login":
                if not await run_in_threadpool(
                    auth.verify,
                    body.get("username"),
                    body.get("password"),
                    request.client.host,
                ):
                    return error("账号或密码错误", 401)
                token, _ = auth.login()
                response = JSONResponse({"ok": True})
                response.set_cookie(
                    "codex_control",
                    token,
                    httponly=True,
                    samesite="strict",
                    max_age=SESSION_SECONDS,
                )
                return response
        session = auth.session(cookie)
        if not session:
            return error("请先登录", 401)
        if method == "POST":
            if not secrets.compare_digest(
                request.headers.get("x-observer-token", ""), session["token"]
            ):
                return error("请重新登录", 403)
            if path == "/api/logout":
                auth.logout(cookie)
                response = JSONResponse({"ok": True})
                response.delete_cookie("codex_control")
                return response
        elif path == "/api/session":
            return {
                "username": cfg["account"]["username"],
                "token": session["token"],
                "mode": "agent",
            }
        elif path == "/api/devices":
            return {
                "devices": [{"id": cfg["deviceId"], "name": "公司电脑", "online": True}]
            }
        url = path + ("?" + request.url.query if request.url.query else "")
        if request.query_params.get("device", cfg["deviceId"]) != cfg[
            "deviceId"
        ] or not valid_operation(method, url):
            return error("接口不存在", 404)
        result = await run_in_threadpool(runtime.operations.execute, method, url, body)
        if "binary" in result:
            return Response(
                base64.b64decode(result["binary"]),
                result["status"],
                media_type=result["mime"],
            )
        return JSONResponse(result["data"], result["status"])

    return app


if __name__ == "__main__":
    config = json.loads((ROOT / ".config.json").read_text("utf-8-sig"))
    uvicorn.run(
        create_app(config),
        host="127.0.0.1",
        port=config["port"],
        proxy_headers=False,
        access_log=False,
    )
