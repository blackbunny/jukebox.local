import logging
from urllib.parse import urlparse, parse_qs
import yt_dlp
from config import settings

logger = logging.getLogger("JukeboxPlaylistFetcher")

def parse_youtube_url(url_or_query: str) -> tuple[str, str | None, str]:
    """
    Parses a string and determines if it is a YouTube playlist URL, video URL, or plain search query.
    Returns: (kind, identifier, normalized_url)
    kind: 'playlist' | 'video' | 'search'
    """
    if not url_or_query:
        return 'search', None, ''
    
    s = url_or_query.strip()
    if s.startswith(('http://', 'https://')):
        try:
            parsed = urlparse(s)
            qs = parse_qs(parsed.query)
            if 'list' in qs:
                plist_id = qs['list'][0]
                return 'playlist', plist_id, f"https://www.youtube.com/playlist?list={plist_id}"
            if 'v' in qs:
                vid = qs['v'][0]
                return 'video', vid, f"https://www.youtube.com/watch?v={vid}"
            if 'youtu.be' in parsed.netloc:
                vid = parsed.path.lstrip('/')
                if vid:
                    return 'video', vid, f"https://www.youtube.com/watch?v={vid}"
        except Exception as e:
            logger.warning(f"URL parse error for '{url_or_query}': {e}")
    elif s.startswith('PL') and len(s) >= 10 and ' ' not in s:
        return 'playlist', s, f"https://www.youtube.com/playlist?list={s}"

    return 'search', None, s

def fetch_playlist_tracks(url: str, max_entries: int = 300) -> tuple[str, list[dict]]:
    """
    Extracts tracks from a YouTube playlist or video URL.
    Returns: (title, list_of_tracks)
    """
    kind, ident, norm_url = parse_youtube_url(url)
    target_url = norm_url if kind in ('playlist', 'video') else url

    ydl_opts = {
        'extract_flat': True,
        'skip_download': True,
        'quiet': True,
        'no_warnings': True,
        'playlist_items': f'1-{max_entries}',
    }
    tracks = []
    title = "YouTube Playlist"
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(target_url, download=False)
            if info:
                title = info.get("title") or title
                if 'entries' in info and info['entries']:
                    for entry in info['entries']:
                        if entry and entry.get('id'):
                            tracks.append({
                                "title": entry.get("title") or "YouTube Track",
                                "url": f"https://www.youtube.com/watch?v={entry.get('id')}",
                                "duration": int(entry.get("duration") or 0),
                                "thumbnail": entry.get("thumbnail") or f"https://img.youtube.com/vi/{entry.get('id')}/mqdefault.jpg",
                            })
                elif info.get("id"):
                    tracks.append({
                        "title": info.get("title") or "YouTube Track",
                        "url": f"https://www.youtube.com/watch?v={info.get('id')}",
                        "duration": int(info.get("duration") or 0),
                        "thumbnail": info.get("thumbnail") or f"https://img.youtube.com/vi/{info.get('id')}/mqdefault.jpg",
                    })
    except Exception as e:
        logger.warning(f"Failed to extract info from {target_url}: {e}")

    return title, tracks

def fetch_default_playlist() -> list[dict]:
    """
    Fetches tracks from the default YouTube playlist URL defined in settings.
    Falls back to a search query if fetching the playlist fails.
    """
    _, tracks = fetch_playlist_tracks(settings.DEFAULT_PLAYLIST_URL)

    # If playlist was empty or failed, fetch a fallback list via search
    if not tracks:
        fallback_query = "ytsearch10:lofi study beats"
        logger.info(f"Seeding fallback playlist via search query: {fallback_query}")
        try:
            ydl_opts = {
                'extract_flat': True,
                'skip_download': True,
                'quiet': True,
                'no_warnings': True,
            }
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(fallback_query, download=False)
                if info and 'entries' in info:
                    for entry in info['entries']:
                        if entry and entry.get('id'):
                            tracks.append({
                                "title": entry.get("title") or "YouTube Track",
                                "url": f"https://www.youtube.com/watch?v={entry.get('id')}",
                                "duration": int(entry.get("duration") or 0),
                                "thumbnail": entry.get("thumbnail") or f"https://img.youtube.com/vi/{entry.get('id')}/mqdefault.jpg",
                            })
        except Exception as search_err:
            logger.error(f"Error seeding fallback playlist via search: {search_err}")

    return tracks
