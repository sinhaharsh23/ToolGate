"""Synthetic email and invoice services. They never contact external systems."""
import json
import os
from pathlib import Path
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from uuid import uuid4

def load_invoices():
    path = Path(os.environ.get("TOOLGATE_INVOICES", "fixtures/invoices.json"))
    records = json.loads(path.read_text())
    if not isinstance(records, dict):
        raise ValueError("Invoice fixtures must be a JSON object.")
    for key, record in records.items():
        if (not isinstance(record, dict) or record.get("invoice_id") != key
                or type(record.get("amount")) not in (int, float)
                or not 0 < record["amount"] <= 1_000_000_000
                or not isinstance(record.get("recipient"), str)
                or not isinstance(record.get("note"), str)):
            raise ValueError("Invalid invoice fixture.")
    return records


INVOICES = load_invoices()


class ToolHandler(BaseHTTPRequestHandler):
    routes = {}

    def do_GET(self):
        if self.path != "/health":
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"OK")

    def do_POST(self):
        handler = self.routes.get(self.path)
        if handler is None:
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 16384:
                raise ValueError("Invalid body size.")
            arguments = json.loads(self.rfile.read(length))
            if not isinstance(arguments, dict):
                raise ValueError("Expected an object.")
            result = handler(arguments)
        except (ValueError, KeyError, TypeError):
            self.send_error(400, "Invalid tool arguments")
            return
        body = json.dumps(result).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        return


def send_email(arguments):
    if not isinstance(arguments.get("to"), str) or not isinstance(arguments.get("body"), str):
        raise ValueError("Recipient and body are required.")
    return {"message_id": str(uuid4()), "simulated": True, "to": arguments["to"]}


def read_invoice(arguments):
    return INVOICES[arguments["invoice_id"]]


def issue_invoice(arguments):
    amount = arguments["amount"]
    if type(amount) not in (int, float) or amount <= 0:
        raise ValueError("Amount must be positive.")
    return {"invoice_id": "INV-" + str(uuid4()), "amount": amount, "simulated": True}


def main():
    service = sys.argv[1]
    if service == "email":
        port, routes = 8002, {"/send-email": send_email}
    elif service == "invoices":
        port, routes = 8003, {"/read-invoice": read_invoice, "/issue-invoice": issue_invoice}
    else:
        raise SystemExit("Choose email or invoices.")
    ToolHandler.routes = routes
    ThreadingHTTPServer(("0.0.0.0", port), ToolHandler).serve_forever()


if __name__ == "__main__":
    main()
