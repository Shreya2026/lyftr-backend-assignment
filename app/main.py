"""
FastAPI application with webhook ingestion and message API.
"""
import hmac
import hashlib
import uuid
import time
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Optional

from fastapi import FastAPI, Request, HTTPException, status, Query
from fastapi.responses import JSONResponse, PlainTextResponse

from app.config import config
from app.models import (
    WebhookPayload,
    WebhookResponse,
    Message,
    MessagesResponse,
    StatsResponse,
    HealthResponse,
    ErrorResponse
)
from app.storage import Storage
from app.logging_utils import setup_logging, log_with_context
from app.metrics import metrics_collector


# Initialize logger
logger = setup_logging(config.LOG_LEVEL)

# Global storage instance
storage: Optional[Storage] = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager."""
    global storage
    
    # Startup
    logger.info("Starting application", extra={"extra_fields": {
        "database_path": config.DATABASE_PATH,
        "enable_metrics": config.ENABLE_METRICS
    }})
    
    # Initialize storage
    storage = Storage(config.DATABASE_PATH)
    logger.info("Database initialized", extra={"extra_fields": {
        "database_path": config.DATABASE_PATH
    }})
    
    yield
    
    # Shutdown
    if storage:
        storage.close()
    logger.info("Application shutdown complete")


# Initialize FastAPI app
app = FastAPI(
    title="Webhook Message Service",
    version="1.0.0",
    lifespan=lifespan
)


@app.middleware("http")
async def logging_and_metrics_middleware(request: Request, call_next):
    """
    Middleware for request logging, metrics, and latency tracking.
    Adds request_id to all requests and logs request/response details.
    """
    # Generate unique request ID
    request_id = str(uuid.uuid4())
    request.state.request_id = request_id
    
    # Start timer
    start_time = time.time()
    
    # Process request
    try:
        response = await call_next(request)
        status_code = response.status_code
    except Exception as e:
        status_code = 500
        latency_ms = int((time.time() - start_time) * 1000)
        log_with_context(
            logger, "error", "Request processing failed",
            request_id=request_id,
            method=request.method,
            path=request.url.path,
            status=status_code,
            latency_ms=latency_ms,
            error=str(e)
        )
        raise
    finally:
        # Calculate latency in milliseconds
        latency_ms = int((time.time() - start_time) * 1000)
        
        # Log request with all required fields
        log_with_context(
            logger, "info", "Request completed",
            request_id=request_id,
            method=request.method,
            path=request.url.path,
            status=status_code,
            latency_ms=latency_ms
        )
        
        # Record metrics
        metrics_collector.increment_http_request(
            method=request.method,
            endpoint=request.url.path,
            status_code=status_code
        )
    
    # Add request ID to response headers
    response.headers["X-Request-ID"] = request_id
    
    return response


def verify_signature(body: bytes, signature: str, secret: str) -> bool:
    """
    Verify HMAC-SHA256 signature.
    
    Args:
        body: Raw request body bytes
        signature: Signature from X-Signature header
        secret: Webhook secret for HMAC computation
    
    Returns:
        True if signature is valid, False otherwise
    """
    expected_signature = hmac.new(
        secret.encode('utf-8'),
        body,
        hashlib.sha256
    ).hexdigest()
    
    return hmac.compare_digest(signature, expected_signature)


@app.post("/webhook", response_model=WebhookResponse, status_code=200)
async def webhook(request: Request):
    """
    Webhook endpoint for ingesting messages with HMAC signature verification.
    
    Headers:
        X-Signature: HMAC-SHA256 signature of the request body
    
    Body:
        JSON payload with message_id, from, to, ts, text (optional)
    
    Returns:
        200: Success (new or duplicate message)
        401: Invalid or missing signature
        422: Validation error
    """
    # Check if webhook secret is configured
    if not config.WEBHOOK_SECRET:
        log_with_context(
            logger, "error", "Webhook secret not configured",
            endpoint="/webhook"
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Service not ready: WEBHOOK_SECRET not configured"
        )
    
    # Get signature from header
    signature = request.headers.get("X-Signature")
    if not signature:
        metrics_collector.increment_webhook_request("invalid_signature")
        log_with_context(
            logger, "warning", "Webhook signature missing",
            message_id=None,
            dup=False,
            result="invalid_signature"
        )
        return JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={"detail": "invalid signature"}
        )
    
    # ═══════════════════════════════════════════════════════════════
    # CRITICAL: Read raw body bytes FIRST (before any JSON parsing)
    # ═══════════════════════════════════════════════════════════════
    body = await request.body()
    
    # ═══════════════════════════════════════════════════════════════
    # CRITICAL: Verify HMAC signature on the raw bytes
    # ═══════════════════════════════════════════════════════════════
    if not verify_signature(body, signature, config.WEBHOOK_SECRET):
        metrics_collector.increment_webhook_request("invalid_signature")
        log_with_context(
            logger, "warning", "Webhook signature invalid",
            message_id=None,
            dup=False,
            result="invalid_signature"
        )
        return JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={"detail": "invalid signature"}
        )
    
    # ═══════════════════════════════════════════════════════════════
    # Parse and validate payload (after signature verification)
    # IMPORTANT: Parse from the same raw bytes we verified
    # ═══════════════════════════════════════════════════════════════
    try:
        import json
        payload_dict = json.loads(body.decode('utf-8'))
        payload = WebhookPayload(**payload_dict)
    except Exception as e:
        metrics_collector.increment_webhook_request("error")
        log_with_context(
            logger, "warning", "Payload validation failed",
            message_id=None,
            dup=False,
            result="validation_error",
            error=str(e)
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid payload: {str(e)}"
        )
    
    # Insert message into database (idempotent)
    is_new = storage.insert_message(
        message_id=payload.message_id,
        from_msisdn=payload.from_,
        to_msisdn=payload.to,
        ts=payload.ts,
        text=payload.text
    )
    # Record webhook metrics
    if is_new:
        metrics_collector.increment_webhook_request("success")
    else:
        metrics_collector.increment_webhook_request("duplicate")
    
    # Log webhook processing with required fields
    log_with_context(
        logger, "info", "Webhook processed",
        message_id=payload.message_id,
        dup=not is_new,
        result="created" if is_new else "duplicate"
    )
    
    return WebhookResponse(
        status="ok"
    )


@app.get("/messages", response_model=MessagesResponse)
async def get_messages(
    limit: int = 50,
    offset: int = 0,
    from_: Optional[str] = Query(None, alias="from"),
    since: Optional[str] = None,
    q: Optional[str] = None
):
    """
    Get paginated messages with optional filters.
    
    Query Parameters:
        limit: Maximum number of messages to return (default: 50, min: 1, max: 100)
        offset: Number of messages to skip (default: 0, min: 0)
        from_: Filter by sender MSISDN (exact match)
        since: Filter by timestamp - messages after this ISO 8601 datetime with Z
        q: Search query for text (case-insensitive substring match)
    
    Returns:
        MessagesResponse with messages list, total count, limit, offset
    """
    # Validate limit parameter
    if limit < 1 or limit > 100:
        log_with_context(
            logger, "warning", "Invalid limit parameter",
            endpoint="/messages",
            limit=limit
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="limit must be between 1 and 100"
        )
    
    # Validate offset parameter
    if offset < 0:
        log_with_context(
            logger, "warning", "Invalid offset parameter",
            endpoint="/messages",
            offset=offset
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="offset must be >= 0"
        )
    
    # Validate since parameter format if provided
    if since:
        if not since.endswith('Z'):
            log_with_context(
                logger, "warning", "Invalid since parameter - missing Z suffix",
                endpoint="/messages",
                since=since
            )
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="since parameter must be ISO-8601 with Z suffix"
            )
        try:
            datetime.fromisoformat(since.replace('Z', '+00:00'))
        except ValueError:
            log_with_context(
                logger, "warning", "Invalid since parameter",
                endpoint="/messages",
                since=since
            )
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid since parameter: {since}"
            )
    
    # Query database
    messages_data, total = storage.get_messages(
        limit=limit,
        offset=offset,
        from_msisdn=from_,
        since=since,
        search_query=q
    )
    
    # Convert to Pydantic models
    messages = [Message(**msg) for msg in messages_data]
    
    log_with_context(
        logger, "info", "Messages retrieved",
        endpoint="/messages",
        total=total,
        returned=len(messages),
        limit=limit,
        offset=offset,
        filters={
            "from": from_,
            "since": since,
            "q": q
        }
    )
    
    return MessagesResponse(
        data=messages,
        total=total,
        limit=limit,
        offset=offset
    )


@app.get("/stats", response_model=StatsResponse)
async def get_stats():
    """
    Get message statistics and analytics.
    
    Returns:
        StatsResponse with total_messages, senders_count, messages_per_sender,
        first_message_ts, and last_message_ts
    """
    stats = storage.get_stats()
    
    log_with_context(
        logger, "info", "Stats retrieved",
        endpoint="/stats",
        total_messages=stats["total_messages"],
        senders_count=stats["senders_count"]
    )
    
    return StatsResponse(
        total_messages=stats["total_messages"],
        senders_count=stats["senders_count"],
        messages_per_sender=stats["messages_per_sender"],
        first_message_ts=stats["first_message_ts"],
        last_message_ts=stats["last_message_ts"]
    )


@app.get("/health/live", response_model=HealthResponse)
async def liveness():
    """
    Liveness probe - checks if the application is running.
    
    Returns:
        200: Application is alive
    """
    return HealthResponse(status="ok")


@app.get("/health/ready", response_model=HealthResponse)
async def readiness():
    """
    Readiness probe - checks if the application is ready to serve requests.
    Fails if WEBHOOK_SECRET is not configured.
    
    Returns:
        200: Application is ready
        503: Application is not ready
    """
    if not config.is_ready():
        log_with_context(
            logger, "warning", "Readiness check failed",
            reason="WEBHOOK_SECRET not configured"
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Service not ready: WEBHOOK_SECRET not configured"
        )
    
    return HealthResponse(status="ok")


@app.get("/metrics", response_class=PlainTextResponse)
async def metrics():
    """
    Prometheus-style metrics endpoint.
    Only enabled if ENABLE_METRICS is true.
    
    Returns:
        Metrics in Prometheus text format with:
        - http_requests_total: Total HTTP requests by method, endpoint, status
        - webhook_requests_total: Total webhook requests by status
    """
    if not config.ENABLE_METRICS:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Metrics endpoint is disabled"
        )
    
    return metrics_collector.get_metrics()


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Handle unexpected exceptions gracefully."""
    log_with_context(
        logger, "error", "Unhandled exception",
        endpoint=request.url.path,
        error=str(exc),
        error_type=type(exc).__name__
    )
    
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"error": "Internal server error", "detail": None}
    )


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "app.main:app",
        host=config.HOST,
        port=config.PORT,
        log_config=None  # Disable uvicorn's default logging
    )
