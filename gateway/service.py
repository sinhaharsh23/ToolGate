"""Authorize registered tool calls and manage their approval lifecycle."""
import json
from datetime import datetime, timezone
from uuid import uuid4

from gateway.identity import Identity
from gateway.policy import Decision, PolicyUnavailable
from gateway.store import DecisionStore


class Gateway:
    def __init__(self, policy, store: DecisionStore, tasks: dict, tools: dict, console=None):
        self.policy = policy
        self.store = store
        self.tasks = tasks
        self.tools = tools
        self.console = console

    def evaluate(self, identity: Identity, task_id: str, tool: str, arguments: dict):
        task = self.tasks.get(task_id)
        if not task or task["agent_id"] != identity.agent_id or task["user_id"] != identity.user_id:
            return Decision("deny", "identity.task_mismatch", "Task is not assigned to this identity."), None
        if tool not in self.tools:
            return Decision("deny", "tool.unknown", "Tool is not registered."), None
        context = {
            "agent": {"id": identity.agent_id},
            "user": {"id": identity.user_id},
            "task": {"id": task_id, "scope": task["scope"]},
            "tool": tool,
            "arguments": arguments,
            "time": {"hour_utc": datetime.now(timezone.utc).hour},
            "rate": {"count": self.store.reserve_rate(identity.agent_id, tool)},
        }
        try:
            return self.policy.evaluate(context), context
        except PolicyUnavailable:
            return Decision("deny", "system.opa_unavailable", "Policy service is unavailable."), context

    def call(self, identity: Identity, task_id: str, tool: str, arguments: dict) -> dict:
        request_id = str(uuid4())
        decision, context = self.evaluate(identity, task_id, tool, arguments)
        mode = self.console.setting("mode") if self.console else "enforce"
        record = {
            "mode": mode, "policy_version": decision.policy_version,
            "id": request_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "agent_id": identity.agent_id, "user_id": identity.user_id,
            "task_id": task_id, "tool": tool, "outcome": decision.outcome,
            "rule_id": decision.rule_id, "reason": decision.reason,
            "execution_status": "not_executed",
        }
        # The audit record must be durable before a tool can run.
        self.store.save(record, context)
        result = {"request_id": request_id, "decision": decision.outcome,
                  "rule_id": decision.rule_id, "reason": decision.reason}
        result["mode"] = mode
        # Dry-run bypasses policy decisions only. Identity, tool registration and
        # policy-service failures remain mandatory safety checks.
        if decision.outcome == "allow" or (
            mode == "dry-run" and context is not None
            and not decision.rule_id.startswith("system.")
        ):
            return self.execute(result, tool, arguments)
        if decision.outcome == "needs_approval":
            self.store.queue(request_id, arguments)
            return {**result, "status": "pending_approval",
                    "status_url": f"/requests/{request_id}"}
        return {**result, "status": "denied"}

    def execute(self, result: dict, tool: str, arguments: dict) -> dict:
        request_id = result["request_id"]
        try:
            output = self.tools[tool](arguments)
        except (ValueError, KeyError, OSError):
            self.store.update_status(request_id, "failed")
            return {**result, "status": "failed"}
        self.store.update_status(request_id, "executed")
        return {**result, "status": "executed", "output": output}

    def request_status(self, identity: Identity, request_id: str) -> dict | None:
        row = self.store.approval(request_id)
        if not row or (row["agent_id"], row["user_id"]) != (identity.agent_id, identity.user_id):
            return None
        return {"request_id": request_id, "status": row["status"],
                "expires_at": row["expires_at"], "reason": row["review_reason"]}

    def resume(self, identity: Identity, request_id: str) -> dict | None:
        # Claiming is atomic. A crash after claiming requires manual investigation
        # rather than an automatic retry of a potentially completed side effect.
        row = self.store.claim(request_id, identity.agent_id, identity.user_id)
        if not row:
            return None
        arguments = json.loads(row["arguments"])
        decision, _ = self.evaluate(identity, row["task_id"], row["tool"], arguments)
        if decision.outcome == "deny" or (
            decision.outcome == "needs_approval" and decision.rule_id != row["rule_id"]
        ):
            self.store.finish(request_id, "blocked", decision.reason)
            return {"request_id": request_id, "status": "blocked", "reason": decision.reason}
        result = {"request_id": request_id, "decision": decision.outcome,
                  "rule_id": decision.rule_id, "reason": decision.reason}
        try:
            output = self.tools[row["tool"]](arguments)
        except (ValueError, KeyError, OSError):
            self.store.finish(request_id, "failed", "Tool execution failed.")
            return {**result, "status": "failed"}
        self.store.finish(request_id, "executed", "Approved tool call completed.")
        return {**result, "status": "executed", "output": output}
