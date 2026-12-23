"""Forward approved calls to fixed, administrator-configured tool endpoints."""
import json
from urllib.error import URLError
from urllib.request import Request, urlopen


def http_tool(url: str):
    def execute(arguments: dict) -> dict:
        request = Request(
            url,
            data=json.dumps(arguments).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=5) as response:
                return json.load(response)
        except (URLError, TimeoutError, ValueError) as exc:
            raise OSError("The tool service could not complete the request.") from exc

    return execute
