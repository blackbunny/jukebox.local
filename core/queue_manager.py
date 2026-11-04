import logging
import random
import sqlite3
import threading
import uuid

from core.playlist_fetcher import fetch_default_playlist

logger = logging.getLogger("JukeboxQueueManager")

class QueueManager:
    def __init__(self, db_path: str = "history.db"):
        self.db_path = db_path
        self.lock = threading.Lock()
        self.active_track = None
        self.immediate_track = None  # Immediate track to play on next get_next_track()
        self.queue = []  # List of upcoming user-added tracks
        self.fallback_playlist = []  # Fallback playlist loaded from config + custom additions
        self.fallback_index = 0
        self.last_track_source = None  # Track whether last played track was from 'queue' or 'fallback'
        self.is_playing = False
        self.progress = 0  # In seconds
        self.duration = 0  # In seconds
        self.volume = 70  # Default volume level (0-100)
        self._init_radio_db()

    def _init_radio_db(self):
        """Initializes persistent custom radio tracks table in SQLite."""
        try:
            with sqlite3.connect(self.db_path, check_same_thread=False) as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS custom_radio_tracks (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        title TEXT NOT NULL,
                        url TEXT NOT NULL UNIQUE,
                        duration INTEGER DEFAULT 0,
                        thumbnail TEXT,
                        added_by_ip TEXT,
                        added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                cursor.execute("""
                    CREATE INDEX IF NOT EXISTS idx_custom_radio_url ON custom_radio_tracks(url)
                """)
                conn.commit()
        except Exception as e:
            logger.error(f"Failed to initialize custom radio database: {e}")

    def get_custom_radio_tracks(self) -> list[dict]:
        """Retrieves user-added custom radio tracks from SQLite."""
        try:
            with sqlite3.connect(self.db_path, check_same_thread=False) as conn:
                conn.row_factory = sqlite3.Row
                cursor = conn.cursor()
                cursor.execute("SELECT title, url, duration, thumbnail, added_by_ip FROM custom_radio_tracks ORDER BY id ASC")
                rows = cursor.fetchall()
                return [
                    {
                        "title": row["title"],
                        "url": row["url"],
                        "duration": int(row["duration"] or 0),
                        "thumbnail": row["thumbnail"],
                        "added_by_ip": row["added_by_ip"] or "user",
                        "is_custom": True,
                    }
                    for row in rows
                ]
        except Exception as e:
            logger.error(f"Failed to load custom radio tracks: {e}")
            return []

    def set_fallback_playlist(self, tracks: list[dict]) -> int:
        """
        Sets the fallback playlist tracks fetched at startup or reload.
        Combines fetched default playlist tracks with persistent custom radio tracks from SQLite.
        Returns total count of merged tracks.
        """
        custom_tracks = self.get_custom_radio_tracks()

        formatted_defaults = []
        for t in tracks:
            url = t.get("url")
            if url:
                formatted_defaults.append({
                    "title": t.get("title") or "YouTube Track",
                    "url": url,
                    "duration": int(t.get("duration") or 0),
                    "thumbnail": t.get("thumbnail"),
                    "added_by_ip": "system",
                    "is_custom": False,
                })

        # Merge defaults and persistent custom tracks without duplicate URLs
        existing_urls = {t["url"] for t in formatted_defaults}
        merged = list(formatted_defaults)
        for ct in custom_tracks:
            if ct.get("url") and ct["url"] not in existing_urls:
                merged.append(ct)
                existing_urls.add(ct["url"])

        shuffled = list(merged)
        random.shuffle(shuffled)
        with self.lock:
            self.fallback_playlist = shuffled
            self.fallback_index = 0
            return len(self.fallback_playlist)

    def append_fallback_playlist(self, tracks: list[dict], client_ip: str = "user", shuffle: bool = True) -> tuple[int, int]:
        """
        Appends new tracks to the fallback/radio playlist, persisting them in SQLite,
        and avoiding duplicate URLs.
        Returns: (added_count, total_count)
        """
        with self.lock:
            existing_urls = {t.get("url") for t in self.fallback_playlist}
            new_tracks = []
            for t in tracks:
                url = t.get("url")
                if url and url not in existing_urls:
                    track_obj = {
                        "title": t.get("title") or "YouTube Track",
                        "url": url,
                        "duration": int(t.get("duration") or 0),
                        "thumbnail": t.get("thumbnail"),
                        "added_by_ip": client_ip,
                        "is_custom": True,
                    }
                    new_tracks.append(track_obj)
                    existing_urls.add(url)

            if new_tracks:
                # Persist to SQLite
                try:
                    with sqlite3.connect(self.db_path, check_same_thread=False) as conn:
                        cursor = conn.cursor()
                        cursor.executemany("""
                            INSERT OR IGNORE INTO custom_radio_tracks (title, url, duration, thumbnail, added_by_ip)
                            VALUES (?, ?, ?, ?, ?)
                        """, [
                            (t["title"], t["url"], t["duration"], t["thumbnail"], t["added_by_ip"])
                            for t in new_tracks
                        ])
                        conn.commit()
                except Exception as e:
                    logger.error(f"Failed to persist custom radio tracks: {e}")

                self.fallback_playlist.extend(new_tracks)
                if shuffle:
                    # If radio index is at or past the end, or was previously empty, reshuffle
                    if not self.fallback_playlist or self.fallback_index >= len(self.fallback_playlist) or len(self.fallback_playlist) == len(new_tracks):
                        random.shuffle(self.fallback_playlist)
                        self.fallback_index = 0

            return len(new_tracks), len(self.fallback_playlist)

    def remove_fallback_track(self, url: str) -> tuple[bool, str]:
        """
        Removes a custom track from both SQLite and the active in-memory radio playlist.
        """
        with self.lock:
            # Delete from SQLite custom tracks
            try:
                with sqlite3.connect(self.db_path, check_same_thread=False) as conn:
                    cursor = conn.cursor()
                    cursor.execute("DELETE FROM custom_radio_tracks WHERE url = ?", (url,))
                    conn.commit()
            except Exception as e:
                logger.error(f"Failed to delete custom radio track from DB: {e}")

            # Remove from in-memory playlist
            initial_count = len(self.fallback_playlist)
            self.fallback_playlist = [t for t in self.fallback_playlist if t.get("url") != url]
            if len(self.fallback_playlist) < initial_count:
                if self.fallback_playlist and self.fallback_index >= len(self.fallback_playlist):
                    self.fallback_index = 0
                return True, "Track removed from radio playlist."
            return False, "Track not found in radio playlist."

    def add_track(self, title: str, url: str, duration: int, added_by_ip: str, play_next: bool = False, thumbnail: str = None) -> tuple[bool, dict | None, str]:
        """Adds a track to the dynamic queue, preventing duplicate additions."""
        with self.lock:
            # Check if this track is currently active/playing
            if self.active_track and self.active_track.get("url") == url:
                return False, None, "This track is currently playing."

            # Check if this track is already in the upcoming queue
            for q_track in self.queue:
                if q_track.get("url") == url:
                    return False, None, "This track is already in the queue."

            track = {
                "id": uuid.uuid4().hex,
                "title": title,
                "url": url,
                "duration": duration,
                "added_by_ip": added_by_ip,
                "thumbnail": thumbnail,
            }
            if play_next:
                # Insert at the beginning of the upcoming queue
                self.queue.insert(0, track)
            else:
                self.queue.append(track)
            return True, track, "Track added to queue."

    def add_multiple_tracks(self, tracks: list[dict], added_by_ip: str) -> tuple[int, int]:
        """
        Adds multiple tracks to the collaborative queue, skipping duplicates currently active or queued.
        Returns: (added_count, total_queue_length)
        """
        with self.lock:
            active_url = self.active_track.get("url") if self.active_track else None
            queued_urls = {q.get("url") for q in self.queue}
            added = 0
            for t in tracks:
                url = t.get("url")
                if not url or url == active_url or url in queued_urls:
                    continue
                track = {
                    "id": uuid.uuid4().hex,
                    "title": t.get("title") or "YouTube Track",
                    "url": url,
                    "duration": int(t.get("duration") or 0),
                    "added_by_ip": added_by_ip,
                    "thumbnail": t.get("thumbnail"),
                }
                self.queue.append(track)
                queued_urls.add(url)
                added += 1
            return added, len(self.queue)

    def remove_track(self, track_id: str, client_ip: str) -> tuple[bool, str]:
        """
        Removes a track from the queue, verifying ownership by IP address.
        Allow localhost (127.0.0.1) full administrative control.
        """
        with self.lock:
            for idx, track in enumerate(self.queue):
                if track["id"] == track_id:
                    # Validate ownership
                    if track["added_by_ip"] == client_ip or client_ip in ("127.0.0.1", "::1"):
                        self.queue.pop(idx)
                        return True, "Track removed from queue."
                    else:
                        return False, "Permission denied: You did not add this track."
            return False, "Track not found in queue."

    def select_fallback_track(self, index: int | None = None, url: str | None = None) -> dict | None:
        """
        Selects a specific track from the fallback/radio playlist to play immediately.
        Sets self.immediate_track and updates self.fallback_index to continue after this track.
        """
        with self.lock:
            if not self.fallback_playlist:
                return None

            selected_idx = None
            if index is not None and 0 <= index < len(self.fallback_playlist):
                selected_idx = index
            elif url:
                for i, t in enumerate(self.fallback_playlist):
                    if t.get("url") == url:
                        selected_idx = i
                        break

            if selected_idx is None:
                return None

            track = self.fallback_playlist[selected_idx]
            # Advance fallback_index so following playback continues naturally
            self.fallback_index = (selected_idx + 1) % len(self.fallback_playlist)

            self.immediate_track = {
                "id": f"fallback-{uuid.uuid4().hex[:8]}",
                "title": track["title"],
                "url": track["url"],
                "duration": track.get("duration", 0),
                "added_by_ip": track.get("added_by_ip", "system"),
                "thumbnail": track.get("thumbnail"),
                "is_custom": track.get("is_custom", False),
            }
            return self.immediate_track

    def get_next_track(self) -> dict | None:
        """
        Pops the next track from immediate_track, queue, or fallback playlist.
        Before starting/restarting the fallback playlist (e.g. after user queue finishes,
        when default list loops back to index 0, or if fallback list is empty),
        re-fetches the default playlist from YouTube.
        """
        needs_refresh = False

        with self.lock:
            # 1. Check for directly requested immediate track (e.g. from radio play button)
            if self.immediate_track:
                self.active_track = self.immediate_track
                self.immediate_track = None
                self.last_track_source = "fallback"
                self.progress = 0
                self.duration = self.active_track.get("duration", 0)
                return self.active_track

            # 2. Check collaborative user queue
            if self.queue:
                self.active_track = self.queue.pop(0)
                self.last_track_source = "queue"
                self.progress = 0
                self.duration = self.active_track.get("duration", 0)
                return self.active_track

            # User queue is empty. Only fetch default playlist if fallback_playlist is completely empty!
            # If fallback_playlist already has tracks (including user added ones), do not wipe them out.
            if not self.fallback_playlist:
                needs_refresh = True

        # Fetch playlist outside lock to avoid blocking API requests during network call
        if needs_refresh:
            new_tracks = fetch_default_playlist()
            if new_tracks:
                self.set_fallback_playlist(new_tracks)

        with self.lock:
            # Check user queue again in case a new track was added while fetching
            if self.queue:
                self.active_track = self.queue.pop(0)
                self.last_track_source = "queue"
            elif self.fallback_playlist:
                if self.fallback_index >= len(self.fallback_playlist):
                    random.shuffle(self.fallback_playlist)
                    self.fallback_index = 0
                track = self.fallback_playlist[self.fallback_index]
                self.fallback_index = (self.fallback_index + 1) % len(self.fallback_playlist)
                self.active_track = {
                    "id": f"fallback-{uuid.uuid4().hex[:8]}",
                    "title": track["title"],
                    "url": track["url"],
                    "duration": track.get("duration", 0),
                    "added_by_ip": track.get("added_by_ip", "system"),
                    "thumbnail": track.get("thumbnail"),
                    "is_custom": track.get("is_custom", False),
                }
                self.last_track_source = "fallback"
            else:
                self.active_track = None

            if self.active_track:
                self.progress = 0
                self.duration = self.active_track.get("duration", 0)
            return self.active_track

    def update_progress(self, progress: int):
        """Updates the current track playback progress."""
        with self.lock:
            self.progress = progress

    def set_playing_state(self, is_playing: bool):
        """Sets whether the player is active or paused."""
        with self.lock:
            self.is_playing = is_playing

    def set_volume(self, volume: int):
        """Updates the player volume."""
        with self.lock:
            self.volume = volume

    def get_state(self) -> dict:
        """Returns the complete serialized state of the queue and player."""
        with self.lock:
            return {
                "active_track": self.active_track,
                "queue": self.queue,
                "is_playing": self.is_playing,
                "progress": self.progress,
                "duration": self.duration,
                "fallback_count": len(self.fallback_playlist),
                "fallback_playlist": self.fallback_playlist,
                "fallback_index": self.fallback_index,
                "volume": self.volume,
            }
