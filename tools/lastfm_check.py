#!/usr/bin/env python3
"""Crate Digger: is my Last.fm key still allowed to do what the genre tools need?

Last.fm now requires a Pro subscription for some API calls on your own key (December 2026).
This tries the calls the genre tools use plus the similar-artists call, and says which work.
The key is read from ~/.lastfm_key and is never printed.

  python3 lastfm_check.py
"""
import json, os, re, urllib.error, urllib.parse, urllib.request

KEY_FILE = os.path.join(os.path.expanduser("~"), ".lastfm_key")
TESTS = [("artist.gettoptags", {"artist": "Radiohead"}, "genre lookup by artist (spotify_enrich.py, genre_lookup.py)"),
         ("track.gettoptags", {"artist": "Radiohead", "track": "Creep"}, "genre lookup by song (genre_lookup.py fallback)"),
         ("artist.getsimilar", {"artist": "Radiohead", "limit": 3}, "similar artists (not used any more)")]


def main():
    try:
        key = open(KEY_FILE).read().strip().strip("\"'")
    except OSError:
        raise SystemExit("No ~/.lastfm_key found. Copy your key, then run:  pbpaste > ~/.lastfm_key")
    if not re.fullmatch(r"[0-9a-fA-F]{32}", key):
        raise SystemExit("~/.lastfm_key has %d characters, a Last.fm key has 32." % len(key))
    for method, extra, what in TESTS:
        q = urllib.parse.urlencode(dict(extra, method=method, api_key=key, format="json"))
        try:
            with urllib.request.urlopen(urllib.request.Request("https://ws.audioscrobbler.com/2.0/?" + q, headers={"User-Agent": "crate-digger/1.0"}), timeout=20) as r:
                d = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                d = json.loads(e.read().decode("utf-8"))
            except Exception:
                d = {"error": "HTTP %d" % e.code, "message": ""}
        except Exception as e:
            d = {"error": type(e).__name__, "message": ""}
        ok = not d.get("error")
        print("%-5s %-18s %s%s" % ("OK" if ok else "BLOCKED", method, what, "" if ok else "  -> error %s %s" % (d.get("error"), d.get("message", ""))))


if __name__ == "__main__":
    main()
