# Changelog

All notable changes to this project will be documented in this file.

## [Unreleased] - 2026-12-11

### Fixed
- **Double skip / songs skipping (`core/audio_player.py`):** `skip()` no longer calls `player.stop()` from the API thread; it only raises the flag and the playback loop stops the player. Previously the late `stop()` killed the newly started track, so two songs were skipped.
- **Every track failing to resolve (`core/audio_player.py`):** Removed the forced `android`/`ios` yt-dlp player clients; YouTube now returns no audio formats for them ("Requested format is not available"), which made the player skip through the whole radio list. Default clients work.
- **VLC HTTP 403 on streams (`core/audio_player.py`):** googlevideo URLs from the only working yt-dlp client (android_vr) return 403 unless a `Range` header is sent, which VLC doesn't do, so every track ended after ~1s. Tracks are now downloaded by yt-dlp into a temp cache (`jukebox_cache`) and played as local files; old cache files are removed when the next track starts.
- **Outdated yt-dlp (deployment note):** yt-dlp 2026.06.09 got HTTP 403 on every download; upgrading to 2026.12.06 fixed it. `requirements.txt` only pins `>=`, so run `pip install -U yt-dlp` regularly.
- **Crackle in first seconds of each track (`core/audio_player.py`):** Set volume before `play()` (network buffer options are moot now that tracks play from local files, which also removes start-up stutter caused by network underruns).

## [Unreleased] - 2026-11-04

### Added
- **Direct Play from Radio Playlist (`core/queue_manager.py`, `core/audio_player.py`, `api/routes.py`, `templates/index.html`):**
  - Added `select_fallback_track()` in `QueueManager` to allow immediately playing any chosen track from the fallback radio rotation while smoothly continuing subsequent radio playback.
  - Added `POST /player/radio/play` endpoint to immediately switch audio player playback to the selected radio track.
  - Added dedicated play/pause action buttons to each track in the **Default Radio Playlist** tab (with live state highlighting and pause/play toggle for the currently playing track), while keeping the standard collaborative queue untouched without play buttons.

### Fixed
- **Radio Custom Tracks Persistence & Safe Reload (`core/queue_manager.py`, `api/routes.py`, `templates/index.html`):**
  - Fixed an issue where clicking "Reload" on the Default Radio Playlist tab wiped out all user-added tracks by resetting the rotation back to only the default YouTube playlist.
  - Added SQLite persistence (`custom_radio_tracks` table in `history.db`) for all custom songs and playlists added to the radio rotation, ensuring they survive reloads, service restarts, and app reboots.
  - Updated `set_fallback_playlist()` to automatically merge newly fetched default YouTube playlist tracks with persistent custom tracks without duplicates.
  - Added `DELETE /playlist/radio` endpoint allowing users to remove custom tracks from the background radio pool.
  - Added visual distinction in the web dashboard for "User Added" vs "Default Radio" tracks, along with a one-click trash button to remove custom radio tracks.

### Added
- **YouTube Playlist & Video Import (`core/playlist_fetcher.py`, `core/queue_manager.py`, `api/routes.py`, `templates/index.html`):**
  - Added `parse_youtube_url()` and `fetch_playlist_tracks()` to extract all entries from any YouTube playlist URL or direct video URL.
  - Added `append_fallback_playlist()` to `QueueManager` to append new playlist tracks into the continuous background radio pool while automatically filtering duplicate URLs.
  - Added `add_multiple_tracks()` to `QueueManager` to bulk-add playlist tracks to the collaborative playback queue.
  - Added `POST /playlist/import` endpoint allowing clients to import a YouTube playlist into either `radio` (fallback rotation) or `queue` (collaborative queue).
  - Enhanced `GET /search` to automatically detect YouTube playlist and video URLs: when a playlist URL is detected, it returns playlist metadata and entries directly instead of performing a text search.
  - Added a dedicated **Playlist Import Banner** in the search results panel with one-click **"Add to Radio"** and **"Add to Queue"** buttons, alongside individual track addition buttons.
  - Added an inline **"Add to Radio"** input bar in the **Default Radio Playlist** tab allowing users to directly paste a playlist or video link and append it to the active radio rotation with instant WebSocket updates.

### Changed
- **Radio Playlist Loop Reshuffle (`core/queue_manager.py`):**
  - Updated `get_next_track()` so that user-added tracks in the fallback radio playlist are preserved and reshuffled when the list cycles, preventing them from being wiped out by startup default playlist re-fetches.

### Added
- **Manual Default Playlist Reload (`api/routes.py`, `templates/index.html`):**
  - Added `POST /playlist/reload` and `POST /playlist/refresh` endpoints that asynchronously re-fetch tracks from YouTube using `fetch_default_playlist`, update the fallback playlist in `QueueManager`, and broadcast the updated state to all connected WebSocket clients in real time.
  - Added a dedicated **Reload** button with spinning animation, loading feedback, and toast notifications to the Default Radio Playlist tab header in the web interface.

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
