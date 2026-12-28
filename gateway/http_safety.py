"""Bound request bodies and avoid echoing sensitive validation inputs."""
from starlette.responses import JSONResponse


class RequestLimit:
    def __init__(self, app, max_bytes=128 * 1024):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in ("POST", "PUT", "PATCH"):
            await self.app(scope, receive, send)
            return
        chunks = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(chunks) + len(chunk) > self.max_bytes:
                response = JSONResponse({"detail": "Request body exceeds 128 KB."}, status_code=413)
                await response(scope, receive, send)
                return
            chunks.extend(chunk)
            if not message.get("more_body", False):
                break

        async def replay():
            return {"type": "http.request", "body": bytes(chunks), "more_body": False}

        await self.app(scope, replay, send)
