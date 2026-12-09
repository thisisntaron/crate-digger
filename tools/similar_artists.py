#!/usr/bin/env python3
"""Crate Digger: similar artists from Last.fm.

For every artist in your library (the Spotify list plus your song sheet) this asks Last.fm
"who is similar?" (artist.getSimilar, top 20) and saves the answers.

  python3 similar_artists.py --sample 50    try 50 artists first, print the hit rate, write a short report
  python3 similar_artists.py                all artists (about 2,200, roughly 10 to 15 minutes)

Answers are cached in ~/.crate-digger-similar.json, so Ctrl-C is safe and a second run only asks
about artists it has not seen. Files written to ~/Downloads:
  crate-similar.json         the data the app reads (attach it to the chat, it becomes similar.json)
  crate-similar-report.txt   coverage numbers (attach this too after a sample run)

The Last.fm key is read from $LASTFM_API_KEY, ~/.lastfm_key or ~/.crate-digger-tools/.lastfm-key.
It is never printed or written anywhere.
"""
import csv, io, json, os, random, re, sys, time, unicodedata, urllib.error, urllib.parse, urllib.request

HOME = os.path.expanduser("~")
DL = os.path.join(HOME, "Downloads")
CACHE = os.path.join(HOME, ".crate-digger-similar.json")
KEY_FILES = [os.path.join(HOME, ".lastfm_key"), os.path.join(HOME, ".crate-digger-tools", ".lastfm-key")]
SPOTIFY_URL = "https://thisisntaron.github.io/crate-digger/spotify.json"
CSV_URL = ("https://docs.google.com/spreadsheets/d/e/2PACX-1vTpAbQo86ASNj3YvSTYo-3nDC2epbO2iboE0D3GSpOLHQStVAIv8OGuILUe9ZHTjHl7EUjBt_JO-ENm/"
           "pub?gid=0&single=true&output=csv")
LIMIT = 20          # similar artists kept per artist
PAUSE = 0.25        # seconds between Last.fm calls
UA = {"User-Agent": "crate-digger/1.0"}
SPLIT = re.compile(r"\s*(?:,|&|\+|\bfeat\.?|\bft\.?|\bwith\b|\bx\b)\s*", re.I)


def norm(s):
    """Must match norm() in index.html: lowercase, no accents, & becomes and, letters and digits only, no leading 'the'."""
    s = unicodedata.normalize("NFD", str(s or "")).encode("ascii", "ignore").decode().lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9 ]+", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return re.sub(r"^the ", "", s)


def keys(artist):
    return [k.strip() for k in SPLIT.split(str(artist or "")) if k.strip()]


def load_key():
    key = os.environ.get("LASTFM_API_KEY", "").strip()
    for f in KEY_FILES:
        if not key and os.path.exists(f):
            key = open(f).read().strip()
    if not key:
        raise SystemExit("No Last.fm key found. Run:  pbpaste > ~/.lastfm_key   (copy the key first)")
    return key


def get(url, tries=3):
    for a in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            time.sleep(4 * (a + 1))
        except (urllib.error.URLError, TimeoutError, OSError):
            time.sleep(2 * (a + 1))
    return None


def library():
    """{norm: [display name, number of songs]} for every artist in the Spotify list and the sheet."""
    lib = {}

    def add(artist):
        for k in keys(artist):
            n = norm(k)
            if n:
                lib.setdefault(n, [k, 0])[1] += 1

    raw = get(SPOTIFY_URL)
    if raw is None:
        raise SystemExit("Could not download spotify.json from the site.")
    for s in json.loads(raw.decode("utf-8")):
        add(s.get("a"))
    sheet = get(CSV_URL)
    if sheet is None:
        print("  (could not read the song sheet; using the Spotify list only)")
    else:
        rows = list(csv.reader(io.StringIO(sheet.decode("utf-8", "ignore"))))
        if rows:
            head = [h.strip().lower() for h in rows[0]]
            ai = head.index("artist") if "artist" in head else 2
            for r in rows[1:]:
                if len(r) > ai:
                    add(r[ai])
    return lib


def similar(key, artist):
    q = urllib.parse.urlencode({"method": "artist.getsimilar", "artist": artist, "limit": LIMIT, "autocorrect": 1,
                                "api_key": key, "format": "json"})
    raw = get("https://ws.audioscrobbler.com/2.0/?" + q)
    time.sleep(PAUSE)
    if raw is None:
        return "fail"
    try:
        d = json.loads(raw.decode("utf-8"))
    except ValueError:
        return "fail"
    if d.get("error"):
        return "fail" if d["error"] in (8, 11, 16, 29) else []     # temporary trouble vs "artist not found"
    arts = (d.get("similarartists") or {}).get("artist") or []
    if isinstance(arts, dict):
        arts = [arts]
    out = []
    for a in arts:
        try:
            out.append([a["name"], round(float(a.get("match", 0)) * 100)])
        except (KeyError, ValueError, TypeError):
            pass
    return out


def load_cache():
    try:
        c = json.load(open(CACHE))
        return c if isinstance(c, dict) else {}
    except (OSError, ValueError):
        return {}


def save_cache(c):
    tmp = CACHE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(c, f)
    os.replace(tmp, CACHE)


def build(lib, cache):
    """Compact file: n = name table, s = {index of library artist: [[index of similar artist, match 0-100], ...]}."""
    names, idx = [], {}

    def at(name):
        i = idx.get(name)
        if i is None:
            i = idx[name] = len(names)
            names.append(name)
        return i

    s = {}
    for n, (disp, _) in lib.items():
        sims = cache.get(n)
        if sims:
            s[str(at(disp))] = [[at(nm), m] for nm, m in sims]
    return {"v": 1, "n": names, "s": s}


def report(lib, cache, asked, started):
    inlib = {n for n in lib}
    got = [n for n in asked if cache.get(n)]
    inl = [sum(1 for nm, m in cache[n] if norm(nm) in inlib and norm(nm) != n) for n in got]
    songs = lambda n: lib[n][1]
    lines = ["Crate Digger similar artists report",
             "artists asked about: %d" % len(asked),
             "Last.fm had similar artists for: %d (%d%%)" % (len(got), round(100 * len(got) / max(1, len(asked)))),
             "no answer: %d" % (len(asked) - len(got)),
             "of those with answers, average similar artists already in your library: %.1f" % (sum(inl) / max(1, len(inl))),
             "with at least one similar artist you own: %d (%d%%)" % (sum(1 for x in inl if x), round(100 * sum(1 for x in inl if x) / max(1, len(asked)))),
             "artists with 3+ songs: asked %d, answered %d" % (sum(1 for n in asked if songs(n) >= 3), sum(1 for n in got if songs(n) >= 3)),
             "single-song artists: asked %d, answered %d" % (sum(1 for n in asked if songs(n) == 1), sum(1 for n in got if songs(n) == 1)),
             "time: %.0f seconds" % (time.time() - started)]
    return "\n".join(lines)


def main(argv):
    sample = 0
    if "--sample" in argv:
        i = argv.index("--sample")
        sample = int(argv[i + 1]) if len(argv) > i + 1 and argv[i + 1].isdigit() else 50
    key = load_key()
    os.makedirs(DL, exist_ok=True)
    print("Reading your library...", flush=True)
    lib = library()
    print("  %d artists" % len(lib), flush=True)
    cache = load_cache()
    order = sorted(lib, key=lambda n: -lib[n][1])
    if sample:
        rnd = random.Random(7)
        top = order[: sample // 3]
        rest = [n for n in order[sample // 3:]]
        rnd.shuffle(rest)
        order = top + rest[: sample - len(top)]
    todo = [n for n in order if n not in cache]
    print("%d to look up (%d already saved)" % (len(todo), len(order) - len(todo)), flush=True)
    started, fails = time.time(), 0
    try:
        for i, n in enumerate(todo, 1):
            r = similar(key, lib[n][0])
            if r == "fail":
                fails += 1
                if fails >= 6:
                    print("\nLast.fm is not answering. Saved what we have; run again later.")
                    break
                continue
            fails = 0
            cache[n] = r
            if i % 100 == 0:
                save_cache(cache)
                print("  %d / %d" % (i, len(todo)), flush=True)
    except KeyboardInterrupt:
        print("\nStopped. Progress is saved.")
    save_cache(cache)
    if sample:
        txt = report(lib, cache, order, started)
        open(os.path.join(DL, "crate-similar-report.txt"), "w").write(txt + "\n")
        print("\n" + txt + "\n\nSaved crate-similar-report.txt to Downloads.")
        return
    data = build(lib, cache)
    with open(os.path.join(DL, "crate-similar.json"), "w") as f:
        json.dump(data, f, separators=(",", ":"))
    txt = report(lib, cache, [n for n in lib if n in cache], started)
    open(os.path.join(DL, "crate-similar-report.txt"), "w").write(txt + "\n")
    print("\n" + txt)
    print("\nSaved crate-similar.json (%d KB) and crate-similar-report.txt to Downloads." % (os.path.getsize(os.path.join(DL, "crate-similar.json")) // 1024))


if __name__ == "__main__":
    main(sys.argv)
