"""
SQLite storage layer with idempotent message ingestion.
"""
import sqlite3
from datetime import datetime
from typing import Optional, List, Tuple
from contextlib import contextmanager
import threading


class Storage:
    """SQLite storage manager with connection pooling per thread."""
    
    def __init__(self, db_path: str):
        self.db_path = db_path
        self._local = threading.local()
        self._init_db()
    
    def _get_connection(self) -> sqlite3.Connection:
        """Get or create a connection for the current thread."""
        if not hasattr(self._local, 'connection'):
            self._local.connection = sqlite3.connect(
                self.db_path,
                check_same_thread=False,
                isolation_level=None  # Autocommit mode
            )
            self._local.connection.row_factory = sqlite3.Row
        return self._local.connection
    
    @contextmanager
    def _get_cursor(self):
        """Context manager for database cursor."""
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            yield cursor
        finally:
            cursor.close()
    
    def _init_db(self):
        """Initialize database schema."""
        with self._get_cursor() as cursor:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS messages (
                    message_id TEXT PRIMARY KEY,
                    from_msisdn TEXT NOT NULL,
                    to_msisdn TEXT NOT NULL,
                    ts TEXT NOT NULL,
                    text TEXT,
                    ingested_at TEXT NOT NULL
                )
            """)
            # Create indexes for efficient querying
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_from_msisdn 
                ON messages(from_msisdn)
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_ts 
                ON messages(ts)
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_ingested_at 
                ON messages(ingested_at)
            """)
    
    def insert_message(
        self, 
        message_id: str, 
        from_msisdn: str, 
        to_msisdn: str, 
        ts: str,
        text: Optional[str]
    ) -> bool:
        """
        Insert a message into the database.
        
        Args:
            message_id: Unique message identifier
            from_msisdn: Sender MSISDN (E.164 format)
            to_msisdn: Recipient MSISDN (E.164 format)
            ts: Message timestamp (ISO-8601 with Z)
            text: Optional message text
        
        Returns:
            True if inserted (new message), False if duplicate (already exists)
        """
        ingested_at = datetime.utcnow().isoformat() + 'Z'
        
        try:
            with self._get_cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO messages (message_id, from_msisdn, to_msisdn, ts, text, ingested_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (message_id, from_msisdn, to_msisdn, ts, text, ingested_at)
                )
                return True  # Successfully inserted
        except sqlite3.IntegrityError:
            # Primary key violation - duplicate message_id
            return False
    def get_messages(
        self,
        limit: int = 50,
        offset: int = 0,
        from_msisdn: Optional[str] = None,
        since: Optional[str] = None,
        search_query: Optional[str] = None
    ) -> Tuple[List[dict], int]:
        """
        Query messages with filters and pagination.
        
        Args:
            limit: Maximum number of messages to return
            offset: Number of messages to skip
            from_msisdn: Filter by sender MSISDN (exact match)
            since: Filter by timestamp (messages after this time, ISO-8601)
            search_query: Search in text (case-insensitive substring match)
        
        Returns:
            Tuple of (messages list, total count)
        """
        conditions = []
        params = []
        
        if from_msisdn:
            conditions.append("from_msisdn = ?")
            params.append(from_msisdn)
        
        if since:
            conditions.append("ts >= ?")
            params.append(since)
        
        if search_query:
            conditions.append("text LIKE ?")
            params.append(f"%{search_query}%")
        
        where_clause = " AND ".join(conditions) if conditions else "1=1"
        
        with self._get_cursor() as cursor:
            # Get total count
            count_query = f"SELECT COUNT(*) FROM messages WHERE {where_clause}"
            cursor.execute(count_query, params)
            total = cursor.fetchone()[0]
            
            # Get paginated results with deterministic ordering
            query = f"""
                SELECT message_id, from_msisdn, to_msisdn, ts, text, ingested_at
                FROM messages
                WHERE {where_clause}
                ORDER BY ts ASC, message_id ASC
                LIMIT ? OFFSET ?
            """
            cursor.execute(query, params + [limit, offset])
            
            messages = []
            for row in cursor.fetchall():
                messages.append({
                    "message_id": row["message_id"],
                    "from": row["from_msisdn"],
                    "to": row["to_msisdn"],
                    "ts": row["ts"],
                    "text": row["text"],
                    "ingested_at": datetime.fromisoformat(row["ingested_at"].replace('Z', '+00:00'))
                })
            
            return messages, total
    
    def get_stats(self) -> dict:
        """
        Get message statistics.
        
        Returns:
            Dictionary with total_messages, senders_count, messages_per_sender,
            first_message_ts, and last_message_ts
        """
        with self._get_cursor() as cursor:
            # Get total messages
            cursor.execute("SELECT COUNT(*) FROM messages")
            total_messages = cursor.fetchone()[0]
            
            # Get unique senders count
            cursor.execute("SELECT COUNT(DISTINCT from_msisdn) FROM messages")
            senders_count = cursor.fetchone()[0]
            
            # Get messages per sender (top 10, ordered by count DESC)
            cursor.execute("""
                SELECT from_msisdn, COUNT(*) as count
                FROM messages
                GROUP BY from_msisdn
                ORDER BY count DESC, from_msisdn ASC
                LIMIT 10
            """)
            messages_per_sender = []
            for row in cursor.fetchall():
                messages_per_sender.append({
                    "from": row["from_msisdn"],
                    "count": row["count"]
                })
            
            # Get first and last message timestamps
            cursor.execute("""
                SELECT MIN(ts) as first_ts, MAX(ts) as last_ts
                FROM messages
            """)
            row = cursor.fetchone()
            
            first_message_ts = row["first_ts"] if row["first_ts"] else None
            last_message_ts = row["last_ts"] if row["last_ts"] else None
            
            return {
                "total_messages": total_messages,
                "senders_count": senders_count,
                "messages_per_sender": messages_per_sender,
                "first_message_ts": first_message_ts,
                "last_message_ts": last_message_ts
            }
    
    def close(self):
        """Close database connection for current thread."""
        if hasattr(self._local, 'connection'):
            self._local.connection.close()
            delattr(self._local, 'connection')
