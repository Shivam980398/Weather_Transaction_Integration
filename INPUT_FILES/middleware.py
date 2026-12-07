"""Transaction-to-weather integration middleware."""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from datetime import datetime, timezone
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import math
import os
from pathlib import Path
import sqlite3
import threading
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

HOST = "127.0.0.1"
PORT = 8765
BASE_DIR = Path(__file__).resolve().parent

ALLOWED_STATUSES = ("success", "failed")
REQUIRED_EVENT_FIELDS = ("transaction_id", "city", "amount_minor", "currency", "status")
DELIVERY_LOCK = threading.Lock()


@dataclass(frozen=True)
class Config:
    event_key: str
    weather_api_key: str
    weather_api_url: str
    notification_url: str
    source_db_path: Path
    processed_db_path: Path
    timeout_seconds: float


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def configure_logger() -> logging.Logger:
    logger = logging.getLogger("transaction_middleware")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return logger


LOGGER = configure_logger()


def log_event(level: int, event: str, **fields: Any) -> None:
    record = {"utc": utc_now_iso(), "event": event, **fields}
    LOGGER.log(level, json.dumps(record, separators=(",", ":")))


def load_config() -> Config:
    event_key = os.environ.get("EVENT_KEY", "")
    weather_api_key = os.environ.get("WEATHER_API_KEY", "")
    weather_api_url = os.environ.get("WEATHER_API_URL", "http://127.0.0.1:8766/weather").strip()
    notification_url = os.environ.get("NOTIFICATION_URL", "http://127.0.0.1:8766/notify").strip()
    source_db_path = Path(
        os.environ.get("SOURCE_DB_PATH", str(BASE_DIR / "transactions.sqlite"))
    ).resolve()
    processed_db_path = Path(
        os.environ.get("PROCESSED_DB_PATH", str(BASE_DIR / "processed.sqlite"))
    ).resolve()

    timeout_raw = os.environ.get("REQUEST_TIMEOUT_SECONDS", "2.0").strip()
    try:
        timeout_seconds = float(timeout_raw)
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("timeout must be positive")
    except ValueError as exc:
        raise RuntimeError("Invalid REQUEST_TIMEOUT_SECONDS") from exc

    if not event_key or not weather_api_key:
        raise RuntimeError("EVENT_KEY and WEATHER_API_KEY must be set in the environment")

    return Config(
        event_key=event_key,
        weather_api_key=weather_api_key,
        weather_api_url=weather_api_url,
        notification_url=notification_url,
        source_db_path=source_db_path,
        processed_db_path=processed_db_path,
        timeout_seconds=timeout_seconds,
    )


def init_processed_db(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.closing(sqlite3.connect(str(db_path), timeout=10.0)) as conn:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS processed_transactions (
                transaction_id TEXT PRIMARY KEY,
                processed_utc TEXT NOT NULL
            )
            """
        )
        conn.commit()


def is_authenticated(headers: Any, expected_key: str) -> bool:
    provided = headers.get("X-Event-Key", "") if headers is not None else ""
    if not isinstance(provided, str) or not provided:
        return False
    return hmac.compare_digest(provided, expected_key)


def parse_and_validate_payload(raw_body: bytes) -> tuple[bool, dict[str, Any] | None, str]:
    try:
        decoded = raw_body.decode("utf-8")
        payload = json.loads(decoded)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return False, None, "malformed_json"

    if not isinstance(payload, dict):
        return False, None, "payload_not_object"

    for field in REQUIRED_EVENT_FIELDS:
        if field not in payload:
            return False, None, f"missing_{field}"

    tx_id = payload["transaction_id"]
    city = payload["city"]
    amount = payload["amount_minor"]
    currency = payload["currency"]
    status = payload["status"]

    if not isinstance(tx_id, str) or not tx_id.strip():
        return False, None, "invalid_transaction_id"
    if not isinstance(city, str) or not city.strip():
        return False, None, "invalid_city"
    if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
        return False, None, "invalid_amount_minor"
    if not isinstance(currency, str) or currency != "INR":
        return False, None, "invalid_currency"
    if not isinstance(status, str) or status not in ALLOWED_STATUSES:
        return False, None, "invalid_status"

    return (
        True,
        {
            "transaction_id": tx_id,
            "city": city,
            "amount_minor": amount,
            "currency": currency,
            "status": status,
        },
        "",
    )


def fetch_source_transaction(source_db_path: Path, transaction_id: str) -> dict[str, Any] | None:
    uri = f"{source_db_path.as_uri()}?mode=ro"
    with contextlib.closing(sqlite3.connect(uri, uri=True, timeout=10.0)) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT transaction_id, city, amount_minor, currency, status
            FROM transactions
            WHERE transaction_id = ?
            """,
            (transaction_id,),
        ).fetchone()
        if row is None:
            return None
        return {
            "transaction_id": row["transaction_id"],
            "city": row["city"],
            "amount_minor": row["amount_minor"],
            "currency": row["currency"],
            "status": row["status"],
        }


def matches_source_transaction(event: dict[str, Any], db_row: dict[str, Any]) -> bool:
    db_amount = db_row["amount_minor"]
    if isinstance(db_amount, bool) or not isinstance(db_amount, int):
        return False
    return (
        event["transaction_id"] == db_row["transaction_id"]
        and event["city"] == db_row["city"]
        and event["amount_minor"] == db_amount
        and event["currency"] == db_row["currency"]
        and event["status"] == db_row["status"]
    )


def is_already_processed(processed_db_path: Path, transaction_id: str) -> bool:
    with contextlib.closing(sqlite3.connect(str(processed_db_path), timeout=10.0)) as conn:
        row = conn.execute(
            "SELECT 1 FROM processed_transactions WHERE transaction_id = ?",
            (transaction_id,),
        ).fetchone()
        return row is not None


def mark_processed(processed_db_path: Path, transaction_id: str) -> None:
    with contextlib.closing(sqlite3.connect(str(processed_db_path), timeout=10.0)) as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO processed_transactions (transaction_id, processed_utc)
            VALUES (?, ?)
            """,
            (transaction_id, utc_now_iso()),
        )
        conn.commit()


def is_timeout_error(exc: BaseException) -> bool:
    if isinstance(exc, TimeoutError):
        return True
    if isinstance(exc, URLError) and isinstance(exc.reason, TimeoutError):
        return True
    return "timed out" in str(exc).lower()


def fetch_weather(cfg: Config, city: str) -> tuple[int, dict[str, Any] | None]:
    sep = "&" if "?" in cfg.weather_api_url else "?"
    url = f"{cfg.weather_api_url}{sep}city={quote(city, safe='')}"
    req = Request(
        url,
        headers={
            "Accept": "application/json",
            "X-API-Key": cfg.weather_api_key,
        },
        method="GET",
    )

    try:
        with urlopen(req, timeout=cfg.timeout_seconds) as resp:
            status_code = resp.getcode()
            raw_body = resp.read()
    except HTTPError:
        return 502, None
    except Exception as exc:
        if is_timeout_error(exc):
            return 504, None
        return 502, None

    if status_code != 200:
        return 502, None

    try:
        data = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return 502, None

    if not isinstance(data, dict):
        return 502, None

    temp = data.get("temperature_c")
    condition = data.get("condition")

    if isinstance(temp, bool) or not isinstance(temp, (int, float)) or not math.isfinite(float(temp)):
        return 502, None
    if not isinstance(condition, str) or not condition.strip():
        return 502, None

    return 200, {"temperature_c": temp, "condition": condition}


def send_notification(cfg: Config, notification_payload: dict[str, Any]) -> int:
    body = json.dumps(notification_payload).encode("utf-8")
    req = Request(
        cfg.notification_url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Content-Length": str(len(body)),
        },
        method="POST",
    )

    try:
        with urlopen(req, timeout=cfg.timeout_seconds) as resp:
            status_code = resp.getcode()
    except HTTPError:
        return 502
    except Exception as exc:
        if is_timeout_error(exc):
            return 504
        return 502

    return 200 if status_code == 200 else 502


def process_event(raw_body: bytes, headers: Any, cfg: Config) -> tuple[int, dict[str, Any]]:
    if not is_authenticated(headers, cfg.event_key):
        log_event(logging.WARNING, "auth_failed")
        return 401, {"error": "unauthorized"}

    valid, event, reason = parse_and_validate_payload(raw_body)
    if not valid or event is None:
        log_event(logging.WARNING, "validation_failed", reason=reason)
        return 400, {"error": "invalid request payload", "reason": reason}

    tx_id = event["transaction_id"]

    try:
        db_row = fetch_source_transaction(cfg.source_db_path, tx_id)
    except sqlite3.Error:
        log_event(logging.ERROR, "source_db_error", transaction_id=tx_id)
        return 502, {"error": "database lookup failed"}

    if db_row is None:
        log_event(logging.INFO, "transaction_not_found", transaction_id=tx_id)
        return 404, {"error": "unknown transaction"}

    if not matches_source_transaction(event, db_row):
        log_event(logging.WARNING, "transaction_mismatch", transaction_id=tx_id)
        return 409, {"error": "transaction fields do not match record"}

    if event["status"] == "failed":
        log_event(logging.INFO, "transaction_failed_ignored", transaction_id=tx_id, delivered=False)
        return 200, {"status": "ignored", "transaction_id": tx_id, "delivered": False}

    with DELIVERY_LOCK:
        try:
            if is_already_processed(cfg.processed_db_path, tx_id):
                log_event(logging.INFO, "duplicate_ignored", transaction_id=tx_id, delivered=False)
                return 200, {"status": "duplicate", "transaction_id": tx_id, "delivered": False}
        except sqlite3.Error:
            log_event(logging.ERROR, "processed_db_read_error", transaction_id=tx_id)
            return 502, {"error": "duplicate check failed"}

        weather_status, weather_data = fetch_weather(cfg, event["city"])
        if weather_status != 200 or weather_data is None:
            log_event(
                logging.WARNING,
                "weather_lookup_failed",
                transaction_id=tx_id,
                city=event["city"],
                http_status=weather_status,
            )
            return weather_status, {"error": "weather lookup failed"}

        notification_payload = {
            "transaction_id": event["transaction_id"],
            "city": event["city"],
            "amount_minor": event["amount_minor"],
            "currency": event["currency"],
            "temperature_c": weather_data["temperature_c"],
            "condition": weather_data["condition"],
        }

        notify_status = send_notification(cfg, notification_payload)
        if notify_status != 200:
            log_event(
                logging.WARNING,
                "notification_failed",
                transaction_id=tx_id,
                http_status=notify_status,
            )
            return notify_status, {"error": "notification delivery failed"}

        try:
            mark_processed(cfg.processed_db_path, tx_id)
        except sqlite3.Error:
            log_event(logging.ERROR, "processed_db_write_error", transaction_id=tx_id)
            return 502, {"error": "failed to persist processed state"}

        log_event(logging.INFO, "event_delivered", transaction_id=tx_id, delivered=True)
        return 200, {"status": "delivered", "transaction_id": tx_id, "delivered": True}


def make_handler(cfg: Config) -> type[BaseHTTPRequestHandler]:
    class MiddlewareHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, code: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except BrokenPipeError:
                pass

        def do_POST(self) -> None:
            if self.path != "/events":
                self._send_json(404, {"error": "not found"})
                return

            try:
                content_length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._send_json(400, {"error": "invalid content-length"})
                return

            if content_length < 0:
                self._send_json(400, {"error": "invalid content-length"})
                return

            raw_body = self.rfile.read(content_length)
            code, data = process_event(raw_body, self.headers, cfg)
            self._send_json(code, data)

    return MiddlewareHandler


def main() -> None:
    cfg = load_config()
    init_processed_db(cfg.processed_db_path)
    server = ThreadingHTTPServer((HOST, PORT), make_handler(cfg))
    log_event(logging.INFO, "middleware_started", host=HOST, port=PORT)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        log_event(logging.INFO, "middleware_stopped", host=HOST, port=PORT)


if __name__ == "__main__":
    main()