from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
import json
import base64
from io import BytesIO
import requests
from PIL import Image

HEADERS = {"User-Agent": "EpaperMusicDisplay/1.0 (contact@example.com)"}

def fetch_listenbrainz(username):
    url = f"https://listenbrainz.org{username}/playing-now"
    resp = requests.get(url, headers=HEADERS, timeout=8).json()
    listens = resp.get("payload", {}).get("listens", [])

    if not listens:
        return {"now_playing": False, "song": "", "artist": "", "bitmap": ""}

    meta = listens[0].get("track_metadata", {})
    song = meta.get("track_name", "Unknown")
    artist = meta.get("artist_name", "Unknown")

    # 1. Try Cover Art Archive via MusicBrainz Release ID
    mbid_map = meta.get("mbid_mapping", {})
    add_info = meta.get("additional_info", {})
    release_mbid = (
        mbid_map.get("caa_release_mbid")
        or mbid_map.get("release_mbid")
        or add_info.get("release_mbid")
    )

    img_bytes = None
    if release_mbid:
        caa_url = f"https://coverartarchive.org{release_mbid}/front-250"
        art_resp = requests.get(caa_url, headers=HEADERS, timeout=8)
        if art_resp.status_code == 200:
            img_bytes = art_resp.content

    # 2. Fallback to iTunes Search API if Cover Art Archive has no art
    if not img_bytes:
        q = requests.utils.quote(f"{artist} {song}")
        itunes = requests.get(
            f"https://apple.com{q}&entity=song&limit=1",
            timeout=8
        ).json()
        results = itunes.get("results", [])
        if results and "artworkUrl100" in results[0]:
            art_url = results[0]["artworkUrl100"].replace("100x100bb", "250x250bb")
            img_bytes = requests.get(art_url, timeout=8).content

    # 3. Resize & dither image to 122x122 1-bit bitmap (1952 bytes) for MicroPython
    bitmap_b64 = ""
    if img_bytes:
        img = Image.open(BytesIO(img_bytes)).convert("L")
        img = img.resize((122, 122))
        img = img.convert("1")  # Floyd-Steinberg dithering for crisp e-paper art
        raw_bytes = img.tobytes()  # 16 bytes/row * 122 rows = 1952 bytes
        bitmap_b64 = base64.b64encode(raw_bytes).decode("ascii")

    return {
        "now_playing": True,
        "song": song,
        "artist": artist,
        "bitmap": bitmap_b64
    }

class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        query = parse_qs(urlparse(self.path).query)
        user = query.get("user", [""])[0]
        try:
            data = fetch_listenbrainz(user) if user else {"now_playing": False}
        except Exception as e:
            data = {"now_playing": False, "error": str(e)}

        self.send_response(200)
        self.send_header("Content-type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode("utf-8"))
