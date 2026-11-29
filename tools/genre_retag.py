#!/usr/bin/env python3
"""Crate Digger: second look at Spotify songs still tagged Other or blank.
Reads the Last.fm tags already saved by spotify_enrich.py (no key, no network
for tags), maps them with looser rules, and writes two files to Downloads:
  crate-genre-retag.json  {songId: genre} for songs that can now be placed
  crate-genre-left.json   artists still unplaced, with their top tags
"""
import json, os, re, sys, urllib.request
from collections import Counter, defaultdict

HOME = os.path.expanduser("~")
CACHE = os.path.join(HOME, ".crate-digger-spotify.json")
DL = os.path.join(HOME, "Downloads")
SRC = "https://thisisntaron.github.io/crate-digger/spotify.json"
MIN_SCORE = 6   # the main script needs 25; small artists rarely reach that

RULES = [
    ("Punk & hardcore", ["hardcore", "punk", "screamo", "oi", "crust", "post-hardcore", "skate punk", "metalcore", "grindcore"]),
    ("Pop punk", ["pop punk", "pop-punk", "emo", "midwest emo", "easycore", "ska punk", "ska", "emo pop", "emocore", "twinkle"]),
    ("Hip hop", ["hip hop", "hip-hop", "hiphop", "rap", "trap", "grime", "boom bap", "drill", "lo-fi hip hop"]),
    ("Synthpop", ["synthpop", "synth pop", "synth-pop", "synthwave", "new wave", "electropop", "electro pop", "new romantic"]),
    ("Electronic", ["electronic", "electronica", "electro", "edm", "house", "techno", "trance", "dubstep", "drum and bass", "dnb", "idm", "breakbeat", "downtempo", "trip hop", "trip-hop", "chillwave", "vaporwave", "future bass", "dance", "glitch"]),
    ("Ambient", ["ambient", "drone", "new age", "meditation", "soundscape"]),
    ("Post-rock", ["post-rock", "post rock", "math rock", "math-rock", "instrumental rock", "instrumental", "midwest emo instrumental"]),
    ("Soul", ["soul", "r&b", "rnb", "rhythm and blues", "funk", "motown", "neo soul", "neo-soul", "gospel", "disco", "jazz"]),
    ("Americana", ["americana", "country", "bluegrass", "alt-country", "alt country", "southern rock", "honky tonk", "outlaw"]),
    ("Folk", ["folk", "singer-songwriter", "singer songwriter", "acoustic", "indie folk", "folk rock"]),
    ("Latin pop", ["latin", "reggaeton", "salsa", "bachata", "cumbia", "latino", "spanish", "mariachi", "rock en espanol"]),
    ("Alt & post-punk", ["post-punk", "post punk", "darkwave", "goth", "gothic rock", "cold wave", "coldwave", "noise rock", "no wave", "art punk", "experimental", "noise", "art rock", "new wave rock"]),
    ("Psych & garage", ["psychedelic", "psych", "garage rock", "garage", "surf rock", "surf", "stoner rock", "neo-psychedelia", "krautrock", "acid rock", "psychedelic rock", "psych rock"]),
    ("Dream & lo-fi", ["dream pop", "dreampop", "shoegaze", "lo-fi", "lofi", "bedroom pop", "chillout", "slowcore", "hypnagogic pop", "bedroom", "sadcore", "chill"]),
    ("Indie pop", ["indie pop", "indie-pop", "jangle pop", "chamber pop", "twee", "art pop", "baroque pop", "synth-pop indie", "dance-punk", "twee pop", "jangle"]),
    ("Indie rock", ["indie rock", "indie-rock", "alternative rock", "alt-rock", "alt rock", "indie", "alternative", "britpop", "slacker rock", "college rock", "lo-fi indie", "post-grunge"]),
    ("Rock", ["rock", "metal", "grunge", "hard rock", "classic rock", "blues rock", "blues", "heavy metal", "progressive rock", "prog", "rock and roll"]),
    ("Pop", ["pop", "k-pop", "j-pop", "dance pop", "teen pop", "power pop", "adult contemporary"]),
]
C = [(g, [re.compile(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])") for w in ws]) for g, ws in RULES]


def genre(tags):
    sc = Counter()
    for name, count in tags[:15]:
        n = name.lower()
        for g, ps in C:
            if any(p.search(n) for p in ps):
                sc[g] += max(int(count), 1)
                break
    if not sc:
        return ""
    g, total = sc.most_common(1)[0]
    return g if total >= MIN_SCORE else ""


def main():
    try:
        cache = json.load(open(CACHE))
    except (OSError, ValueError):
        sys.exit("No saved tags found at " + CACHE + ". Run the Spotify update once first.")
    req = urllib.request.Request(SRC, headers={"User-Agent": "crate-digger/1.0"})
    songs = json.loads(urllib.request.urlopen(req, timeout=30).read().decode("utf-8"))
    if isinstance(songs, dict):
        songs = list(songs.values())
    arts = cache.get("artists", {})
    out, left = {}, defaultdict(lambda: {"songs": [], "tags": []})
    n = 0
    for s in songs:
        if (s.get("g") or "Other") != "Other":
            continue
        n += 1
        tags = arts.get(s["a"].lower()) or []
        g = genre(tags)
        if g:
            out[s["i"]] = g
        else:
            e = left[s["a"]]
            e["songs"].append(s["t"])
            e["tags"] = [t[0] for t in tags[:6]]
    json.dump(out, open(os.path.join(DL, "crate-genre-retag.json"), "w"), indent=0)
    json.dump([{"artist": a, **v} for a, v in sorted(left.items())], open(os.path.join(DL, "crate-genre-left.json"), "w"), indent=0, ensure_ascii=False)
    print("{} songs were Other or blank.".format(n))
    print("{} placed with the looser rules.".format(len(out)))
    print("{} artists still need a look (crate-genre-left.json).".format(len(left)))


main()
