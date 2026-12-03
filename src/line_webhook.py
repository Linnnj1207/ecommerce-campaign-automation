"""LINE 審核 Webhook 的接收驗證模式。"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
from urllib.parse import parse_qs
from wsgiref.simple_server import make_server


MAX_BODY_BYTES = 256 * 1024
DECISIONS = {"approve", "reject", "revise"}
LOGGER = logging.getLogger(__name__)


def valid_signature(body: bytes, signature: str, secret: str) -> bool:
    if not signature or not signature.isascii():
        return False
    digest = hmac.digest(secret.encode("utf-8"), body, hashlib.sha256)
    expected = base64.b64encode(digest).decode("ascii")
    return hmac.compare_digest(expected, signature)


def review_action(event: object, reviewer_id: str) -> dict[str, str] | None:
    if not isinstance(event, dict) or event.get("type") != "postback":
        return None
    source, postback = event.get("source"), event.get("postback")
    if not isinstance(source, dict) or not isinstance(postback, dict):
        return None
    if not reviewer_id or source.get("type") != "user" or source.get("userId") != reviewer_id:
        return None
    data = postback.get("data")
    if not isinstance(data, str) or len(data) > 300:
        return None
    try:
        fields = parse_qs(data, strict_parsing=True, max_num_fields=3)
    except ValueError:
        return None
    if fields.keys() != {"campaign", "version", "decision"} or any(len(value) != 1 for value in fields.values()):
        return None
    action = {key: value[0] for key, value in fields.items()}
    if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}", action["campaign"])
            or not re.fullmatch(r"v[1-9][0-9]{0,7}", action["version"])
            or action["decision"] not in DECISIONS):
        return None
    return action


def application(environ, start_response):
    """WSGI 入口。測試模式可驗證 LINE 連線及回覆格式，無外部寫入。"""
    status, payload = receive(environ)
    body = json.dumps(payload).encode("utf-8")
    start_response(status, [
        ("Content-Type", "application/json; charset=utf-8"),
        ("Content-Length", str(len(body))),
        ("Cache-Control", "no-store"),
    ])
    return [body]


def receive(environ):
    if environ.get("PATH_INFO") != "/line/webhook":
        return "404 Not Found", {"error": "not_found"}
    if environ.get("REQUEST_METHOD") != "POST":
        return "405 Method Not Allowed", {"error": "post_required"}
    secret = os.environ.get("LINE_CHANNEL_SECRET", "")
    if not secret:
        return "503 Service Unavailable", {"error": "secret_missing"}
    try:
        size = int(environ.get("CONTENT_LENGTH") or 0)
    except ValueError:
        return "400 Bad Request", {"error": "invalid_length"}
    if size < 1:
        return "400 Bad Request", {"error": "body_required"}
    if size > MAX_BODY_BYTES:
        return "413 Payload Too Large", {"error": "body_too_large"}
    body = environ["wsgi.input"].read(size)
    if not valid_signature(body, environ.get("HTTP_X_LINE_SIGNATURE", ""), secret):
        return "401 Unauthorized", {"error": "invalid_signature"}
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return "400 Bad Request", {"error": "invalid_json"}
    if not isinstance(payload, dict) or not isinstance(payload.get("events"), list):
        return "400 Bad Request", {"error": "events_required"}

    reviewer_id = os.environ.get("LINE_TEST_REVIEWER_ID", "")
    accepted = sum(review_action(event, reviewer_id) is not None for event in payload["events"])
    if accepted:
        LOGGER.info("Validated %d test approval action(s)", accepted)
    return "200 OK", {"mode": "verification", "validated_actions": accepted}


if __name__ == "__main__":
    if not os.environ.get("LINE_CHANNEL_SECRET"):
        raise SystemExit("請在執行環境設定 LINE_CHANNEL_SECRET")
    logging.basicConfig(level=logging.INFO)
    port = int(os.environ.get("PORT", "8080"))
    with make_server("127.0.0.1", port, application) as server:
        print(f"LINE Webhook 測試端點：http://127.0.0.1:{port}/line/webhook", flush=True)
        server.serve_forever()
