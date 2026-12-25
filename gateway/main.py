"""HTTP and JSON-RPC entry points for ToolGate."""
import json
import os
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from gateway.identity import Identity, InvalidIdentity, verify_token
from gateway.console_store import ConsoleStore
from gateway.managed_policy import ManagedPolicy
from gateway.console import install_console
from gateway.service import Gateway
from gateway.store import DecisionStore
from gateway.upstream import http_tool


class ToolCall(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_id: str = Field(min_length=1, max_length=128)
    tool: str = Field(min_length=1, max_length=128)
    arguments: dict = Field(max_length=32)


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approved: bool
    reason: str = Field(min_length=1, max_length=500)


class RpcCall(BaseModel):
    model_config = ConfigDict(extra="forbid")
    jsonrpc: str
    id: str | int
    method: str
    params: dict


def create_app() -> FastAPI:
    secret = os.environ.get("TOOLGATE_SIGNING_KEY", "").encode()
    if len(secret) < 32:
        raise RuntimeError("Set TOOLGATE_SIGNING_KEY to at least 32 bytes.")
    admin_token = os.environ.get("TOOLGATE_ADMIN_TOKEN", "")
    tasks = json.loads(Path(os.environ.get("TOOLGATE_TASKS", "config/tasks.json")).read_text())
    store = DecisionStore(os.environ.get("TOOLGATE_DB", "data/toolgate.sqlite"))
    initial_policy = Path(os.environ.get("TOOLGATE_POLICY_FILE", "policies/authz.rego")).read_text()
    limits = json.loads(Path(os.environ.get("TOOLGATE_LIMITS_FILE", "policies/data.json")).read_text())["limits"]
    console = ConsoleStore(store, initial_policy)
    policy = ManagedPolicy(os.environ.get("OPA_URL", "http://localhost:8181"), console, limits)
    tools = {
        "read_file": http_tool(os.environ.get("FILES_TOOL_URL", "http://localhost:8001/read-file")),
        "send_email": http_tool(os.environ.get("EMAIL_TOOL_URL", "http://localhost:8002/send-email")),
        "read_invoice": http_tool(os.environ.get("INVOICE_READ_URL", "http://localhost:8003/read-invoice")),
        "issue_invoice": http_tool(os.environ.get("INVOICE_ISSUE_URL", "http://localhost:8003/issue-invoice")),
    }
    gateway = Gateway(policy, store, tasks, tools, console)
    app = FastAPI(title="ToolGate", version="0.2.0")

    def agent_identity(authorization: str = Header(default="")) -> Identity:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise HTTPException(status_code=401, detail="Bearer token required.")
        try:
            return verify_token(token, secret)
        except InvalidIdentity as exc:
            raise HTTPException(status_code=401, detail="Invalid agent credentials.") from exc

    admin_identity = install_console(app, console, policy, admin_token)

    @app.get("/health")
    def health():
        return {"status": "up", "opa": policy.health()}

    @app.post("/tools/call")
    def call_tool(call: ToolCall, identity: Identity = Depends(agent_identity)):
        result = gateway.call(identity, call.task_id, call.tool, call.arguments)
        if result["status"] == "denied":
            raise HTTPException(status_code=503 if result["rule_id"] == "system.opa_unavailable" else 403,
                                detail=result)
        return result

    @app.post("/rpc")
    def rpc(call: RpcCall, identity: Identity = Depends(agent_identity),
            x_task_id: str = Header(default="")):
        def error(code, message):
            return {"jsonrpc": "2.0", "id": call.id, "error": {"code": code, "message": message}}

        if call.jsonrpc != "2.0":
            return error(-32600, "Invalid JSON-RPC version.")
        if call.method != "tools/call":
            return error(-32601, "Method not found.")
        try:
            request = ToolCall(task_id=x_task_id, tool=call.params["name"],
                               arguments=call.params["arguments"])
        except (KeyError, ValidationError):
            return error(-32602, "Invalid tool parameters or task header.")
        result = gateway.call(identity, request.task_id, request.tool, request.arguments)
        return {"jsonrpc": "2.0", "id": call.id, "result": result}

    @app.get("/requests/{request_id}")
    def request_status(request_id: str, identity: Identity = Depends(agent_identity)):
        result = gateway.request_status(identity, request_id)
        if result is None:
            raise HTTPException(status_code=404, detail="Request not found.")
        return result

    @app.post("/requests/{request_id}/execute")
    def resume(request_id: str, identity: Identity = Depends(agent_identity)):
        result = gateway.resume(identity, request_id)
        if result is None:
            raise HTTPException(status_code=409, detail="Request is unavailable for execution.")
        return result

    @app.get("/admin/approvals", dependencies=[Depends(admin_identity)])
    def pending_approvals():
        return {"approvals": store.pending()}

    @app.post("/admin/approvals/{request_id}", dependencies=[Depends(admin_identity)])
    def review(request_id: str, review: Review):
        if not store.review(request_id, review.approved, review.reason):
            raise HTTPException(status_code=409, detail="Request is no longer pending.")
        return {"request_id": request_id, "status": "approved" if review.approved else "rejected"}

    return app
