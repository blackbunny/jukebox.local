# Changelog

All notable changes to this project will be documented in this file.

## [Unreleased] - 2026-09-03

### Added
- **SQLite-Backed Playback History (`core/history_manager.py`, `core/audio_player.py`, `api/routes.py`):**
  - Integrated SQLite database (`history.db`) to log user-requested tracks as soon as they start playing (automatic radio/fallback tracks are excluded).
  - Added `GET /history` endpoint to retrieve recently played tracks with pagination and timestamps.
  - Added `DELETE /history/{history_id}` endpoint with IP-based permission validation (allowing users to delete only tracks they added, with localhost admin override).
  - Added dedicated **History** tab in the web UI allowing users to view played tracks, delete their own entries, and re-queue any track with `+ Add`.
- **Search Pagination & Dynamic Limit (`api/routes.py`, `templates/index.html`):**
  - Upgraded `/search` endpoint to support `page` and `limit` query parameters.
  - Added "Load More Results" pagination support to the frontend search results panel.
- **Tab Navigation in Web Dashboard (`templates/index.html`):**
  - Added clean tabbed navigation for `Queue`, `History`, and `Radio` (Fallback playlist) with live badge counters.
- **Queue Duplicate Prevention (`core/queue_manager.py`, `api/routes.py`):**
  - Added duplicate track validation preventing identical tracks from being queued multiple times while already playing or waiting in the active queue.
  - Simplified track addition UI in Search and History to a single streamlined **`+ Add`** button with toast notifications.

## [Unreleased] - 2026-08-18

### Fixed
- **YouTube 403 Forbidden & Rapid Skip Issue (`core/audio_player.py`):**
  - Added `extractor_args={'youtube': {'player_client': ['android', 'ios']}}` to `yt-dlp` in `resolve_stream_url`. This resolves YouTube's stream URL access block (HTTP 403) when played back via VLC.
  - Added loop throttling and safety delay to prevent rapid-fire track skipping during transient stream extraction/playback errors.

### Added
- **Default Playlist Shuffle Mode (`core/queue_manager.py`):**
  - Fallback/default playlist is now randomly shuffled upon initial load and refresh.
  - The fallback playlist is automatically re-shuffled after cycling through all tracks to ensure varied playback order without repeating the same sequence.
