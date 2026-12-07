# Transaction-to-Weather Integration Middleware

A Python HTTP integration middleware (`INPUT_FILES/middleware.py`) that receives transaction events, authenticates requests, validates payloads, reconciles transactions against `transactions.sqlite`, fetches weather data from the weather endpoint, forwards a sanitized 6-field payload to the notification endpoint, and prevents duplicate deliveries using `processed.sqlite`.

# Project Structure

- `START_HERE.txt` & `SUBMISSION_CHECKLIST.txt` — Task overview and deliverable checklist
- `INPUT_FILES/middleware.py` — Completed transaction-to-weather integration middleware (`127.0.0.1:8765`)
- `INPUT_FILES/middleware_original.py` — Original starter template before implementation
- `INPUT_FILES/reference_services.py` — Local mock weather and notification receiver (`127.0.0.1:8766`)
- `INPUT_FILES/transactions.sqlite` — Source transaction database (`TX101`–`TX105`, queried without overwriting records)
- `INPUT_FILES/weather.json` — Local weather reference fixture
- `INPUT_FILES/fixtures/` — Sample event JSON payloads (`TX101.json`–`TX105.json`, `malformed.json`)
- `INPUT_FILES/.env.example` — Template for required environment variables
- `INPUT_FILES/.gitignore` — Excludes `.env`, `__pycache__/`, `*.log`, `processed.sqlite`, and `deliveries.jsonl`
- `INPUT_FILES/README_SETUP.md`, `API_CONTRACT.md`, `TECHNICAL_SPECIFICATION.md`, `ACCEPTANCE_SCENARIOS.md`, `SUPPLEMENTAL_DIAGNOSTICS.md` — Reference specifications and test instructions

## Prerequisites & Environment Variables

- **Runtime:** Python 3.9+ (standard library only; no `pip` install required).
- **Secrets & `.env`:** Never commit `.env` or real API keys/credentials to GitHub. Python does not automatically read `.env`; set environment variables explicitly in each shell session.

Required environment variables (see `INPUT_FILES/.env.example`):

- `EVENT_KEY` — Shared key required in the `X-Event-Key` header for incoming requests
- `WEATHER_API_KEY` — Key sent when requesting weather data
- `WEATHER_API_URL` — Weather service endpoint (default: `http://127.0.0.1:8766/weather`)
- `NOTIFICATION_URL` — Notification service endpoint (default: `http://127.0.0.1:8766/notify`)

## Initialization & Startup (PowerShell)

1. Open two terminals and navigate into `INPUT_FILES`:

```powershell
cd INPUT_FILES
```

2. Terminal 1 — Start `reference_services.py` on `127.0.0.1:8766`:

```powershell
$env:WEATHER_API_KEY="local-weather-test"
$env:WEATHER_API_URL="http://127.0.0.1:8766/weather"
$env:NOTIFICATION_URL="http://127.0.0.1:8766/notify"
python reference_services.py
```

3. Terminal 2 — Start `middleware.py` on `127.0.0.1:8765`:

```powershell
$env:EVENT_KEY="local-event-test"
$env:WEATHER_API_KEY="local-weather-test"
$env:WEATHER_API_URL="http://127.0.0.1:8766/weather"
$env:NOTIFICATION_URL="http://127.0.0.1:8766/notify"
python middleware.py
```

## Processing Logic & Error Handling

- **Authentication (401):** Rejects requests with a missing or invalid `X-Event-Key` header.
- **Payload Validation (400):** Rejects malformed JSON or missing/invalid required fields.
- **Deduplication & Failed Transactions (200, `delivered: false`):** Skips already-processed `transaction_id` records stored in `processed.sqlite` and ignores transactions whose status is not `success` without creating a delivery.
- **Database Reconciliation (404 / 409):** Checks `transactions.sqlite` without overwriting records; returns `404` for unknown transaction IDs and `409` when payload fields do not match the stored record.
- **Weather & Notification Forwarding (502 / 504):** Uses a `2.0s` timeout for upstream calls; returns `502` on upstream/receiver errors or invalid forecast responses, and `504` on timeouts.
- **Delivery Payload & Limitation:** Forwards only the six approved fields (`transaction_id`, `city`, `amount_minor`, `currency`, `temperature_c`, `condition`) and records successful deliveries in `processed.sqlite` and `deliveries.jsonl`. If an upstream notification succeeds but the response is lost before the middleware records completion, a retry can produce a duplicate delivery.

## Verification Summary

- **Acceptance Scenarios (`A01`–`A17`):** 17/17 passed
- **Supplemental Diagnostic Checks (`S01`–`S05`):** 5/5 passed
- **Deliveries & Database Integrity:** 3 confirmed deliveries (`TX101`, `TX102`, `TX105`) in `deliveries.jsonl`; all 5 rows in `transactions.sqlite` verified unchanged