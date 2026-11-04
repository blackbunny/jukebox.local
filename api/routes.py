import asyncio
import logging
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request, HTTPException, Query
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
import yt_dlp

from core.queue_manager import QueueManager
from core.audio_player import AudioPlayer
from core.history_manager import HistoryManager
from core.playlist_fetcher import fetch_default_playlist, fetch_playlist_tracks, parse_youtube_url

logger = logging.getLogger("JukeboxAPI")

# Initialize global Queue Manager & History Manager
queue_manager = QueueManager()
history_manager = HistoryManager()

# WebSocket Connection Manager
class ConnectionManager:
    def __init__(self):
        self.active_connections: list[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)
        # Push initial state upon connection
        await self.send_personal_message(queue_manager.get_state(), websocket)
        logger.info(f"WebSocket client connected. Total clients: {len(self.active_connections)}")

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)
            logger.info(f"WebSocket client disconnected. Total clients: {len(self.active_connections)}")

    async def send_personal_message(self, message: dict, websocket: WebSocket):
        try:
            await websocket.send_json(message)
        except Exception as e:
            logger.error(f"Error sending direct WebSocket message: {e}")

    async def broadcast(self, message: dict):
        for connection in self.active_connections:
            try:
                await connection.send_json(message)
            except Exception:
                # Connection might be stale, skip it; disconnect will cleanup
                pass

manager = ConnectionManager()

# Global event loop reference to broadcast state updates from thread-safe contexts
loop = None

def broadcast_state():
    """Triggers an async broadcast of the current queue state."""
    global loop
    if loop is not None:
        asyncio.run_coroutine_threadsafe(manager.broadcast(queue_manager.get_state()), loop)

# Initialize Audio Player with references to Queue Manager, state broadcaster callback and History Manager
audio_player = AudioPlayer(queue_manager, broadcast_state, history_manager=history_manager)

# API App Instance
app = FastAPI(title="Jukebox-Local")

# Setup Template Engine
templates = Jinja2Templates(directory="templates")

# Request Pydantic models
class AddTrackRequest(BaseModel):
    url: str
    title: str
    duration: int
    play_next: bool = False
    thumbnail: str | None = None

class ImportPlaylistRequest(BaseModel):
    url: str
    target: str = "radio"  # "radio" or "queue"

class PlayRadioTrackRequest(BaseModel):
    index: int | None = None
    url: str | None = None

def search_youtube(query: str, page: int = 1, limit: int = 15) -> list[dict]:
    """Uses yt-dlp to search YouTube with pagination and return a lightweight list of results."""
    # Ensure sane boundaries
    page = max(1, page)
    limit = max(1, min(50, limit))
    fetch_count = page * limit
    offset = (page - 1) * limit

    ydl_opts = {
        'default_search': 'ytsearch',
        'max_downloads': 0,
        'extract_flat': True,
        'skip_download': True,
        'quiet': True,
        'no_warnings': True,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        try:
            info = ydl.extract_info(f"ytsearch{fetch_count}:{query}", download=False)
            results = []
            if info and 'entries' in info:
                entries = list(info['entries'])[offset:fetch_count]
                for entry in entries:
                    if entry:
                        results.append({
                            "id": entry.get("id"),
                            "title": entry.get("title"),
                            "url": f"https://www.youtube.com/watch?v={entry.get('id')}",
                            "duration": int(entry.get("duration") or 0),
                            "thumbnail": f"https://img.youtube.com/vi/{entry.get('id')}/mqdefault.jpg",
                        })
            return results
        except Exception as e:
            logger.error(f"YouTube search failed for '{query}': {e}")
            return []

@app.on_event("startup")
async def startup_event():
    """Saves the running asyncio loop context so background threads can broadcast updates."""
    global loop
    loop = asyncio.get_running_loop()

@app.get("/", response_class=HTMLResponse)
async def get_dashboard(request: Request):
    """Serves the main application SPA dashboard."""
    client_ip = request.client.host if request.client else "127.0.0.1"
    return templates.TemplateResponse(request=request, name="index.html", context={"client_ip": client_ip})

@app.get("/search")
async def search_tracks(
    q: str = Query(..., min_length=1),
    page: int = Query(1, ge=1),
    limit: int = Query(15, ge=1, le=50)
):
    """Searches YouTube or parses YouTube playlist/video URLs directly."""
    kind, ident, norm_url = parse_youtube_url(q)
    if kind == "playlist":
        # Query is a YouTube playlist URL or ID
        title, tracks = await asyncio.to_thread(fetch_playlist_tracks, norm_url, 100)
        return {
            "is_playlist": True,
            "playlist_title": title,
            "playlist_url": norm_url,
            "total_entries": len(tracks),
            "results": tracks,
            "page": 1,
            "limit": len(tracks),
            "has_more": False
        }
    elif kind == "video":
        # Query is a direct YouTube video URL
        title, tracks = await asyncio.to_thread(fetch_playlist_tracks, norm_url, 1)
        return {
            "is_playlist": False,
            "is_direct_video": True,
            "results": tracks,
            "page": 1,
            "limit": len(tracks),
            "has_more": False
        }
    else:
        # Standard keyword search
        results = await asyncio.to_thread(search_youtube, q, page=page, limit=limit)
        return {
            "is_playlist": False,
            "results": results,
            "page": page,
            "limit": limit,
            "has_more": len(results) == limit
        }

@app.get("/history")
async def get_history(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0)
):
    """Retrieves playback history stored in SQLite."""
    items = history_manager.get_history(limit=limit, offset=offset)
    return {"history": items}

@app.delete("/history/{history_id}")
async def delete_history_item(history_id: int, request: Request):
    """Deletes a history item if added by requesting client's IP or if client is localhost."""
    client_ip = request.client.host if request.client else "127.0.0.1"
    success, message = history_manager.delete_history_item(history_id, client_ip)
    if not success:
        raise HTTPException(status_code=403, detail=message)
    return {"success": True, "message": message}

@app.post("/queue/add")
async def add_track(payload: AddTrackRequest, request: Request):
    """Adds a track to the active queue."""
    client_ip = request.client.host if request.client else "127.0.0.1"
    success, track, message = queue_manager.add_track(
        title=payload.title,
        url=payload.url,
        duration=payload.duration,
        added_by_ip=client_ip,
        play_next=payload.play_next,
        thumbnail=payload.thumbnail
    )
    if not success:
        raise HTTPException(status_code=400, detail=message)
    broadcast_state()
    return {"success": True, "track": track, "message": message}

@app.delete("/queue/remove/{track_id}")
async def remove_track(track_id: str, request: Request):
    """Removes a track from the queue. Restricts action using requesting client's IP."""
    client_ip = request.client.host if request.client else "127.0.0.1"
    success, message = queue_manager.remove_track(track_id, client_ip)
    if not success:
        raise HTTPException(status_code=403, detail=message)
    broadcast_state()
    return {"success": True, "message": message}

@app.post("/player/skip")
async def skip_track():
    """Triggers skip logic on the audio player."""
    audio_player.skip()
    return {"success": True}

@app.post("/player/toggle")
async def toggle_player():
    """Toggles playback between playing and paused."""
    is_playing = audio_player.toggle_play()
    return {"success": True, "is_playing": is_playing}

@app.post("/player/volume")
async def set_player_volume(volume: int = Query(..., ge=0, le=100)):
    """Sets the player volume."""
    audio_player.set_volume(volume)
    return {"success": True, "volume": volume}

@app.post("/player/radio/play")
async def play_radio_track(payload: PlayRadioTrackRequest):
    """Directly plays a specific track from the fallback radio playlist."""
    track = queue_manager.select_fallback_track(index=payload.index, url=payload.url)
    if not track:
        raise HTTPException(status_code=404, detail="Track not found in radio playlist.")
    audio_player.skip()
    return {"success": True, "track": track}

@app.post("/playlist/reload")
@app.post("/playlist/refresh")
async def reload_playlist():
    """Re-fetches the default YouTube playlist and updates fallback tracks while retaining custom tracks."""
    logger.info("Manual reload of default playlist triggered...")
    tracks = await asyncio.to_thread(fetch_default_playlist)
    if tracks:
        total = queue_manager.set_fallback_playlist(tracks)
        broadcast_state()
        logger.info(f"Successfully reloaded fallback playlist with {total} total tracks.")
        return {
            "success": True,
            "count": total,
            "message": f"Successfully reloaded radio playlist ({total} total tracks)."
        }
    else:
        logger.error("Failed to fetch tracks from default playlist during reload.")
        raise HTTPException(status_code=500, detail="Failed to fetch tracks from default playlist.")


@app.delete("/playlist/radio")
async def remove_radio_track(url: str = Query(...)):
    """Removes a custom track from the fallback radio rotation."""
    success, message = queue_manager.remove_fallback_track(url)
    if not success:
        raise HTTPException(status_code=404, detail=message)
    broadcast_state()
    return {"success": True, "message": message}


@app.post("/playlist/import")
async def import_playlist(payload: ImportPlaylistRequest, request: Request):
    """
    Imports a YouTube playlist or video URL into either the fallback radio playlist or collaborative queue.
    """
    client_ip = request.client.host if request.client else "127.0.0.1"
    url = payload.url.strip()
    if not url:
        raise HTTPException(status_code=400, detail="URL cannot be empty.")

    logger.info(f"Importing playlist from URL: {url} (Target: {payload.target})")
    title, tracks = await asyncio.to_thread(fetch_playlist_tracks, url, 300)
    if not tracks:
        raise HTTPException(status_code=400, detail="No playable tracks found at this URL.")

    if payload.target == "queue":
        added, total = queue_manager.add_multiple_tracks(tracks, client_ip)
        broadcast_state()
        return {
            "success": True,
            "target": "queue",
            "playlist_title": title,
            "added_count": added,
            "total_count": total,
            "message": f"Added {added} tracks from '{title}' to Queue."
        }
    else:
        added, total = queue_manager.append_fallback_playlist(tracks, client_ip=client_ip)
        broadcast_state()
        return {
            "success": True,
            "target": "radio",
            "playlist_title": title,
            "added_count": added,
            "total_count": total,
            "message": f"Added {added} tracks from '{title}' to Radio playlist (Total: {total})."
        }


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """WebSocket route for real-time queue states synchronization."""
    await manager.connect(websocket)
    try:
        while True:
            # Maintain connection alive, ignore incoming frame payloads
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)
