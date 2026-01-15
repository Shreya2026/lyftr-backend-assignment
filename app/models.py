"""
Pydantic models for request/response validation and data structures.
"""
from datetime import datetime
from typing import Optional, List
from pydantic import BaseModel, Field, field_validator
import re


class WebhookPayload(BaseModel):
    """Incoming webhook payload structure."""
    message_id: str = Field(..., alias="message_id")
    from_: str = Field(..., alias="from")
    to: str = Field(..., alias="to")
    ts: str = Field(..., alias="ts")
    text: Optional[str] = Field(None, alias="text", max_length=4096)
    
    class Config:
        populate_by_name = True
        extra = "forbid"  # Reject unknown fields
    
    @field_validator("message_id")
    @classmethod
    def validate_message_id(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("message_id cannot be empty")
        return v
    
    @field_validator("from_", "to")
    @classmethod
    def validate_e164(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("Field cannot be empty")
        # E.164-like: + followed by digits
        if not re.match(r'^\+\d+$', v):
            raise ValueError("Must be E.164 format: + followed by digits")
        return v
    
    @field_validator("ts")
    @classmethod
    def validate_ts(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("ts cannot be empty")
        # Must end with Z
        if not v.endswith('Z'):
            raise ValueError("ts must be ISO-8601 UTC with Z suffix")
        # Validate it's parseable as datetime
        try:
            datetime.fromisoformat(v.replace('Z', '+00:00'))
        except ValueError:
            raise ValueError("ts must be valid ISO-8601 datetime")
        return v


class WebhookResponse(BaseModel):
    """Response for webhook ingestion."""
    status: str = Field(..., description="Status of the operation")


class Message(BaseModel):
    """Message model for GET /messages response."""
    message_id: str
    from_: str = Field(..., alias="from")
    to: str = Field(..., alias="to")
    ts: str
    text: Optional[str]
    
    class Config:
        from_attributes = True
        populate_by_name = True


class MessagesResponse(BaseModel):
    """Paginated response for GET /messages."""
    data: List[Message]
    total: int
    limit: int
    offset: int


class StatsResponse(BaseModel):
    """Response for GET /stats endpoint."""
    total_messages: int
    senders_count: int
    messages_per_sender: List[dict]  # [{"from": "+123", "count": 10}, ...]
    first_message_ts: Optional[str] = None
    last_message_ts: Optional[str] = None


class HealthResponse(BaseModel):
    """Health check response."""
    status: str
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class ErrorResponse(BaseModel):
    """Standard error response."""
    error: str
    detail: Optional[str] = None
