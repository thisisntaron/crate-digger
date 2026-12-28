#!/usr/bin/env python3
"""Crate Digger: duplicate check (report only, it never changes anything).

Looks for the same song listed more than once, by normalised title plus first artist:
  - a Song list row and a Spotify entry for the same song (the usual case)
  - two Song list rows, or two Spotify entries, for the same song

Usage:  python3 dupe_check.py "Song list.csv" [spotify.json]
If spotify.json is not given it is downloaded from the site.
Writes crate-dupes.txt next to the CSV and prints a summary. The app has the same check
(More tab, Possible duplicates) so you can junk a copy there.
"""
import csv, json, os, re, sys, unicodedata, urllib.request

SPOTIFY_URL = "https://thisisntaron.github.io/crate-digger/data/spotify.json"


def sim_norm(x):
    x = unicodedata.normalize("NFD", str(x or ""))
    x = "".join(c for c in x if not unicodedata.combining(c)).lower().replace("&", " and ")
    x = re.sub(r"[^a-z0-9 ]+", "", x)
    x = re.sub(r"\s+", " ", x).strip()
    return re.sub(r"^the ", "", x)


def first_artist(a):
    a = re.sub(r"\s*-\s*topic$", "", str(a or ""), flags=re.I)
    parts = [p.strip() for p in re.split(r"\s*(?:,|&|\+|\bfeat\.?|\bft\.?|\bwith\b|\bx\b)\s*", a.lower()) if p.strip()]
    return sim_norm(parts[0]) if parts else ""


def title_key(t):
    t = re.sub(r"[\(\[][^\)\]]*(?:remaster|mono|stereo|version|edit|deluxe|bonus|explicit|feat|ft\.|with )[^\)\]]*[\)\]]", " ", str(t or ""), flags=re.I)
    t = re.sub(r"\s+-\s+[^-]*(?:remaster|mono|stereo|version|radio edit|single|feat)[^-]*$", "", t, flags=re.I)
    return sim_norm(t)


def load_sheet(path):
    out = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    if not rows:
        return out
    head = [h.strip().lower() for h in rows[0]]
    try:
        ti, ai, li = head.index("song"), head.index("artist"), head.index("link")
    except ValueError:
        raise SystemExit("The CSV needs Song, Artist and link columns.")
    for n, r in enumerate(rows[1:], start=2):
        if len(r) <= max(ti, ai):
            continue
        out.append({"src": "Sheet row %d" % n, "t": r[ti], "a": r[ai], "id": r[li] if len(r) > li else ""})
    return out


def load_spotify(path):
    if path:
        data = json.load(open(path, encoding="utf-8"))
    else:
        req = urllib.request.Request(SPOTIFY_URL, headers={"User-Agent": "crate-digger/1.0"})
        data = json.loads(urllib.request.urlopen(req, timeout=60).read().decode("utf-8"))
    return [{"src": "Spotify " + d["i"], "t": d.get("t", ""), "a": d.get("a", ""), "id": d["i"]} for d in data]


def main(argv):
    if len(argv) < 2:
        raise SystemExit(__doc__)
    sheet = load_sheet(argv[1])
    try:
        sp = load_spotify(argv[2] if len(argv) > 2 else None)
    except Exception as e:
        print("  (could not load the Spotify list: %s; checking the sheet only)" % e)
        sp = []
    groups = {}
    for s in sheet + sp:
        a, t = first_artist(s["a"]), title_key(s["t"])
        if a and t:
            groups.setdefault(t + "|" + a, []).append(s)
    dups = [g for g in groups.values() if len(g) > 1]
    cross = [g for g in dups if any(x["src"].startswith("Sheet") for x in g) and any(x["src"].startswith("Spotify") for x in g)]
    lines = ["Possible duplicates: %d groups (%d sheet plus Spotify, %d other)" % (len(dups), len(cross), len(dups) - len(cross)),
             "Report only. Nothing was changed. Sheet plus Spotify: keep the sheet row, drop the Spotify entry.",
             "Two sheet rows: ask Aaron before deleting a row. 'Live' and other versions are not matched.", ""]
    for g in sorted(dups, key=lambda g: g[0]["t"].lower()):
        lines.append("%s - %s" % (g[0]["t"], g[0]["a"]))
        for s in g:
            lines.append("    %-22s %s | %s" % (s["src"], s["t"], s["a"]))
        lines.append("")
    out = os.path.join(os.path.dirname(os.path.abspath(argv[1])), "crate-dupes.txt")
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    shown = lines[:4]
    for g in sorted(dups, key=lambda g: g[0]["t"].lower())[:8]:
        shown.append("%s - %s" % (g[0]["t"], g[0]["a"]))
        shown += ["    %-22s %s | %s" % (x["src"], x["t"], x["a"]) for x in g]
    print("\n".join(shown))
    if len(dups) > 8:
        print("... and %d more in %s" % (len(dups) - 8, out))
    else:
        print("(full list: %s)" % out)
    return len(dups)


if __name__ == "__main__":
    main(sys.argv)
