"""
Configuration module for loading and validating environment variables.
All application settings are sourced from environment variables.
"""
import os
from typing import Optional


class Config:
    """Application configuration loaded from environment variables."""
    
    def __init__(self):
        # Required configuration
        self.WEBHOOK_SECRET: Optional[str] = os.getenv("WEBHOOK_SECRET")
        
        # Optional configuration with defaults
        self.DATABASE_PATH: str = os.getenv("DATABASE_PATH", "/data/app.db")
        self.LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO")
        self.ENABLE_METRICS: bool = os.getenv("ENABLE_METRICS", "false").lower() == "true"
        
        # Server configuration
        self.HOST: str = os.getenv("HOST", "0.0.0.0")
        self.PORT: int = int(os.getenv("PORT", "8000"))
    
    def is_ready(self) -> bool:
        """
        Check if the application is ready to serve requests.
        Returns False if WEBHOOK_SECRET is missing.
        """
        return self.WEBHOOK_SECRET is not None and self.WEBHOOK_SECRET != ""
    
    def validate(self) -> None:
        """
        Validate required configuration.
        Raises ValueError if critical configuration is missing.
        """
        if not self.WEBHOOK_SECRET:
            raise ValueError("WEBHOOK_SECRET environment variable is required")


# Global config instance
config = Config()
