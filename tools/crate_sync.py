#!/usr/bin/env python3
"""Crate Digger: one command that updates everything for new songs.

Run it once or twice a month (or double-click "Crate Digger Update" on your Desktop):

    python3 ~/crate-digger/tools/crate_sync.py

What it does, in order (Apple allows about 20 lookups a minute, so the steps run one after another):
  1. Gets the latest copy of the app from GitHub (git pull).
  2. Downloads your Song list from the Google Sheet.
  3. Album art and tempo for new songs (crate_extras.py).
  4. 30 second clips for new songs (previews_lookup.py).
  5. Similar artists for new artists (similar_artists.py).
  6. Genres for rows with an empty Genre cell, written into the sheet (only empty cells, never your own).
  7. Saves art, clips and similar artists into data/, then commits and pushes, so the app updates by itself.
Then it prints a summary: what was filled in and what it could not find.

Every lookup is cached in your home folder, so only new songs are looked up. Ctrl-C is safe:
nothing is pushed, and the next run continues where this one stopped.

Other ways to run it:
    python3 crate_sync.py --setup     one-time setup: sheet link, secret phrase, GitHub sign-in, Desktop icon
    python3 crate_sync.py --dry-run   do the lookups and show the summary, but change nothing online
    python3 crate_sync.py --hold-guesses   leave guesses from similar artists out of the sheet and only list them
                                      (the nightly run on the home server uses this)

Needs: the python3 and git that come with macOS, and the built-in sips tool. No installs, no keys.
The sheet link and secret live only in ~/.crate-digger-sheet.json on this Mac; never commit or paste them.
"""
import csv
import io
import json
import os
import re
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict

TOOLS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TOOLS)
HOME = os.path.expanduser("~")
RUN = os.path.join(HOME, ".crate-digger-run")                 # scratch files for one run
CONFIG = os.path.join(HOME, ".crate-digger-sheet.json")       # {"url": web app link, "token": secret}
SHEET_CACHE = os.path.join(HOME, ".crate-digger-lastfm.json")
SPOTIFY_CACHE = os.path.join(HOME, ".crate-digger-spotify.json")
FREE_CACHE = os.path.join(HOME, ".crate-digger-freetags.json")
DEEZER_CACHE = os.path.join(HOME, ".crate-digger-deezer.json")
CSV_URL = ("https://docs.google.com/spreadsheets/d/e/2PACX-1vTpAbQo86ASNj3YvSTYo-3nDC2epbO2iboE0D3GSpOLHQStVAIv8OGuILUe9ZHTjHl7EUjBt_JO-ENm/"
           "pub?gid=0&single=true&output=csv")
ART = os.path.join(REPO, "data", "art.json")
SIMILAR = os.path.join(REPO, "data", "similar.json")
SPOTIFY = os.path.join(REPO, "data", "spotify.json")
# files this script may commit (and nothing else)
COMMIT_PATHS = ["data/art.json", "data/similar.json", "tools/crate_sync.py", "tools/similar_artists.py", "cloud/crate-genres.gs"]
GENRES = ["Pop punk", "Rock", "Americana", "Soul", "Folk", "Ambient", "Indie", "Electronic", "Post-rock", "Hip hop",
          "Synthpop", "Pop", "Latin pop", "Indie rock", "Indie pop", "Dream & lo-fi", "Psych & garage",
          "Punk & hardcore", "Alt & post-punk", "Other"]
VOTE_MIN, VOTE_SHARE = 1.0, 0.5     # similar-artist guess needs this much vote weight and this share
SAME_ARTIST_SHEET_WEIGHT = 3        # a genre you set on the sheet counts more than one from the Spotify list

sys.path.insert(0, TOOLS)


# ---------- small helpers ----------
def say(msg=""):
    print(msg, flush=True)


def banner(n, title):
    say("\n" + "=" * 60 + "\nStep %d. %s\n" % (n, title) + "=" * 60)


def load_json(path, default):
    try:
        with open(path) as f:
            d = json.load(f)
        return d if isinstance(d, type(default)) else default
    except (OSError, ValueError):
        return default


def save_json(path, data, compact=True):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        if compact:
            json.dump(data, f, separators=(",", ":"))
        else:
            json.dump(data, f)
    os.replace(tmp, path)


def http_get(url, timeout=60):
    sep = "&" if "?" in url else "?"
    req = urllib.request.Request(url + sep + "cb=%d" % time.time(), headers={"User-Agent": "crate-digger/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def git(*args, check=True, capture=True):
    r = subprocess.run(["git", "-C", REPO] + list(args), stdout=subprocess.PIPE if capture else None,
                       stderr=subprocess.STDOUT if capture else None, universal_newlines=True)
    if check and r.returncode != 0:
        raise RuntimeError("git %s failed:\n%s" % (" ".join(args), (r.stdout or "").strip()))
    return r


def video_id(link):
    m = re.search(r"(?:embed/|v=|youtu\.be/)([A-Za-z0-9_-]{11})", link or "")
    return m.group(1) if m else ""


def real_artist(song, artist):
    from similar_artists import sheet_artist
    return sheet_artist(song, artist)


def norm(s):
    from similar_artists import norm as n
    return n(s)


# ---------- the sheet ----------
def read_sheet(text):
    """Rows of the Song list tab: [{vid, song, artist (raw), name (real artist), genre}] in sheet order."""
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        raise SystemExit("The Song list came back empty.")
    head = [h.strip().lower() for h in rows[0]]
    if "link" not in head or "song" not in head:
        raise SystemExit("The Song list has no 'Song' or 'link' column; did the sheet change?")
    col = lambda n, fb: head.index(n) if n in head else fb
    i_s, i_a, i_l, i_g = col("song", 1), col("artist", 2), col("link", 4), col("genre", 6)
    out = []
    for r in rows[1:]:
        cell = lambda i: r[i].strip() if i < len(r) else ""
        vid = video_id(cell(i_l))
        if not vid or not cell(i_s):
            continue
        out.append({"vid": vid, "song": cell(i_s), "artist": cell(i_a),
                    "name": real_artist(cell(i_s), cell(i_a)), "genre": cell(i_g)})
    return out


# ---------- genres ----------
def known_genres(rows, spotify):
    """{normalised artist: Counter(genre)} from your sheet (weighted) and the Spotify list."""
    known = defaultdict(Counter)
    for r in rows:
        if r["genre"] in GENRES and r["genre"] != "Other":
            known[norm(r["name"])][r["genre"]] += SAME_ARTIST_SHEET_WEIGHT
    for e in spotify:
        g = e.get("g") or ""
        if g in GENRES and g != "Other":
            first = re.split(r",", e.get("a") or "")[0].strip()
            if first:
                known[norm(first)][g] += 1
    return known


def cached_tags(name, sheet_cache, sp_cache, free):
    k = name.lower()
    for t in ((sheet_cache.get("artist") or {}).get(k), (sp_cache.get("artists") or {}).get(k),
              (free.get(name) or {}).get("t")):
        if t:
            return t
    return None


def vote(sims, known):
    """Genre guess from the genres of an artist's similar artists, or ('', note)."""
    tally, total = Counter(), 0.0
    for nm, match in sims or []:
        c = known.get(norm(nm))
        if c:
            g = c.most_common(1)[0][0]
            w = max(0, min(100, match)) / 100.0
            tally[g] += w
            total += w
    if not tally:
        return "", "no similar artists with a genre"
    g, w = tally.most_common(1)[0]
    if total >= VOTE_MIN and w / total >= VOTE_SHARE:
        return g, "similar artists: %d%% %s" % (round(100 * w / total), g)
    return "", "similar artists disagree"


def find_genres(blank, rows, spotify, offline=False):
    """Returns {vid: (genre or '', how)} for rows with an empty Genre cell."""
    import similar_artists
    known = known_genres(rows, spotify)
    sheet_cache = load_json(SHEET_CACHE, {"artist": {}, "track": {}})
    sheet_cache.setdefault("artist", {})
    sp_cache = load_json(SPOTIFY_CACHE, {"songs": {}, "artists": {}})
    free = load_json(FREE_CACHE, {})
    deezer = load_json(DEEZER_CACHE, {})
    by_artist = {}
    state = {"mb": not offline, "dz": not offline}
    for r in blank:
        if r["name"] in by_artist:
            continue
        names = [r["name"]] + [k for k in similar_artists.keys(r["name"]) if k != r["name"]]
        best = ("", "nothing found")
        for name in names:      # "Joan Jett & The Blackhearts": try the whole name, then each artist in it
            best = genre_for(name, known, sheet_cache, sp_cache, free, deezer, state)
            if best[0]:
                break
        by_artist[r["name"]] = best
    save_json(FREE_CACHE, free, compact=False)
    save_json(SHEET_CACHE, sheet_cache, compact=False)
    save_json(DEEZER_CACHE, deezer, compact=False)
    return {r["vid"]: by_artist[r["name"]] for r in blank}


def genre_for(name, known, sheet_cache, sp_cache, free, deezer, state):
    """(genre, how) for one artist name, or ('', why not)."""
    from spotify_enrich import genre_from_tags
    import genre_free
    import similar_artists
    n = norm(name)
    # 1. an artist you already gave a genre (on the sheet or in the Spotify list)
    if n and known.get(n):
        return known[n].most_common(1)[0][0], "same artist"
    # 2. tags saved by earlier lookups, then MusicBrainz (free, about 1 call a second)
    tags = cached_tags(name, sheet_cache, sp_cache, free)
    if tags is None and state["mb"] and name not in free:
        got = genre_free.musicbrainz(name)
        if isinstance(got, tuple):
            say("  MusicBrainz did not answer (%s); skipping it this run." % got[1])
            state["mb"] = False
        else:
            free[name] = {"t": got, "s": "MusicBrainz" if got else ""}
            if got:
                sheet_cache["artist"].setdefault(name.lower(), got)   # so similar_artists can use them next time
            tags = got or None
    g = genre_from_tags(tags) if tags else ""
    if g:
        return g, "artist tags"
    # 3. a guess from similar artists you already have
    d = deezer.get(n)
    if d is None and state["dz"] and n:
        got = similar_artists.deezer_similar(name)
        if isinstance(got, tuple):
            say("  Deezer did not answer (%s); skipping it this run." % got[1])
            state["dz"] = False
        else:
            deezer[n] = d = got
    g, how = vote(d.get("sims") if isinstance(d, dict) else None, known)
    return (g, "guess, " + how) if g else ("", how)


def write_genres(cfg, picks):
    """POST {vid: genre} to the Apps Script. Returns its answer dict."""
    body = json.dumps({"token": cfg["token"], "genres": picks}).encode("utf-8")
    req = urllib.request.Request(cfg["url"], data=body, headers={"Content-Type": "text/plain;charset=utf-8",
                                                                  "User-Agent": "crate-digger/1.0"})
    with urllib.request.urlopen(req, timeout=90) as r:      # Apps Script answers through a redirect; urllib follows it
        raw = r.read().decode("utf-8", "ignore")
    try:
        return json.loads(raw)
    except ValueError:
        return {"ok": False, "error": "unexpected answer (is the Web app set to 'Anyone'?): " + raw[:120]}


# ---------- art and clips ----------
def run_tool(module, args, out_vars):
    """Runs one of the lookup scripts as its own process, with its output files moved into RUN.
    Returns True if it finished. Ctrl-C stops it and this script too."""
    sets = "".join("m.%s=%r;" % (k, v) for k, v in out_vars.items())
    code = "import sys;sys.path.insert(0,%r);import %s as m;%sm.main(sys.argv)" % (TOOLS, module, sets)
    r = subprocess.call([sys.executable, "-c", code] + args)
    if r != 0:
        say("  (%s stopped with code %d)" % (module, r))
    return r == 0


def merge_art(art, extras, clips, vids):
    """Fills only what is missing in art.json, so hand fixes are never overwritten. Returns counts."""
    got = Counter()
    for vid in vids:
        before = dict(art.get(vid) or {})
        e = dict(before)
        x = extras.get(vid) or {}
        if x.get("a") and not e.get("a"):
            e["a"], e["s"] = x["a"], x.get("s", "it")
            got["art"] += 1
        if x.get("bpm") and not e.get("bpm"):
            e["bpm"] = x["bpm"]
            got["bpm"] += 1
        if clips.get(vid) and not e.get("p"):
            e["p"] = clips[vid]
            got["clip"] += 1
        if e != before:
            art[vid] = e
    return got


def merge_similar(old, new):
    """Adds artists the old file lacks and keeps every entry it has, so a computer without
    the Mac's saved Last.fm tags never drops the matches made from them."""
    if old.get("v") != 1 or not old.get("s"):
        return new
    names = list(old["n"])
    idx = {n: i for i, n in enumerate(names)}

    def at(name):
        if name not in idx:
            idx[name] = len(names)
            names.append(name)
        return idx[name]

    s = dict(old["s"])
    have = {norm(old["n"][int(k)]) for k in s}
    for k, sims in new["s"].items():
        name = new["n"][int(k)]
        if norm(name) not in have:
            s[str(at(name))] = [[at(new["n"][i]), m] for i, m in sims]
    return {"v": 1, "n": names, "s": s}


# ---------- setup ----------
def setup():
    say("Crate Digger one-time setup\n")
    if not os.path.isdir(os.path.join(REPO, ".git")):
        raise SystemExit("This script must sit in tools/ inside your crate-digger folder from GitHub (see the setup steps).")
    cfg = load_json(CONFIG, {})
    say("1. Google Sheet link (the Web app URL of the 'Crate Digger genres' Apps Script).")
    url = input("   Paste the Web app URL%s: " % (" (Return keeps the saved one)" if cfg.get("url") else "")).strip() or cfg.get("url", "")
    if not url.startswith("https://script.google.com/"):
        raise SystemExit("That does not look like an Apps Script Web app URL (it starts with https://script.google.com/).")
    import getpass
    token = getpass.getpass("   Type the secret phrase you put in the script%s: " % (" (Return keeps the saved one)" if cfg.get("token") else "")).strip() or cfg.get("token", "")
    try:
        ans = json.loads(http_get(url + ("&" if "?" in url else "?") + urllib.parse.urlencode({"token": token}), 60).decode("utf-8", "ignore"))
    except Exception as e:
        ans = {"ok": False, "error": str(e)}
    if not ans.get("ok"):
        raise SystemExit("The script did not accept that (%s). Check the URL, the secret phrase, and that "
                         "the Web app is deployed with access 'Anyone'." % ans.get("error"))
    save_json(CONFIG, {"url": url, "token": token}, compact=False)
    os.chmod(CONFIG, stat.S_IRUSR | stat.S_IWUSR)
    say("   (The phrase does not show while you type; that is normal.)")
    say("   Sheet link works. Saved in ~/.crate-digger-sheet.json (only on this Mac).\n")

    say("2. GitHub sign-in, so the script can push.")
    if not (git("config", "credential.helper", check=False).stdout or "").strip():
        git("config", "credential.helper", "osxkeychain")
    if not git("config", "user.name", check=False).stdout.strip():
        git("config", "user.name", "thisisntaron")
    if not git("config", "user.email", check=False).stdout.strip():
        git("config", "user.email", "thisisntaron@users.noreply.github.com")
    say("   If it asks: Username = thisisntaron, Password = your GitHub token (typing it shows nothing; that is normal).")
    r = subprocess.call(["git", "-C", REPO, "push", "--dry-run"])
    if r != 0:
        raise SystemExit("GitHub did not accept the sign-in. Check the token (it needs Contents: Read and write on crate-digger) and run --setup again.")
    say("   GitHub sign-in works and is saved in your Keychain.\n")

    say("3. Desktop icon.")
    path = os.path.join(HOME, "Desktop", "Crate Digger Update.command")
    with open(path, "w") as f:
        f.write('#!/bin/bash\ncd "%s"\n"%s" tools/crate_sync.py 2>&1 | tee "$HOME/.crate-digger-run/last-run.log"\n'
                'read -p "Done. Press Return to close."\n' % (REPO, "/usr/bin/python3"))
    os.chmod(path, 0o755)
    os.makedirs(RUN, exist_ok=True)
    say("   Made 'Crate Digger Update' on your Desktop. Double-click it to run everything.\n")
    say("Setup finished.")


# ---------- the run ----------
def main(argv):
    if "--setup" in argv:
        return setup()
    dry = "--dry-run" in argv
    hold = "--hold-guesses" in argv
    offline = "--offline-test" in argv      # used only to test this script without the internet
    started = time.time()
    os.makedirs(RUN, exist_ok=True)
    report = []
    if not os.path.isdir(os.path.join(REPO, ".git")):
        raise SystemExit("This script must sit in tools/ inside your crate-digger folder from GitHub (see the setup steps).")
    cfg = load_json(CONFIG, {})
    if not dry and not (cfg.get("url") and cfg.get("token")):
        raise SystemExit("Run the one-time setup first:  python3 %s --setup" % os.path.abspath(__file__))
    if subprocess.call(["which", "sips"], stdout=subprocess.DEVNULL) != 0:
        raise SystemExit("This needs the sips tool that shrinks album covers (built into macOS; the home server has a stand-in).")

    banner(1, "Getting the latest app from GitHub")
    dirty = [l for l in git("status", "--porcelain").stdout.splitlines()
             if l[3:].strip() not in COMMIT_PATHS and not l.startswith("??")]
    if dirty:
        raise SystemExit("Some files in %s were changed by hand:\n  %s\nSave them elsewhere or undo them "
                         "(git -C %s checkout -- <file>), then run again." % (REPO, "\n  ".join(dirty), REPO))
    leftover = [l[3:].strip() for l in git("status", "--porcelain", "--", *COMMIT_PATHS).stdout.splitlines()
                if not l.startswith("??")]
    if leftover and not dry:
        # an earlier run stopped before saving: keep its work as a local commit, it is pushed below
        git("add", "--", *leftover)
        git("commit", "--quiet", "-m", "Save changes left from before (crate_sync)")
    if not offline:
        r = git("pull", "--ff-only", "--quiet", check=False)
        if r.returncode != 0:
            r = git("pull", "--rebase", "--quiet", check=False)
            if r.returncode != 0:
                git("rebase", "--abort", check=False)
                raise SystemExit("Could not combine this Mac's copy with the one on GitHub:\n" + r.stdout.strip()
                                 + "\nNothing was lost. Ask Claude in your Crate Digger chat to sort it out.")
    say("  Up to date.")

    banner(2, "Downloading your Song list")
    csv_path = os.path.join(RUN, "Song list.csv")
    if offline and os.path.exists(csv_path):
        text = open(csv_path, encoding="utf-8-sig").read()
    else:
        text = http_get(CSV_URL).decode("utf-8-sig", "ignore")
        with open(csv_path, "w", encoding="utf-8") as f:
            f.write(text)
    rows = read_sheet(text)
    art = load_json(ART, {})
    spotify = load_json(SPOTIFY, [])
    blank = [r for r in rows if not r["genre"]]
    new_vids = {r["vid"] for r in rows if r["vid"] not in art}
    say("  %d songs on the sheet, %d new since last time, %d with no genre yet." % (len(rows), len(new_vids), len(blank)))

    say("  (The lookup steps below print their own notes; ignore any line that says to upload a file to Claude.)")
    banner(3, "Album art and tempo (Apple and Deezer)")
    extras_out = os.path.join(RUN, "crate-art.json")
    ok_art = run_tool("crate_extras", [csv_path], {"OUT_FILE": extras_out})
    banner(4, "30 second clips (Apple)")
    clips_out = os.path.join(RUN, "crate-previews.json")
    ok_clip = run_tool("previews_lookup", [csv_path], {"OUT": clips_out})
    extras = load_json(extras_out, {}) if ok_art else {}
    clips = load_json(clips_out, {}) if ok_clip else {}
    got = merge_art(art, extras, clips, [r["vid"] for r in rows])
    if got and not dry:
        save_json(ART, art)
    no_art = [r for r in rows if r["vid"] in new_vids and not (art.get(r["vid"]) or {}).get("a")]
    no_clip = [r for r in rows if r["vid"] in new_vids and not (art.get(r["vid"]) or {}).get("p")]

    banner(5, "Similar artists (Deezer)")
    sim_out = os.path.join(RUN, "crate-similar.json")
    if os.path.exists(sim_out):
        os.remove(sim_out)
    ok_sim = run_tool("similar_artists", [], {"DL": RUN})
    sim_added = 0
    new_sim = load_json(sim_out, {})
    if ok_sim and new_sim.get("v") == 1 and new_sim.get("s"):
        old = load_json(SIMILAR, {})
        new_sim = merge_similar(old, new_sim)
        if len(new_sim["s"]) >= 0.9 * len(old.get("s") or {}):        # never swap in a much smaller file
            sim_added = len(new_sim["s"]) - len(old.get("s") or {})
            if new_sim != old and not dry:
                save_json(SIMILAR, new_sim)
        else:
            say("  The new similar-artists file looks too small (%d vs %d artists); keeping the old one."
                % (len(new_sim["s"]), len(old.get("s") or {})))
            ok_sim = False

    banner(6, "Genres for songs with an empty Genre cell")
    picks, missed, written, guesses, found_how = {}, [], {}, [], {}
    if blank:
        found = find_genres(blank, rows, spotify, offline=offline)
        for r in blank:
            g, how = found[r["vid"]]
            found_how[r["vid"]] = how
            if g and hold and how.startswith("guess"):
                missed.append("%s - %s (maybe %s; %s)" % (r["name"], r["song"], g, how))
            elif g:
                picks[r["vid"]] = g
                if how.startswith("guess"):
                    guesses.append("%s - %s: %s (%s)" % (r["name"], r["song"], g, how[len("guess, "):]))
            else:
                missed.append("%s - %s (%s)" % (r["name"], r["song"], how))
        say("  Found %d of %d." % (len(picks), len(blank)))
        if picks and not dry:
            try:
                ans = write_genres(cfg, picks)
            except Exception as e:
                ans = {"ok": False, "error": str(e)}
            if ans.get("ok"):
                written = ans.get("written") or {}
                say("  Wrote %d genres into the sheet%s." % (len(written), (", %d already had one" % len(ans.get("kept") or {})) if ans.get("kept") else ""))
            else:
                report.append("Genres were NOT written to the sheet: %s" % ans.get("error"))
                say("  " + report[-1])
    else:
        say("  Nothing to do.")

    banner(7, "Saving to GitHub")
    changed = [l[3:].strip() for l in git("status", "--porcelain", "--", *COMMIT_PATHS).stdout.splitlines()]
    pushed = False
    if not changed:
        say("  Nothing changed in the app's data.")
    elif dry or offline:
        say("  Would commit: " + ", ".join(changed) + " (dry run, nothing saved)")
    else:
        git("add", "--", *changed)
        msg = "Update for %d new songs: %d covers, %d clips, similar artists (crate_sync)" % (len(new_vids), got["art"], got["clip"])
        git("commit", "--quiet", "-m", msg)
    ahead = git("rev-list", "--count", "@{u}..HEAD", check=False).stdout.strip()
    if ahead.isdigit() and int(ahead) > 0 and not (dry or offline):
        r = git("push", "--quiet", check=False, capture=False)
        pushed = r.returncode == 0
        if not pushed:
            report.append("The push to GitHub failed; your changes are saved and committed on this Mac. "
                          "Run  python3 %s --setup  to fix the sign-in, then run this again." % os.path.abspath(__file__))

    # ---------- summary ----------
    say("\n" + "=" * 60 + "\nSummary (%.0f minutes)\n" % ((time.time() - started) / 60) + "=" * 60)
    say("New songs: %d" % len(new_vids))
    if blank:
        say("Songs that had no genre: %d" % len(blank))
    say("Covers added: %d   clips added: %d   tempos added: %d" % (got["art"], got["clip"], got["bpm"]))
    if not ok_art or not ok_clip:
        say("  Art or clip lookups stopped early; run again to finish them.")
    say("Similar artists: %s" % (("%+d artists" % sim_added) if ok_sim else "not updated this time"))
    if blank:
        if dry:
            say("Genres found: %d of %d (dry run, not written)" % (len(picks), len(blank)))
            for r in blank:
                if r["vid"] in picks:
                    say("  %s - %s: %s (%s)" % (r["name"], r["song"], picks[r["vid"]], found_how[r["vid"]]))
        else:
            say("Genres written to the sheet: %d of %d" % (len(written), len(blank)))
            for r in blank:
                if r["vid"] in written and r["vid"] in found_how and not found_how[r["vid"]].startswith("guess"):
                    say("  %s - %s: %s (%s)" % (r["name"], r["song"], written[r["vid"]], found_how[r["vid"]]))
    if guesses:
        say("Guessed from similar artists (check these, fix any by hand in the sheet):")
        for g in guesses:
            say("  " + g)
    if missed:
        say("No genre found (type one in column G by hand):")
        for m in missed:
            say("  " + m)
    if no_art:
        say("New songs with no cover (they get a drawn sleeve): " + ", ".join(r["name"] + " - " + r["song"] for r in no_art[:12])
            + (" and %d more" % (len(no_art) - 12) if len(no_art) > 12 else ""))
    if no_clip:
        say("New songs with no Apple clip (they use the synth preview): " + ", ".join(r["name"] + " - " + r["song"] for r in no_clip[:12])
            + (" and %d more" % (len(no_clip) - 12) if len(no_clip) > 12 else ""))
    if not (ok_art and ok_clip) and not offline:
        report.append("Art or clip lookups did not finish.")
    for line in report:
        say("PROBLEM: " + line)
    if pushed:
        say("\nPushed to GitHub. The app updates in about a minute; refresh it then.")
    return 1 if report else 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except KeyboardInterrupt:
        print("\nStopped. Nothing was pushed. Run again later; it continues where it left off.")
        sys.exit(1)
    except RuntimeError as e:
        print("\n" + str(e))
        sys.exit(1)
