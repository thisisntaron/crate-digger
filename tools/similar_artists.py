#!/usr/bin/env python3
"""Crate Digger: similar artists (no Last.fm key needed).

Last.fm now wants a paid Pro subscription for API keys, so this uses two free sources:
  1. Deezer "related artists" (public, no key): search the artist, accept only an exact name match,
     keep the top 20 related artists.
  2. Tag similarity for artists Deezer cannot answer: compares the Last.fm tags your other scripts
     already saved on this Mac (~/.crate-digger-spotify.json and ~/.crate-digger-lastfm.json)
     and links artists in your library whose tags look alike. No network needed for this part.

  python3 similar_artists.py --sample 50    try 50 artists first, print hit rates, write a short report
  python3 similar_artists.py                all artists (about 2,200, roughly 10 to 15 minutes)

Deezer answers are cached in ~/.crate-digger-deezer.json (misses too), so Ctrl-C is safe and a
second run only asks about artists it has not seen. Files written to ~/Downloads:
  crate-similar.json         the data the app reads (attach it to the chat, it becomes similar.json)
  crate-similar-report.txt   coverage numbers (attach this too after a sample run)
Works with the python3 that ships with macOS (3.9).
"""
import csv, io, json, math, os, random, re, sys, time, unicodedata, urllib.error, urllib.parse, urllib.request

HOME = os.path.expanduser("~")
DL = os.path.join(HOME, "Downloads")
CACHE = os.path.join(HOME, ".crate-digger-deezer.json")
TAG_CACHES = [os.path.join(HOME, ".crate-digger-spotify.json"), os.path.join(HOME, ".crate-digger-lastfm.json")]
SPOTIFY_URL = "https://thisisntaron.github.io/crate-digger/data/spotify.json"
CSV_URL = ("https://docs.google.com/spreadsheets/d/e/2PACX-1vTpAbQo86ASNj3YvSTYo-3nDC2epbO2iboE0D3GSpOLHQStVAIv8OGuILUe9ZHTjHl7EUjBt_JO-ENm/"
           "pub?gid=0&single=true&output=csv")
LIMIT = 20          # similar artists kept per artist
PAUSE = 0.2         # seconds between Deezer calls (Deezer allows about 50 per 5 seconds)
TAG_MIN_COS = 0.55  # tag similarity below this is ignored
TAG_KEEP = 10       # tag neighbours kept per artist
TAG_MAX_MATCH = 60  # tag matches are scored below Deezer ones (Deezer is 90 down to 40)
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
            si = head.index("song") if "song" in head else 1
            for r in rows[1:]:
                if len(r) > ai:
                    add(sheet_artist(r[si] if len(r) > si else "", r[ai]))
    return lib


def sheet_artist(song, artist):
    """The real artist of a sheet row. YouTube Music channels end in ' - Topic'; music video channels
    (VEVO and the like) carry 'Artist - Track (Official Video)' in the title, so the title wins there."""
    raw = (artist or "").strip()
    if re.search(r"-\s*Topic\s*$", raw, flags=re.I):
        return re.sub(r"\s*-\s*Topic\s*$", "", raw, flags=re.I).strip()
    a = re.sub(r"VEVO$", "", raw, flags=re.I).strip()
    t = re.sub(r"\s*[\(\[][^\)\]]*(official|video|audio|lyric|hd|remaster|live|demo|visuali[sz]er)[^\)\]]*[\)\]]", "", song or "", flags=re.I)
    t = re.sub(r"\s*\|\s*", " - ", t)
    m = re.match(r"^(.+?)\s+[-\u2013\u2014]\s+(.+)$", t.strip())
    return m.group(1).strip() if m else a


def dz(path, params=None):
    """One Deezer call. Returns (data, problem). Deezer reports errors inside a normal 200 answer."""
    url = "https://api.deezer.com/" + path + ("?" + urllib.parse.urlencode(params) if params else "")
    problem = "no answer"
    for a in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25) as r:
                d = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            problem = "HTTP %d" % e.code
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(4 * (a + 1))
                continue
            return None, problem
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            problem = type(e).__name__
            time.sleep(2 * (a + 1))
            continue
        time.sleep(PAUSE)
        err = d.get("error") if isinstance(d, dict) else None
        if err:
            code = err.get("code") if isinstance(err, dict) else None
            if code == 4:            # quota: slow down and retry
                problem = "Deezer quota, slowing down"
                time.sleep(6 * (a + 1))
                continue
            return None, "Deezer error %s: %s" % (code, err.get("message") if isinstance(err, dict) else err)
        return d, None
    return None, problem


def deezer_similar(artist):
    """Returns {"id":..., "sims":[[name, match], ...]} (sims may be empty), or ("fail", reason) for temporary trouble."""
    want = norm(artist)
    d, problem = dz("search/artist", {"q": artist, "limit": 10})
    if d is None:
        return ("fail", problem)
    hits = [a for a in (d.get("data") or []) if norm(a.get("name")) == want]
    if not hits:
        return {"id": 0, "sims": []}
    best = max(hits, key=lambda a: a.get("nb_fan") or 0)
    d, problem = dz("artist/%s/related" % best["id"], {"limit": LIMIT})
    if d is None:
        return ("fail", problem)
    names = [a["name"] for a in (d.get("data") or []) if a.get("name") and norm(a["name"]) != want]
    n = len(names)
    # Deezer gives a ranked list, not scores: turn the rank into a match from 90 (first) down to 40 (last)
    return {"id": best["id"], "sims": [[nm, round(90 - 50 * i / max(1, n - 1))] for i, nm in enumerate(names)]}


JUNK_TAG = re.compile(r"^(seen live|favou?rites?|albums? i own|my music|spotify|under 2000 listeners|all|awesome|good|love|"
                      r"male vocalists?|female vocalists?|female vocalist|male vocalist|american|british|english|usa|uk|"
                      r"canadian|australian|swedish|german|french|\d{2,4}s?|\d+)$", re.I)


def tag_vectors(lib):
    """{norm: {tag: weight 0-1}} for library artists, from the tag caches the other tools saved."""
    byfull = {}
    for f in TAG_CACHES:
        try:
            c = json.load(open(f))
        except (OSError, ValueError):
            continue
        for k, tags in ((c.get("artists") or {}).items() if isinstance(c, dict) else []):
            if tags:
                byfull.setdefault(norm(k), tags)
    vecs = {}
    for n, (disp, _) in lib.items():
        tags = byfull.get(n)
        if not tags:
            for part in keys(disp):
                tags = byfull.get(norm(part))
                if tags:
                    break
        if not tags:
            continue
        v = {}
        for t in tags:
            try:
                name, cnt = t[0].lower().strip(), float(t[1])
            except (IndexError, ValueError, TypeError):
                continue
            if name and cnt > 0 and not JUNK_TAG.match(name) and norm(name) != n:
                v[name] = cnt
        top = max(v.values()) if v else 0
        if top:
            vecs[n] = {k: x / top for k, x in v.items() if x / top >= 0.1}
    return vecs


def tag_neighbours(lib, vecs):
    """{norm: [[display name, match], ...]} cosine similarity between library artists that have tags."""
    inv, mag = {}, {}
    for n, v in vecs.items():
        mag[n] = math.sqrt(sum(x * x for x in v.values()))
        for t in v:
            inv.setdefault(t, []).append(n)
    out = {}
    for n, v in vecs.items():
        dots = {}
        for t, x in v.items():
            for m in inv[t]:
                if m != n:
                    dots[m] = dots.get(m, 0.0) + x * vecs[m][t]
        scored = sorted(((d / (mag[n] * mag[m]), m) for m, d in dots.items() if mag[m]), reverse=True)
        keep = [(c, m) for c, m in scored if c >= TAG_MIN_COS][:TAG_KEEP]
        if keep:
            out[n] = [[lib[m][0], round(TAG_MAX_MATCH * (c - TAG_MIN_COS) / (1 - TAG_MIN_COS) + 20)] for c, m in keep]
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


def build(lib, cache, tagn):
    """Compact file: n = name table, s = {index of library artist: [[index of similar artist, match 0-100], ...]}.
    Deezer answers win; tag neighbours fill artists Deezer had nothing for."""
    names, idx = [], {}

    def at(name):
        i = idx.get(name)
        if i is None:
            i = idx[name] = len(names)
            names.append(name)
        return i

    s, src = {}, {"deezer": 0, "tags": 0}
    for n, (disp, _) in lib.items():
        sims = (cache.get(n) or {}).get("sims") if isinstance(cache.get(n), dict) else None
        kind = "deezer"
        if not sims:
            sims, kind = tagn.get(n), "tags"
        if sims:
            s[str(at(disp))] = [[at(nm), m] for nm, m in sims]
            src[kind] += 1
    return {"v": 1, "n": names, "s": s}, src


def report(lib, cache, asked, started, tagn):
    inlib = set(lib)
    dz_ok = [n for n in asked if isinstance(cache.get(n), dict) and cache[n].get("sims")]
    dz_found = [n for n in asked if isinstance(cache.get(n), dict) and cache[n].get("id")]
    tag_fill = [n for n in asked if n not in dz_ok and tagn.get(n)]
    none = [n for n in asked if n not in dz_ok and not tagn.get(n)]
    songs = lambda n: lib[n][1]
    pct = lambda x: round(100 * len(x) / max(1, len(asked)))
    inl = [sum(1 for nm, m in cache[n]["sims"] if norm(nm) in inlib) for n in dz_ok]
    lines = ["Crate Digger similar artists report",
             "artists asked about: %d" % len(asked),
             "found on Deezer by exact name: %d (%d%%)" % (len(dz_found), pct(dz_found)),
             "Deezer gave related artists: %d (%d%%)" % (len(dz_ok), pct(dz_ok)),
             "average related artists already in your library (Deezer): %.1f" % (sum(inl) / max(1, len(inl))),
             "no Deezer answer but tag similarity filled in: %d (%d%%)" % (len(tag_fill), pct(tag_fill)),
             "no data from either: %d (%d%%)" % (len(none), pct(none)),
             "artists with 3+ songs: asked %d, covered %d" % (sum(1 for n in asked if songs(n) >= 3), sum(1 for n in asked if songs(n) >= 3 and n not in none)),
             "single-song artists: asked %d, covered %d" % (sum(1 for n in asked if songs(n) == 1), sum(1 for n in asked if songs(n) == 1 and n not in none)),
             "time: %.0f seconds" % (time.time() - started)]
    return "\n".join(lines)


def main(argv):
    sample = 0
    if "--sample" in argv:
        i = argv.index("--sample")
        sample = int(argv[i + 1]) if len(argv) > i + 1 and argv[i + 1].isdigit() else 50
    probe = deezer_similar("Radiohead")
    if isinstance(probe, tuple) or not probe.get("sims"):
        raise SystemExit("Test call to Deezer failed (%s). Nothing else was tried." % (probe[1] if isinstance(probe, tuple) else "no related artists for Radiohead"))
    print("Deezer answers, good.", flush=True)
    os.makedirs(DL, exist_ok=True)
    print("Reading your library...", flush=True)
    lib = library()
    print("  %d artists" % len(lib), flush=True)
    vecs = tag_vectors(lib)
    tagn = tag_neighbours(lib, vecs)
    print("  %d artists have saved tags, %d get tag neighbours" % (len(vecs), len(tagn)), flush=True)
    cache = load_cache()
    order = sorted(lib, key=lambda n: -lib[n][1])
    if sample:
        rnd = random.Random(7)
        top = order[: sample // 3]
        rest = [n for n in order[sample // 3:]]
        rnd.shuffle(rest)
        order = top + rest[: sample - len(top)]
    todo = [n for n in order if n not in cache]
    print("%d to look up on Deezer (%d already saved)" % (len(todo), len(order) - len(todo)), flush=True)
    started, fails = time.time(), 0
    try:
        for i, n in enumerate(todo, 1):
            r = deezer_similar(lib[n][0])
            if isinstance(r, tuple):
                fails += 1
                if fails >= 6:
                    print("\nDeezer stopped answering (last problem: %s). Saved what we have; run again later." % r[1])
                    break
                continue
            fails = 0
            cache[n] = r
            if i % (10 if sample else 100) == 0:
                save_cache(cache)
                print("  %d / %d" % (i, len(todo)), flush=True)
    except KeyboardInterrupt:
        print("\nStopped. Progress is saved.")
    save_cache(cache)
    if sample:
        txt = report(lib, cache, order, started, tagn)
        open(os.path.join(DL, "crate-similar-report.txt"), "w").write(txt + "\n")
        print("\n" + txt + "\n\nSaved crate-similar-report.txt to Downloads.")
        return
    data, srcs = build(lib, cache, tagn)
    with open(os.path.join(DL, "crate-similar.json"), "w") as f:
        json.dump(data, f, separators=(",", ":"))
    txt = report(lib, cache, list(lib), started, tagn)
    open(os.path.join(DL, "crate-similar-report.txt"), "w").write(txt + "\n")
    print("\n" + txt)
    print("\nSaved crate-similar.json (%d KB, %d from Deezer, %d from tags) and crate-similar-report.txt to Downloads."
          % (os.path.getsize(os.path.join(DL, "crate-similar.json")) // 1024, srcs["deezer"], srcs["tags"]))


if __name__ == "__main__":
    main(sys.argv)
