"""Single-container supervisor for the separate hosted evaluation deployment."""
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen


def serve_mock(name):
    from http.server import ThreadingHTTPServer

    if name == "files":
        from gateway.mock_server import FileHandler
        port, handler = 8001, FileHandler
    else:
        from gateway.tool_server import ToolHandler, send_email, read_invoice, issue_invoice
        if name == "email":
            port, routes = 8002, {"/send-email": send_email}
        elif name == "invoices":
            port, routes = 8003, {"/read-invoice": read_invoice, "/issue-invoice": issue_invoice}
        else:
            raise ValueError("Unknown mock service.")
        handler = type("HostedToolHandler", (ToolHandler,), {"routes": routes})
    ThreadingHTTPServer(("127.0.0.1", port), handler).serve_forever()


def wait_for_health(url, children):
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        if any(child.poll() is not None for child in children):
            raise RuntimeError("A required service stopped during startup.")
        try:
            with urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(0.5)
    raise RuntimeError(f"Health check timed out: {url}")


def main():
    for key in ("TOOLGATE_ADMIN_TOKEN", "TOOLGATE_SIGNING_KEY"):
        if len(os.environ.get(key, "").encode()) < 32:
            raise RuntimeError(f"Configure {key} in the host's secret environment.")
    if os.environ["TOOLGATE_ADMIN_TOKEN"] == os.environ["TOOLGATE_SIGNING_KEY"]:
        raise RuntimeError("Use distinct credentials.")
    port = int(os.environ.get("PORT", "10000"))
    if port in (8001, 8002, 8003, 8181):
        raise RuntimeError("The public port conflicts with an internal service.")
    os.environ["TOOLGATE_DB"] = "/app/data/hosted.sqlite"
    os.environ["OPA_URL"] = "http://127.0.0.1:8181"
    for key, endpoint in {
        "FILES_TOOL_URL": "http://127.0.0.1:8001/read-file",
        "EMAIL_TOOL_URL": "http://127.0.0.1:8002/send-email",
        "INVOICE_READ_URL": "http://127.0.0.1:8003/read-invoice",
        "INVOICE_ISSUE_URL": "http://127.0.0.1:8003/issue-invoice",
    }.items():
        os.environ[key] = endpoint
    os.environ["TOOLGATE_DEMO_BASE_URL"] = f"http://127.0.0.1:{port}"

    children = []

    def start(args):
        process = subprocess.Popen(args)
        children.append(process)
        return process

    def stop(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        start(["opa", "run", "--server", "--disable-telemetry", "--addr=127.0.0.1:8181"])
        for name in ("files", "email", "invoices"):
            start([sys.executable, "-m", "gateway.hosted", name])
        for internal_port in (8181, 8001, 8002, 8003):
            wait_for_health(f"http://127.0.0.1:{internal_port}/health", children)
        start([sys.executable, "-m", "uvicorn", "gateway.main:create_app", "--factory",
               "--host", "0.0.0.0", "--port", str(port), "--proxy-headers",
               "--forwarded-allow-ips", "*", "--no-access-log", "--limit-concurrency", "40"])
        wait_for_health(f"http://127.0.0.1:{port}/health", children)
        marker = Path("/app/data/.hosted-seeded")
        if not marker.exists():
            subprocess.run([sys.executable, "-m", "gateway.demo", "--exercise-approval"],
                           check=True, timeout=45)
            marker.touch()
        while all(child.poll() is None for child in children):
            time.sleep(1)
        raise RuntimeError("A required ToolGate service exited.")
    except KeyboardInterrupt:
        pass
    finally:
        for child in reversed(children):
            if child.poll() is None:
                child.terminate()
        for child in children:
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == "__main__":
    if len(sys.argv) == 2:
        serve_mock(sys.argv[1])
    else:
        main()
