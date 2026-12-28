"""Manage the live OPA policy and evaluate drafts in a separate process."""
import json
import re
import subprocess
import tempfile
import time
import threading
from dataclasses import replace
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

from gateway.console_store import ConsoleStore
from gateway.policy import OpaClient, PolicyUnavailable


class DraftError(ValueError):
    pass


class ManagedPolicy:
    """Single gateway instance owns the private OPA server."""
    def __init__(self, url: str, store: ConsoleStore, limits: dict):
        self.url = url.rstrip("/")
        self.store = store
        self.limits = limits
        self.client = OpaClient(url)
        self.lock = threading.RLock()

    def api(self, method, path, body=None, content_type="application/json"):
        request = Request(self.url + path, data=body, method=method,
                          headers={"Content-Type": content_type})
        try:
            with urlopen(request, timeout=4) as response:
                raw = response.read()
                return json.loads(raw) if raw else {}
        except (URLError, OSError, ValueError) as exc:
            raise PolicyUnavailable("OPA management service is unavailable.") from exc

    def install(self, source):
        self.api("PUT", "/v1/data/limits", json.dumps(self.limits).encode())
        self.api("PUT", "/v1/policies/toolgate", source.encode(), "text/plain")

    def ensure(self, active):
        try:
            result = self.api("GET", "/v1/policies/toolgate")
            try:
                raw = result["result"]["raw"]
                if not isinstance(raw, str):
                    raise TypeError("Invalid policy source")
            except (KeyError, TypeError) as exc:
                raise PolicyUnavailable("OPA returned an invalid policy response.") from exc
        except PolicyUnavailable as exc:
            cause = exc.__cause__
            if not isinstance(cause, HTTPError) or cause.code != 404:
                raise
            raw = None
        if raw != active["source"]:
            self.install(active["source"])

    def evaluate(self, context):
        with self.lock:
            active = self.store.active()
            self.ensure(active)
            decision = self.client.evaluate(context)
            return replace(decision, policy_version=str(active["version"]))

    def health(self):
        try:
            self.api("GET", "/health")
            return "up"
        except PolicyUnavailable:
            return "down"

    def compare(self, source):
        with self.lock:
            active = self.store.active()
            cases = self.store.recorded_contexts()
            if not cases:
                raise DraftError("Record at least one tool call before testing a policy.")
            current = self.evaluate_sources(active["source"], cases)
            proposed = self.evaluate_sources(source, cases)
            changes = []
            for case, old, new in zip(cases, current, proposed, strict=True):
                if (old["outcome"], old["rule_id"]) != (new["outcome"], new["rule_id"]):
                    changes.append({"id": case["id"], "current": old, "proposed": new})
            result = {"tested": len(cases), "changes": changes, "base_version": active["version"]}
            test_id = str(uuid4())
            self.store.save_test(test_id, source, active["version"], result)
            return {**result, "test_id": test_id}

    def evaluate_sources(self, source, cases):
        if len(source.encode()) > 65536 or not re.search(
            r"(?m)^package toolgate\.authz\s*$", source
        ) or len(re.findall(r"(?m)^\s*package\s+", source)) != 1:
            raise DraftError("Use one package named toolgate.authz, under 64 KB.")
        with tempfile.TemporaryDirectory(prefix="toolgate-policy-") as folder:
            root = Path(folder)
            policy = root / "policy.rego"
            limits = root / "data.json"
            capabilities = root / "capabilities.json"
            policy.write_text(source)
            limits.write_text(json.dumps({"limits": self.limits}))
            try:
                raw = subprocess.run(["opa", "capabilities", "--current"], capture_output=True,
                                     text=True, timeout=5, check=True).stdout
                caps = json.loads(raw)
                blocked = {"http.send", "net.lookup_ip_addr", "opa.runtime", "time.now_ns",
                           "rand.intn", "uuid.rfc4122", "rego.parse_module", "rego.compile"}
                caps["builtins"] = [b for b in caps["builtins"] if b["name"] not in blocked]
                caps["allow_net"] = []
                capabilities.write_text(json.dumps(caps))
                check = subprocess.run(
                    ["opa", "check", "--strict", "--capabilities", str(capabilities), str(policy)],
                    capture_output=True, text=True, timeout=5,
                )
                if check.returncode:
                    raise DraftError(check.stderr[:1500] or check.stdout[:1500] or "Invalid policy.")
                # Evaluate each recorded input independently. This keeps the
                # replacement input identical to a normal gateway request.
                decisions = []
                deadline = time.monotonic() + 30
                for case in cases:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise DraftError("Policy evaluation exceeded its time limit.")
                    result = subprocess.run(
                        ["opa", "eval", "--format=json", "--capabilities", str(capabilities),
                         "--data", str(policy), "--data", str(limits), "--stdin-input",
                         "data.toolgate.authz.decision"],
                        input=json.dumps(case["context"]), capture_output=True, text=True,
                        timeout=min(5, remaining),
                    )
                    if result.returncode:
                        raise DraftError(result.stderr[:1500] or result.stdout[:1500] or "Evaluation failed.")
                    decisions.append(json.loads(result.stdout)["result"][0]["expressions"][0]["value"])
                if any(d.get("outcome") not in ("allow", "deny", "needs_approval")
                       or not isinstance(d.get("rule_id"), str)
                       or not isinstance(d.get("reason"), str) for d in decisions):
                    raise DraftError("Every decision must contain a valid outcome, rule_id and reason.")
                return decisions
            except FileNotFoundError as exc:
                raise DraftError("OPA CLI is required for policy testing.") from exc
            except subprocess.TimeoutExpired as exc:
                raise DraftError("Policy evaluation exceeded its time limit.") from exc
            except (KeyError, IndexError, TypeError, json.JSONDecodeError, subprocess.CalledProcessError) as exc:
                raise DraftError("Policy did not return a valid decision for every recorded call.") from exc

    def publish(self, source, test_id, note):
        with self.lock:
            active = self.store.active()
            if not self.store.valid_test(test_id, source, active["version"]):
                raise DraftError("Test this exact draft against the active version before publishing.")
            self.evaluate_sources(source, self.store.recorded_contexts())
            self.install(source)
            try:
                return self.store.save_version(source, note)
            except Exception:
                self.install(active["source"])
                raise

    def rollback(self, version):
        with self.lock:
            versions = {v["version"]: v for v in self.store.versions()}
            if version not in versions:
                raise DraftError("Policy version was not found.")
            source = versions[version]["source"]
            self.evaluate_sources(source, self.store.recorded_contexts())
            active = self.store.active()
            self.install(source)
            try:
                return self.store.save_version(source, f"Rollback to version {version}")
            except Exception:
                self.install(active["source"])
                raise
