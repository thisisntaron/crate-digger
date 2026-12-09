#!/usr/bin/env python3
"""Crate Digger: free genre tags (no Last.fm key needed).

Last.fm now wants a paid Pro subscription for tag lookups. This asks two free sources instead:
  1. MusicBrainz: community tags for the artist (exact name match only).
  2. Deezer: if MusicBrainz has nothing, the genres of the artist's albums.
Results are written into the same tag caches the other tools already read
(~/.crate-digger-spotify.json and ~/.crate-digger-lastfm.json), so spotify_enrich.py and
genre_lookup.py pick them up on their next run. Artists that already have tags are skipped.

  python3 genre_free.py --sample 40     try 40 artists first, print what each one got, write a short report
  python3 genre_free.py                 every artist that has no tags yet (MusicBrainz allows 1 call per second)

Ctrl-C is safe: answers are cached in ~/.crate-digger-freetags.json (misses too).
Works with the python3 that ships with macOS (3.9). No key is used or needed.
"""
import csv, io, json, os, random, re, sys, time, unicodedata, urllib.error, urllib.parse, urllib.request
from collections import Counter

HOME = os.path.expanduser("~")
DL = os.path.join(HOME, "Downloads")
FREE = os.path.join(HOME, ".crate-digger-freetags.json")
SPOTIFY_CACHE = os.path.join(HOME, ".crate-digger-spotify.json")      # {"songs":..., "artists": {artist.lower(): [[tag, count], ...]}}
SHEET_CACHE = os.path.join(HOME, ".crate-digger-lastfm.json")         # {"artist": {artist.lower(): [[tag, count], ...]}, "track": ...}
SPOTIFY_URL = "https://thisisntaron.github.io/crate-digger/spotify.json"
CSV_URL = ("https://docs.google.com/spreadsheets/d/e/2PACX-1vTpAbQo86ASNj3YvSTYo-3nDC2epbO2iboE0D3GSpOLHQStVAIv8OGuILUe9ZHTjHl7EUjBt_JO-ENm/"
           "pub?gid=0&single=true&output=csv")
UA = {"User-Agent": "CrateDigger/1.0 (personal music library tool)"}
PAUSE_MB = 1.1      # MusicBrainz asks for at most 1 call per second
PAUSE_DZ = 0.2
JUNK = re.compile(r"^(seen live|favou?rites?|american|british|english|usa|uk|canadian|australian|swedish|german|french|"
                  r"male vocalists?|female vocalists?|\d{2,4}s?|\d+)$", re.I)


def norm(s):
    s = unicodedata.normalize("NFD", str(s or "")).encode("ascii", "ignore").decode().lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9 ]+", "", s)
    return re.sub(r"^the ", "", re.sub(r"\s+", " ", s).strip())


def clean_artist(name):
    return re.sub(r"\s*-\s*Topic\s*$", "", name or "", flags=re.I).strip()


def fetch(url, pause, tries=4):
    """Returns (parsed JSON, problem)."""
    problem = "no answer"
    for a in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25) as r:
                d = json.loads(r.read().decode("utf-8"))
            time.sleep(pause)
            if isinstance(d, dict) and isinstance(d.get("error"), dict):     # Deezer reports errors inside a normal answer
                if d["error"].get("code") == 4:
                    problem = "Deezer quota"
                    time.sleep(6 * (a + 1))
                    continue
                return None, "Deezer error %s" % d["error"].get("code")
            return d, None
        except urllib.error.HTTPError as e:
            problem = "HTTP %d" % e.code
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(5 * (a + 1))
                continue
            return None, problem
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            problem = type(e).__name__
            time.sleep(2 * (a + 1))
    return None, problem


def musicbrainz(artist):
    """[[tag, 0-100], ...] or [] if MusicBrainz has nothing; ('fail', reason) on trouble."""
    q = urllib.parse.urlencode({"query": 'artist:"%s"' % artist.replace('"', " "), "fmt": "json", "limit": 6})
    d, problem = fetch("https://musicbrainz.org/ws/2/artist/?" + q, PAUSE_MB)
    if d is None:
        return ("fail", problem)
    want = norm(artist)
    hits = [a for a in d.get("artists", []) if int(a.get("score", 0)) >= 90 and norm(a.get("name")) == want and a.get("tags")]
    if not hits:
        return []
    tags = sorted(hits[0]["tags"], key=lambda t: -int(t.get("count", 0)))
    tags = [t for t in tags if int(t.get("count", 0)) > 0 and not JUNK.match(t.get("name", "").strip())]
    if not tags:
        return []
    top = int(tags[0]["count"])
    return [[t["name"], max(1, round(100 * int(t["count"]) / top))] for t in tags[:12]]


_GENRES = {}


def deezer(artist):
    """Album genres as tags, [] if nothing; ('fail', reason) on trouble."""
    if not _GENRES:
        d, problem = fetch("https://api.deezer.com/genre", PAUSE_DZ)
        if d is None:
            return ("fail", problem)
        _GENRES.update({g["id"]: g["name"] for g in d.get("data", [])})
    d, problem = fetch("https://api.deezer.com/search/artist?" + urllib.parse.urlencode({"q": artist, "limit": 10}), PAUSE_DZ)
    if d is None:
        return ("fail", problem)
    want = norm(artist)
    hits = [a for a in d.get("data", []) if norm(a.get("name")) == want]
    if not hits:
        return []
    best = max(hits, key=lambda a: a.get("nb_fan") or 0)
    d, problem = fetch("https://api.deezer.com/artist/%s/albums?limit=40" % best["id"], PAUSE_DZ)
    if d is None:
        return ("fail", problem)
    c = Counter(_GENRES.get(a.get("genre_id")) for a in d.get("data", []) if _GENRES.get(a.get("genre_id")) and a.get("genre_id") not in (0, -1))
    c.pop("All", None)
    total = sum(c.values())
    return [[g, round(100 * n / total)] for g, n in c.most_common(4)] if total else []


def load_json(path, default):
    try:
        d = json.load(open(path))
        return d if isinstance(d, type(default)) else default
    except (OSError, ValueError):
        return default


def save_json(path, d):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f)
    os.replace(tmp, path)


def get_text(url):
    d, _ = None, None
    for a in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
                return r.read().decode("utf-8", "ignore")
        except Exception:
            time.sleep(2 * (a + 1))
    return None


def artists_needed(sp_cache, sheet_cache):
    """{first artist name: [spotify keys, sheet keys]} for artists with no tags in the caches."""
    need = {}
    have_sp, have_sh = sp_cache.get("artists", {}), sheet_cache.get("artist", {})
    raw = get_text(SPOTIFY_URL)
    if raw is None:
        raise SystemExit("Could not download spotify.json from the site.")
    for s in json.loads(raw):
        full = (s.get("a") or "").strip()
        if full and not have_sp.get(full.lower()):
            need.setdefault(re.split(r",", full)[0].strip(), [set(), set()])[0].add(full.lower())
    sheet = get_text(CSV_URL)
    if sheet:
        rows = list(csv.reader(io.StringIO(sheet)))
        if rows:
            head = [h.strip().lower() for h in rows[0]]
            ai = head.index("artist") if "artist" in head else 2
            for r in rows[1:]:
                if len(r) > ai:
                    a = clean_artist(r[ai])
                    if a and not have_sh.get(a.lower()):
                        need.setdefault(a, [set(), set()])[1].add(a.lower())
    return need


def main(argv):
    sample = 0
    if "--sample" in argv:
        i = argv.index("--sample")
        sample = int(argv[i + 1]) if len(argv) > i + 1 and argv[i + 1].isdigit() else 40
    probe = musicbrainz("Radiohead")
    if isinstance(probe, tuple) or not probe:
        raise SystemExit("Test call to MusicBrainz failed (%s). Nothing else was tried." % (probe[1] if isinstance(probe, tuple) else "no tags for Radiohead"))
    print("MusicBrainz answers, good.", flush=True)
    sp_cache = load_json(SPOTIFY_CACHE, {"songs": {}, "artists": {}})
    sp_cache.setdefault("songs", {}); sp_cache.setdefault("artists", {})
    sheet_cache = load_json(SHEET_CACHE, {"artist": {}, "track": {}})
    sheet_cache.setdefault("artist", {}); sheet_cache.setdefault("track", {})
    free = load_json(FREE, {})
    print("Finding artists with no tags yet...", flush=True)
    need = artists_needed(sp_cache, sheet_cache)
    names = sorted(need)
    print("  %d artists need tags (%d already answered in the free cache)" % (len(names), sum(1 for n in names if n in free)), flush=True)
    if sample:
        random.Random(11).shuffle(names)
        names = names[:sample]
    todo = [n for n in names if n not in free]
    started, fails, shown = time.time(), 0, []
    try:
        for i, name in enumerate(todo, 1):
            r, src = musicbrainz(name), "MusicBrainz"
            if isinstance(r, tuple):
                fails += 1
                if fails >= 6:
                    print("\nMusicBrainz stopped answering (last problem: %s). Saved what we have; run again later." % r[1])
                    break
                continue
            if not r:
                r, src = deezer(name), "Deezer"
                if isinstance(r, tuple):
                    fails += 1
                    if fails >= 6:
                        print("\nDeezer stopped answering (last problem: %s). Saved what we have; run again later." % r[1])
                        break
                    continue
            fails = 0
            free[name] = {"t": r, "s": src if r else ""}
            if i % (10 if sample else 50) == 0:
                save_json(FREE, free)
                print("  %d / %d" % (i, len(todo)), flush=True)
    except KeyboardInterrupt:
        print("\nStopped. Progress is saved.")
    save_json(FREE, free)
    # copy answers into the caches the other tools read (only where there is something to add)
    put = 0
    for name, (spk, shk) in need.items():
        t = (free.get(name) or {}).get("t")
        if not t:
            continue
        for k in spk:
            if not sp_cache["artists"].get(k):
                sp_cache["artists"][k] = t
                put += 1
        for k in shk:
            if not sheet_cache["artist"].get(k):
                sheet_cache["artist"][k] = t
                put += 1
    save_json(SPOTIFY_CACHE, sp_cache)
    save_json(SHEET_CACHE, sheet_cache)
    # report
    try:
        sys.path.insert(0, DL)
        from spotify_enrich import genre_from_tags
    except Exception:
        genre_from_tags = None
    asked = [n for n in names if n in free]
    mb = [n for n in asked if free[n]["s"] == "MusicBrainz"]
    dz = [n for n in asked if free[n]["s"] == "Deezer"]
    none = [n for n in asked if not free[n]["t"]]
    pct = lambda x: round(100 * len(x) / max(1, len(asked)))
    lines = ["Crate Digger free genre tags report",
             "artists asked about: %d" % len(asked),
             "MusicBrainz tags: %d (%d%%)" % (len(mb), pct(mb)),
             "Deezer album genres (MusicBrainz had none): %d (%d%%)" % (len(dz), pct(dz)),
             "nothing from either: %d (%d%%)" % (len(none), pct(none)),
             "cache entries filled: %d" % put,
             "time: %.0f seconds" % (time.time() - started)]
    if genre_from_tags:
        g = Counter((genre_from_tags(free[n]["t"]) or "Other") for n in asked if free[n]["t"])
        lines.append("genres the rules would pick: " + ", ".join("%s %d" % kv for kv in g.most_common()))
    if sample:
        lines.append("")
        for n in asked:
            e = free[n]
            guess = (genre_from_tags(e["t"]) or "Other") if (genre_from_tags and e["t"]) else ""
            lines.append("%-30s %-11s %-16s %s" % (n[:30], e["s"] or "none", guess, ", ".join(t[0] for t in e["t"][:4])))
    txt = "\n".join(lines)
    os.makedirs(DL, exist_ok=True)
    open(os.path.join(DL, "crate-genre-free-report.txt"), "w").write(txt + "\n")
    print("\n" + txt + "\n\nSaved crate-genre-free-report.txt to Downloads.")


if __name__ == "__main__":
    main(sys.argv)
