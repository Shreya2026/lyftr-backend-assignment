# Webhook Message Service

## Project Overview

FastAPI backend service for ingesting and querying webhook messages with HMAC signature verification. The service provides idempotent message storage with SQLite, Prometheus metrics, structured JSON logging, and comprehensive health checks.

**Key Features:**
- HMAC-SHA256 signature verification for webhook security
- Idempotent message ingestion (duplicate detection)
- Paginated message retrieval with filters
- Real-time analytics via `/stats` endpoint
- Prometheus-style metrics
- Structured JSON logging
- Docker-based deployment

## How to Run

### Prerequisites

- Docker and Docker Compose

### Start the Service

```bash
# Set required environment variables
export WEBHOOK_SECRET=testsecret
export DATABASE_URL=sqlite:////data/app.db

# Start the service
make up
```

**Service URLs:**
- API: http://localhost:8000
- Health: http://localhost:8000/health/live
- Metrics: http://localhost:8000/metrics

### Stop the Service

```bash
make down
# or
docker-compose down
```

### Environment Variables

Create a `.env` file from the template:

```bash
cp .env.example .env
```

**Required:**
```bash
WEBHOOK_SECRET=testsecret            # Required for HMAC verification
```

**Optional (with defaults):**
```bash
DATABASE_PATH=/data/app.db           # SQLite database path
DATABASE_URL=sqlite:////data/app.db  # Database URL
LOG_LEVEL=INFO                       # Logging level
ENABLE_METRICS=true                  # Enable /metrics endpoint
HOST=0.0.0.0                         # Server host
PORT=8000                            # Server port
```

## API Endpoints

### POST /webhook

Ingest webhook messages with HMAC verification.

**Headers:**
- `X-Signature`: HMAC-SHA256 hex digest of request body

**Request Body:**
```json
{
  "message_id": "m1",
  "from": "+919876543210",
  "to": "+14155550100",
  "ts": "2025-01-15T10:00:00Z",
  "text": "Hello"
}
```

**Response (200):**
```json
{
  "status": "ok"
}
```

**Error Responses:**
- `401`: Invalid or missing signature - `{"detail": "invalid signature"}`
- `422`: Invalid payload format

**Example:**
```bash
# Generate signature (PowerShell on Windows)
$SECRET = "testsecret"
$BODY = '{"message_id":"m1","from":"+919876543210","to":"+14155550100","ts":"2025-01-15T10:00:00Z","text":"Hello"}'
Set-Content -Path "body.json" -Value $BODY -NoNewline
$body_bytes = [System.IO.File]::ReadAllBytes("body.json")
$hmac = New-Object System.Security.Cryptography.HMACSHA256
$hmac.Key = [Text.Encoding]::UTF8.GetBytes($SECRET)
$signature = [BitConverter]::ToString($hmac.ComputeHash($body_bytes)).Replace("-","").ToLower()

# Send request
curl.exe -H "Content-Type: application/json" -H "X-Signature: $signature" --data-binary "@body.json" http://localhost:8000/webhook
```

### GET /messages

Retrieve paginated messages with optional filters.
**Query Parameters:**
- `limit` (default: 50, min: 1, max: 100) - Maximum messages to return
- `offset` (default: 0, min: 0) - Number of messages to skip
- `from` - Filter by from MSISDN (exact match)
- `since` - Filter by timestamp (ISO 8601 UTC with Z suffix, inclusive)
- `q` - Search in text field (case-insensitive)

**Response (200):**
```json
{
  "data": [
    {
      "message_id": "m1",
      "from": "+919876543210",
      "to": "+14155550100",
      "ts": "2025-01-15T10:00:00Z",
      "text": "Hello"
    }
  ],
  "total": 1,
  "limit": 50,
  "offset": 0
}
```
```

**Example:**
```bash
# Get all messages
curl http://localhost:8000/messages

# Filter by from
curl "http://localhost:8000/messages?from=%2B919876543210"

# Search text
curl "http://localhost:8000/messages?q=hello"

# Pagination
curl "http://localhost:8000/messages?limit=10&offset=20"
```

### GET /stats

Get message analytics.

**Response (200):**
```json
{
  "total_messages": 42,
  "senders_count": 5,
  "messages_per_sender": [
    {"from": "+919876543210", "count": 25},
    {"from": "+911234567890", "count": 17}
  ],
  "first_message_ts": "2025-01-15T09:00:00Z",
  "last_message_ts": "2025-01-15T15:30:00Z"
}
```

If database is empty, timestamps will be `null`.

### GET /health/live

Liveness probe - always returns 200 if service is running.

**Response (200):**
```json
{
  "status": "ok",
  "timestamp": "2026-01-14T12:00:00Z"
}
```

### GET /health/ready

Readiness probe - returns 200 only if `WEBHOOK_SECRET` is configured.

**Response (200):**
```json
{
  "status": "ok",
  "timestamp": "2026-01-14T12:00:00Z"
}
```

**Error (503):** Service not ready (missing `WEBHOOK_SECRET`)

### GET /metrics

Prometheus-style metrics endpoint (requires `ENABLE_METRICS=true`).

**Response (200):**
```
# HELP http_requests_total Total HTTP requests
# TYPE http_requests_total counter
http_requests_total{method="GET",endpoint="/messages",status="200"} 5
http_requests_total{method="POST",endpoint="/webhook",status="200"} 10
# HELP webhook_requests_total Total webhook requests
# TYPE webhook_requests_total counter
webhook_requests_total{status="success"} 8
webhook_requests_total{status="duplicate"} 2
webhook_requests_total{status="invalid_signature"} 1
```

## Design Decisions

### HMAC Verification Approach
- Signature verification occurs before JSON parsing to prevent processing untrusted data
- Uses raw request body bytes with `await request.body()` 
- Computes `HMAC-SHA256(WEBHOOK_SECRET, raw_body).hexdigest()`
- Constant-time comparison with `hmac.compare_digest()` prevents timing attacks
- Returns 401 with `{"detail": "invalid signature"}` for both missing and invalid signatures
- No database operations occur on signature failure

### Pagination Contract
- Default limit: 50 messages (min: 1, max: 100)
- Default offset: 0 (min: 0)
- `total` field reflects full count ignoring limit/offset via separate COUNT query
- Deterministic ordering: `ORDER BY ts ASC, message_id ASC`
- Filters applied before pagination:
  - `from`: Exact match on `from_msisdn`
  - `since`: Range filter `ts >= since` (ISO-8601 with Z suffix)
  - `q`: Case-insensitive substring match on `text` field using SQL LIKE

### /stats Implementation
- `total_messages`: Single COUNT query on messages table
- `senders_count`: COUNT(DISTINCT from_msisdn)
- `messages_per_sender`: GROUP BY from_msisdn, ORDER BY count DESC, LIMIT 10
- `first_message_ts` / `last_message_ts`: MIN/MAX aggregation on ts column
- Returns null timestamps when database is empty
- All queries execute within single database transaction

### Idempotency
- SQLite PRIMARY KEY constraint on `message_id` ensures uniqueness
- Duplicate inserts caught via `sqlite3.IntegrityError` exception
- Returns 200 OK for both new and duplicate messages
- Logs include `dup` field (boolean) to distinguish behavior

### Structured Logging
- One JSON object per line with compact separators
- All HTTP requests logged with: `ts`, `level`, `request_id`, `method`, `path`, `status`, `latency_ms`
- Webhook requests additionally include: `message_id`, `dup`, `result`
- Result values: `created`, `duplicate`, `invalid_signature`, `validation_error`
- Output is jq-parsable valid JSON

## Setup Used

VSCode + Docker + Copilot + occasional ChatGPT prompts
