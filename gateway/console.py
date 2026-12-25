"""Administrator console routes and cookie-based browser sessions."""
import asyncio
import hmac
import json
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Depends, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from gateway.managed_policy import DraftError
from gateway.policy import PolicyUnavailable


class StrictBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(StrictBody):
    token: str = Field(min_length=1, max_length=512)


class Mode(StrictBody):
    mode: str


class Draft(StrictBody):
    source: str = Field(min_length=1, max_length=65536)


class Publish(Draft):
    test_id: str = Field(min_length=1, max_length=128)
    note: str = Field(min_length=1, max_length=300)


class Rollback(StrictBody):
    version: int = Field(ge=1)


def install_console(app, store, policy, admin_token):
    web = Path(__file__).parent / "web"
    app.mount("/console/assets", StaticFiles(directory=web), name="console-assets")
    attempts, lock = {}, threading.Lock()

    def valid_token(token):
        return bool(admin_token) and hmac.compare_digest(token.encode(), admin_token.encode())

    def same_origin(request):
        origin = request.headers.get("origin")
        if origin:
            parsed = urlsplit(origin)
            if (parsed.scheme, parsed.netloc) != (request.url.scheme, request.url.netloc):
                raise HTTPException(403, "Cross-origin requests are not permitted.")

    def admin_identity(request: Request, authorization: str = Header(default="")):
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() == "bearer" and valid_token(token):
            return
        session = request.cookies.get("toolgate_session", "")
        csrf = store.session_csrf(session) if session else None
        if not csrf:
            raise HTTPException(401, "Administrator sign-in required.")
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            same_origin(request)
            supplied = request.headers.get("x-csrf-token", "")
            if not hmac.compare_digest(csrf.encode(), supplied.encode()):
                raise HTTPException(403, "Refresh the console and try again.")

    @app.get("/console", include_in_schema=False)
    def console_page():
        return FileResponse(web / "index.html", headers={"Cache-Control": "no-store"})

    @app.post("/console/login")
    def login(body: Login, request: Request, response: Response):
        same_origin(request)
        ip = request.client.host if request.client else "unknown"
        with lock:
            now = time.monotonic()
            recent = [t for t in attempts.get(ip, []) if now - t < 60]
            if len(recent) >= 10:
                raise HTTPException(429, "Too many sign-in attempts. Try again in a minute.")
            if not valid_token(body.token):
                attempts[ip] = recent + [now]
                raise HTTPException(401, "Invalid administrator token.")
            attempts.pop(ip, None)
        token, csrf = store.session_create()
        response.set_cookie("toolgate_session", token, max_age=8 * 3600, httponly=True,
                            secure=request.url.scheme == "https", samesite="strict", path="/")
        response.headers["Cache-Control"] = "no-store"
        return {"csrf": csrf}

    @app.get("/console/session", dependencies=[Depends(admin_identity)])
    def session(request: Request):
        return {"csrf": store.session_csrf(request.cookies.get("toolgate_session", ""))}

    @app.post("/console/logout", dependencies=[Depends(admin_identity)])
    def logout(request: Request, response: Response):
        store.session_delete(request.cookies.get("toolgate_session", ""))
        response.delete_cookie("toolgate_session", path="/")
        return {"ok": True}

    protected = [Depends(admin_identity)]

    @app.get("/console/overview", dependencies=protected)
    def overview():
        return {**store.stats(), "mode": store.setting("mode"),
                "active_version": store.active()["version"], "opa": policy.health(),
                "pending": len(store.store.pending())}

    @app.get("/console/decisions", dependencies=protected)
    def decisions(q: str = "", agent_id: str = "", tool: str = "", outcome: str = "",
                  mode: str = "", before: int | None = None, limit: int = 100):
        return {"decisions": store.decisions(
            {"q": q[:128], "agent_id": agent_id[:128], "tool": tool[:128],
             "outcome": outcome[:32], "mode": mode[:32]}, limit, before
        )}

    @app.get("/console/events", dependencies=protected)
    async def events(request: Request, after: int = 0):
        try:
            cursor = max(after, int(request.headers.get("last-event-id", "0")))
        except ValueError:
            raise HTTPException(400, "Invalid event cursor.")

        async def stream():
            nonlocal cursor
            while not await request.is_disconnected():
                cookie = request.cookies.get("toolgate_session")
                if cookie and not store.session_csrf(cookie):
                    break
                for row in store.after(cursor):
                    cursor = row["cursor"]
                    yield f"id: {cursor}\ndata: {json.dumps(row)}\n\n"
                yield ": heartbeat\n\n"
                await asyncio.sleep(1)

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.post("/console/mode", dependencies=protected)
    def set_mode(body: Mode):
        try:
            store.set_mode(body.mode)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"mode": body.mode}

    @app.get("/console/policies", dependencies=protected)
    def policies():
        return {"active": store.active(), "versions": store.versions()}

    def policy_error(exc):
        return HTTPException(503 if isinstance(exc, PolicyUnavailable) else 400, str(exc))

    @app.post("/console/policies/test", dependencies=protected)
    def test_policy(body: Draft):
        try:
            return policy.compare(body.source)
        except (DraftError, PolicyUnavailable) as exc:
            raise policy_error(exc) from exc

    @app.post("/console/policies/publish", dependencies=protected)
    def publish(body: Publish):
        try:
            version = policy.publish(body.source, body.test_id, body.note)
        except (DraftError, PolicyUnavailable) as exc:
            raise policy_error(exc) from exc
        return {"version": version}

    @app.post("/console/policies/rollback", dependencies=protected)
    def rollback(body: Rollback):
        try:
            version = policy.rollback(body.version)
        except (DraftError, PolicyUnavailable) as exc:
            raise policy_error(exc) from exc
        return {"version": version}

    return admin_identity
