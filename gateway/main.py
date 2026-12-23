"""HTTP entry point for the ToolGate gateway."""
import json
import os
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from gateway.identity import InvalidIdentity, verify_token
from gateway.upstream import http_tool
from gateway.policy import OpaClient
from gateway.service import Gateway
from gateway.store import DecisionStore


class ToolCall(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_id: str = Field(min_length=1, max_length=128)
    tool: str = Field(min_length=1, max_length=128)
    arguments: dict = Field(max_length=32)


def create_app() -> FastAPI:
    secret = os.environ.get("TOOLGATE_SIGNING_KEY", "").encode()
    if len(secret) < 32:
        raise RuntimeError("Set TOOLGATE_SIGNING_KEY to at least 32 bytes.")
    tasks = json.loads(Path(os.environ.get("TOOLGATE_TASKS", "config/tasks.json")).read_text())
    store = DecisionStore(os.environ.get("TOOLGATE_DB", "data/toolgate.sqlite"))
    gateway = Gateway(
        OpaClient(os.environ.get("OPA_URL", "http://localhost:8181")),
        store, tasks, {"read_file": http_tool(os.environ.get(
            "FILES_TOOL_URL", "http://localhost:8001/read-file"
        ))},
    )
    app = FastAPI(title="ToolGate", version="0.1.0")

    @app.get("/health")
    def health():
        return {"status": "up"}

    @app.post("/tools/call")
    def call_tool(call: ToolCall, authorization: str = Header(default="")):
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise HTTPException(status_code=401, detail="Bearer token required.")
        try:
            identity = verify_token(token, secret)
        except InvalidIdentity as exc:
            raise HTTPException(status_code=401, detail="Invalid agent credentials.") from exc
        result = gateway.call(identity, call.task_id, call.tool, call.arguments)
        if result["status"] == "denied":
            raise HTTPException(status_code=503 if result["rule_id"] == "system.opa_unavailable" else 403,
                                detail=result)
        return result

    return app
