#!/usr/bin/env python3
"""Crate Digger queue server.

Takes a shuffled list of YouTube video ids from the app, makes a private playlist in YouTube Music
with them in one call (no YouTube Data API quota), and returns a link that starts playing it.
It keeps the last KEEP playlists it made and deletes older ones, so your library does not fill up.

Endpoints (all JSON; the token goes in the X-Token header):
  GET  /health   no token needed. {"ok":true,"auth":true|false}
  GET  /check    token needed. Confirms the YouTube Music login still works.
  POST /queue    token needed. Body {"ids":["11charVideoId",...],"name":"Chill"} -> {"ok":true,"url":"...","count":N}

Settings come from environment variables (see docker-compose.yml and .env.example). The login file
(headers_auth.json) lives in /data and is never printed, logged or sent anywhere.
"""
import hmac, json, os, re, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = os.environ.get("QUEUE_TOKEN", "")
AUTH_FILE = os.environ.get("AUTH_FILE", "/data/headers_auth.json")
STATE_FILE = os.environ.get("STATE_FILE", "/data/state.json")
ALLOW_ORIGIN = os.environ.get("ALLOW_ORIGIN", "https://thisisntaron.github.io")
PORT = int(os.environ.get("PORT", "8099"))
KEEP = max(1, int(os.environ.get("KEEP", "2")))
MAX_IDS = int(os.environ.get("MAX_IDS", "50"))
VID = re.compile(r"^[A-Za-z0-9_-]{11}$")
LOCK = threading.Lock()
_yt = None


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def yt():
    """The YouTube Music client, made on first use so a missing login file does not stop the server starting."""
    global _yt
    if _yt is None:
        from ytmusicapi import YTMusic
        _yt = YTMusic(AUTH_FILE)
    return _yt


def load_state():
    try:
        with open(STATE_FILE) as f:
            s = json.load(f)
        return s if isinstance(s, dict) and isinstance(s.get("made"), list) else {"made": []}
    except Exception:
        return {"made": []}


def save_state(s):
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(s, f)
    os.replace(tmp, STATE_FILE)


def clean_ids(raw):
    out, seen = [], set()
    for v in raw if isinstance(raw, list) else []:
        v = str(v).strip()
        if VID.match(v) and v not in seen:
            seen.add(v)
            out.append(v)
    return out[:MAX_IDS]


def clean_name(raw):
    n = re.sub(r"[^A-Za-z0-9 _&'.-]+", "", str(raw or "")).strip()[:40]
    return ("Crate Digger " + n).strip() if n else "Crate Digger queue"


class AuthError(Exception):
    pass


def build_queue(ids, name):
    """Make the playlist, then trim old ones. Returns the playlist id."""
    with LOCK:
        try:
            pid = yt().create_playlist(name, "Made by Crate Digger. Safe to delete.", "PRIVATE", ids)
        except Exception as e:
            m = str(e).lower()
            if any(k in m for k in ("401", "403", "authenticat", "sign in", "cookie", "login", "unauthorized")):
                raise AuthError(str(e))
            raise
        if not isinstance(pid, str) or not pid:
            raise RuntimeError("YouTube Music did not make the playlist: %s" % (str(pid)[:200],))
        st = load_state()
        st["made"].append(pid)
        # keep the newest KEEP; the one before is what may still be playing, so it stays
        while len(st["made"]) > KEEP:
            old = st["made"].pop(0)
            try:
                yt().delete_playlist(old)
            except Exception as e:
                log("could not delete old queue", old, type(e).__name__)
        save_state(st)
        return pid


class H(BaseHTTPRequestHandler):
    server_version = "CrateQueue/1"

    def log_message(self, fmt, *args):  # no access log lines: they could hold ids
        pass

    def _cors(self):
        origin = self.headers.get("Origin", "")
        if origin and (origin == ALLOW_ORIGIN or ALLOW_ORIGIN == "*"):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Token")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Max-Age", "600")

    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self._cors()
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _authed(self):
        got = self.headers.get("X-Token", "")
        return bool(TOKEN) and hmac.compare_digest(got.encode(), TOKEN.encode())

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        if self.path.split("?")[0] == "/health":
            return self._send(200, {"ok": True, "auth": os.path.exists(AUTH_FILE)})
        if self.path.split("?")[0] == "/check":
            if not self._authed():
                return self._send(401, {"ok": False, "error": "token"})
            try:
                with LOCK:
                    yt().get_library_playlists(limit=1)
                return self._send(200, {"ok": True})
            except Exception as e:
                log("check failed", type(e).__name__)
                return self._send(401, {"ok": False, "error": "auth"})
        self._send(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        if self.path.split("?")[0] != "/queue":
            return self._send(404, {"ok": False, "error": "not found"})
        if not self._authed():
            return self._send(401, {"ok": False, "error": "token"})
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if n <= 0 or n > 20000:
                return self._send(400, {"ok": False, "error": "bad body"})
            data = json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:
            return self._send(400, {"ok": False, "error": "bad body"})
        ids = clean_ids(data.get("ids"))
        if len(ids) < 2:
            return self._send(400, {"ok": False, "error": "no songs"})
        try:
            pid = build_queue(ids, clean_name(data.get("name")))
        except AuthError:
            log("login rejected")
            return self._send(401, {"ok": False, "error": "auth"})
        except Exception as e:
            log("queue failed", type(e).__name__, str(e)[:160])
            return self._send(502, {"ok": False, "error": "youtube"})
        log("queue made", len(ids), "songs")
        self._send(200, {"ok": True, "count": len(ids), "playlist": pid,
                         "url": "https://music.youtube.com/watch?v=%s&list=%s" % (ids[0], pid)})


def main():
    if not TOKEN or len(TOKEN) < 12:
        sys.exit("Set QUEUE_TOKEN (at least 12 characters) in .env")
    if not os.path.exists(AUTH_FILE):
        log("no login file at", AUTH_FILE, "yet: add it, then restart (see server/README.md)")
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), H)
    log("listening on", PORT)
    srv.serve_forever()


if __name__ == "__main__":
    main()
