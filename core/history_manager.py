import sqlite3
import threading
import logging
from typing import Optional, List, Dict, Tuple

logger = logging.getLogger("JukeboxHistory")

class HistoryManager:
    def __init__(self, db_path: str = "history.db"):
        self.db_path = db_path
        self.lock = threading.Lock()
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self):
        """Initializes the SQLite database and creates the play_history table."""
        with self.lock:
            try:
                with self._get_connection() as conn:
                    cursor = conn.cursor()
                    cursor.execute("""
                        CREATE TABLE IF NOT EXISTS play_history (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            track_id TEXT,
                            title TEXT NOT NULL,
                            url TEXT NOT NULL,
                            duration INTEGER DEFAULT 0,
                            thumbnail TEXT,
                            added_by_ip TEXT,
                            played_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                        )
                    """)
                    cursor.execute("""
                        CREATE INDEX IF NOT EXISTS idx_played_at ON play_history(played_at DESC)
                    """)
                    conn.commit()
            except Exception as e:
                logger.error(f"Failed to initialize history database: {e}")

    def add_to_history(self, track: dict) -> Optional[int]:
        """Inserts a played track into history."""
        if not track or not track.get("title") or not track.get("url"):
            return None

        with self.lock:
            try:
                with self._get_connection() as conn:
                    cursor = conn.cursor()
                    cursor.execute("""
                        INSERT INTO play_history (track_id, title, url, duration, thumbnail, added_by_ip)
                        VALUES (?, ?, ?, ?, ?, ?)
                    """, (
                        track.get("id"),
                        track.get("title"),
                        track.get("url"),
                        track.get("duration", 0),
                        track.get("thumbnail"),
                        track.get("added_by_ip", "system")
                    ))
                    conn.commit()
                    return cursor.lastrowid
            except Exception as e:
                logger.error(f"Failed to add track to history: {e}")
                return None

    def get_history(self, limit: int = 50, offset: int = 0) -> List[Dict]:
        """Retrieves history items ordered by played_at descending."""
        with self.lock:
            try:
                with self._get_connection() as conn:
                    cursor = conn.cursor()
                    cursor.execute("""
                        SELECT id, track_id, title, url, duration, thumbnail, added_by_ip, played_at
                        FROM play_history
                        ORDER BY id DESC
                        LIMIT ? OFFSET ?
                    """, (limit, offset))
                    rows = cursor.fetchall()
                    return [dict(row) for row in rows]
            except Exception as e:
                logger.error(f"Failed to fetch history: {e}")
                return []

    def delete_history_item(self, history_id: int, client_ip: str) -> Tuple[bool, str]:
        """Deletes a history item if the client IP matches the one who added it, or if client is localhost."""
        with self.lock:
            try:
                with self._get_connection() as conn:
                    cursor = conn.cursor()
                    cursor.execute("SELECT id, added_by_ip FROM play_history WHERE id = ?", (history_id,))
                    row = cursor.fetchone()
                    if not row:
                        return False, "History item not found."

                    added_by_ip = row["added_by_ip"]
                    if client_ip in ("127.0.0.1", "::1") or added_by_ip == client_ip:
                        cursor.execute("DELETE FROM play_history WHERE id = ?", (history_id,))
                        conn.commit()
                        return True, "History item deleted."
                    else:
                        return False, "Permission denied: You cannot delete this history item."
            except Exception as e:
                logger.error(f"Failed to delete history item {history_id}: {e}")
                return False, f"Database error: {e}"
