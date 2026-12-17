"""Run WarmChain on your laptop with NO AWS account.

    pip install -r backend/requirements-dev.txt
    python local/server.py            # http://localhost:8787  (admin token: local-demo)

What is real and what is not in this mode:
  - The Lambda handler code is the real code that gets deployed.
  - DynamoDB is `moto`, an in-memory imitation. Requests are served one at a
    time behind a lock, so this mode proves the LOGIC, not real concurrency.
    Run the concurrency and load tests against the deployed stack for that.
  - EventBridge is replaced by a direct in-process call (EVENT_MODE=inline).
  - Vision is mock mode (simulated tags). No Bedrock call is made.
"""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.environ.update({
    "TABLE_NAME": "warmchain-local", "EVENT_MODE": "inline", "VISION_MODE": "mock",
    "ADMIN_TOKEN": os.environ.get("ADMIN_TOKEN", "local-demo"),
    "AWS_DEFAULT_REGION": "ap-south-1", "AWS_ACCESS_KEY_ID": "local",
    "AWS_SECRET_ACCESS_KEY": "local",
})
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend", "src"))

from moto import mock_aws  # noqa: E402

mock_aws().start()
import boto3  # noqa: E402

boto3.client("dynamodb").create_table(
    TableName=os.environ["TABLE_NAME"], BillingMode="PAY_PER_REQUEST",
    KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}],
    AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"},
                          {"AttributeName": "sk", "AttributeType": "S"}])

import app  # noqa: E402

LOCK = threading.Lock()
CORS = {"Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Headers": "content-type,x-admin-token,idempotency-key",
        "Access-Control-Allow-Methods": "GET,POST,OPTIONS"}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _send(self, status, body):
        data = body.encode()
        self.send_response(status)
        for k, v in {**CORS, "Content-Type": "application/json",
                     "Content-Length": str(len(data))}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _handle(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode() if length else ""
        event = {"rawPath": self.path.split("?")[0], "body": body,
                 "headers": dict(self.headers.items()),
                 "requestContext": {"http": {"method": self.command}}}
        with LOCK:
            r = app.handler(event, None)
        self._send(r["statusCode"], r["body"])

    do_GET = do_POST = _handle

    def do_OPTIONS(self):
        self._send(204, "")

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8787"))
    with LOCK:
        print("seed:", json.dumps(app.reset()))
    print(f"WarmChain LOCAL mode on http://localhost:{port}  (admin token: {os.environ['ADMIN_TOKEN']})")
    ThreadingHTTPServer.request_queue_size = 256
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
