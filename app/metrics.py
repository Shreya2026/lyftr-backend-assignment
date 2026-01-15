"""
Prometheus-style metrics collection.
"""
import threading
from typing import Dict
from collections import defaultdict


class MetricsCollector:
    """Thread-safe metrics collector for Prometheus-style metrics."""
    
    def __init__(self):
        self._lock = threading.Lock()
        # Counter for total HTTP requests by method and endpoint
        self._http_requests: Dict[tuple, int] = defaultdict(int)
        # Counter for webhook requests by status
        self._webhook_requests: Dict[str, int] = defaultdict(int)
    
    def increment_http_request(self, method: str, endpoint: str, status_code: int):
        """
        Increment HTTP request counter.
        
        Args:
            method: HTTP method (GET, POST, etc.)
            endpoint: Endpoint path
            status_code: HTTP status code
        """
        with self._lock:
            key = (method, endpoint, status_code)
            self._http_requests[key] += 1
    
    def increment_webhook_request(self, status: str):
        """
        Increment webhook request counter.
        
        Args:
            status: Status (success, duplicate, invalid_signature, error)
        """
        with self._lock:
            self._webhook_requests[status] += 1
    
    def get_metrics(self) -> str:
        """
        Generate Prometheus-style metrics output.
        
        Returns:
            Metrics in Prometheus text format
        """
        lines = []
        
        # HTTP requests total
        lines.append("# HELP http_requests_total Total HTTP requests")
        lines.append("# TYPE http_requests_total counter")
        
        with self._lock:
            # Always include metric names, even if no data
            if self._http_requests:
                # Sort for deterministic output
                for (method, endpoint, status_code), count in sorted(self._http_requests.items()):
                    lines.append(
                        f'http_requests_total{{method="{method}",endpoint="{endpoint}",status="{status_code}"}} {count}'
                    )
            
            # Webhook requests total
            lines.append("# HELP webhook_requests_total Total webhook requests")
            lines.append("# TYPE webhook_requests_total counter")
            
            if self._webhook_requests:
                for status, count in sorted(self._webhook_requests.items()):
                    lines.append(
                        f'webhook_requests_total{{status="{status}"}} {count}'
                    )
        
        return "\n".join(lines) + "\n"


# Global metrics collector instance
metrics_collector = MetricsCollector()

# Global metrics collector instance
metrics_collector = MetricsCollector()
