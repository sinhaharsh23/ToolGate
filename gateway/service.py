"""Authorize a registered tool call before invoking its handler."""
from datetime import datetime, timezone
from uuid import uuid4

from gateway.identity import Identity
from gateway.policy import Decision, PolicyUnavailable
from gateway.store import DecisionStore


class Gateway:
    def __init__(self, policy, store: DecisionStore, tasks: dict, tools: dict):
        self.policy = policy
        self.store = store
        self.tasks = tasks
        self.tools = tools

    def call(self, identity: Identity, task_id: str, tool: str, arguments: dict) -> dict:
        request_id = str(uuid4())
        task = self.tasks.get(task_id)
        if not task or task["agent_id"] != identity.agent_id or task["user_id"] != identity.user_id:
            decision = Decision("deny", "identity.task_mismatch", "Task is not assigned to this identity.")
        elif tool not in self.tools:
            decision = Decision("deny", "tool.unknown", "Tool is not registered.")
        else:
            context = {
                "agent": {"id": identity.agent_id},
                "user": {"id": identity.user_id},
                "task": {"id": task_id, "scope": task["scope"]},
                "tool": tool,
                "arguments": arguments,
                "time": {"hour_utc": datetime.now(timezone.utc).hour},
            }
            try:
                decision = self.policy.evaluate(context)
            except PolicyUnavailable:
                decision = Decision("deny", "system.opa_unavailable", "Policy service is unavailable.")

        record = {
            "id": request_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "agent_id": identity.agent_id,
            "user_id": identity.user_id,
            "task_id": task_id,
            "tool": tool,
            "outcome": decision.outcome,
            "rule_id": decision.rule_id,
            "reason": decision.reason,
            "execution_status": "not_executed",
        }
        # If the initial audit write fails, the tool must not run.
        self.store.save(record)
        result = {"request_id": request_id, "decision": decision.outcome,
                  "rule_id": decision.rule_id, "reason": decision.reason}
        if decision.outcome == "allow":
            try:
                output = self.tools[tool](arguments)
            except (ValueError, KeyError, OSError):
                self.store.update_status(request_id, "failed")
                return {**result, "status": "failed"}
            self.store.update_status(request_id, "executed")
            return {**result, "status": "executed", "output": output}
        if decision.outcome == "needs_approval":
            # Day 2 adds the persistent approval queue and execution lifecycle.
            return {**result, "status": "pending_approval"}
        return {**result, "status": "denied"}
