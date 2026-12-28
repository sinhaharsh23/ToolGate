"""Client for the OPA decision endpoint. Errors always block execution."""
import json
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


@dataclass(frozen=True)
class Decision:
    outcome: str
    rule_id: str
    reason: str
    policy_version: str = "1"


class PolicyUnavailable(RuntimeError):
    pass


class OpaClient:
    def __init__(self, base_url: str, timeout: float = 3.0):
        self.url = base_url.rstrip("/") + "/v1/data/toolgate/authz/decision"
        self.timeout = timeout

    def evaluate(self, context: dict) -> Decision:
        request = Request(
            self.url,
            data=json.dumps({"input": context}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                result = json.load(response)["result"]
            if (result["outcome"] not in {"allow", "deny", "needs_approval"}
                    or not isinstance(result["rule_id"], str) or not result["rule_id"]
                    or not isinstance(result["reason"], str) or not result["reason"]):
                raise ValueError("Invalid decision")
            return Decision(result["outcome"], result["rule_id"], result["reason"])
        except (HTTPError, URLError, TimeoutError, OSError, ValueError, KeyError, TypeError) as exc:
            raise PolicyUnavailable("OPA could not return a valid decision.") from exc
