"""Private synthetic file service used by the initial Compose stack."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from gateway.mock_files import read_file


class FileHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/health":
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"OK")

    def do_POST(self):
        if self.path != "/read-file":
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 8192:
                raise ValueError("Invalid request size.")
            arguments = json.loads(self.rfile.read(length))
            if not isinstance(arguments, dict):
                raise ValueError("Expected a JSON object.")
            result = read_file(arguments)
        except (ValueError, TypeError):
            self.send_error(400, "Invalid file request")
            return
        payload = json.dumps(result).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format, *args):
        # Request bodies and credentials must never appear in service logs.
        return


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8001), FileHandler).serve_forever()
