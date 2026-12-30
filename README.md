# Crate Digger

A personal web app that turns a music library into a collectible card game. Every song is a card. New songs arrive in booster packs. You sort cards into decks (each song lives in exactly one deck). Decks become playlists you can play, fuse, split and export.

It is built for one person (Aaron) and runs on a phone, an iPad mini in landscape, and a desktop browser. The whole app is one static page hosted on GitHub Pages.

* Live site: https://thisisntaron.github.io/crate-digger/
* Repo: https://github.com/thisisntaron/crate-digger

This README exists so the project can be rebuilt, understood and continued from scratch if every conversation, memory and local file is lost. If you are a new Claude session or a new developer, read it top to bottom once.

---

## 1. The idea in one minute

1. Songs come from two places: a Google Sheet that a Zapier automation fills whenever Aaron likes a song on YouTube ("Song list" tab), and a one-time export of his Spotify library (`spotify.json`).
2. The app turns songs the player has not seen yet into **packs of 5 cards**. Opening a pack shows the cards one by one.
3. Each card is sorted with a radial menu: put it in a deck, make a new deck, junk it, or skip. This is the "sort" step.
4. **Decks** are playlists. A deck holds up to 50 songs (`DECK_MAX`) and is "ready to export" from 30 (`EXPORT_MIN`). Decks can carry a **mood**.
5. The **Listen** tab picks a mood and offers a few decks to play in YouTube. **Roadtrips** stitch several decks into a long playlist. **Fuse** merges similar small decks. **Split** divides a big deck by artist.
6. Exporting opens the deck as a temporary YouTube queue, or (through a Mac script) makes a real private YouTube Music playlist.

Design language: dark theme, generated "sleeve" art per genre when no real cover exists, real cover art when available, short audio snippets (Apple 30 second clips, or about 22 seconds of the YouTube video).

---

## 2. Repository layout

```
index.html            The entire app: HTML, CSS and JavaScript in one file (about 190 KB)
android/               Android app for the Retroid Pocket Duo (section 4.12); built by .github/workflows/android.yml
sw.js                 Service worker: app shell cache and offline media (section 4.11)
manifest.webmanifest  PWA manifest (name, colours, icons)
README.md             This file
.gitignore            __pycache__ and *.pyc only
data/                 What the page loads at start (served as data/<name>.json)
  spotify.json          The Spotify library, about 3,860 songs, with enrichment (see section 5)
  art.json              Cover art and Apple clip URLs for YouTube-sheet songs, base64 JPEGs (about 4 MB)
  ytmap.json            Spotify id -> exact YouTube video id, {spotifyId: [videoId, score]}
  similar.json          Similar artists, top 20 per library artist (section 3.4; made by tools/similar_artists.py)
icons/                Home screen icons (180, 192 and 512 px)
cloud/                Google Apps Script for optional cloud save: cloud-sync.gs (single user, older), cloud-sync-multi.gs (per person, newer)
tools/                Mac-side Python scripts that do the lookups the browser cannot (section 7)
server/               Optional queue server for Listen in YouTube Music, runs on the home Ubuntu box in Docker (server/README.md)
```

There is no build step, no package manager and no framework. The site itself needs no server (the optional `server/` is only for Listen in YouTube Music). Editing `index.html` and pushing to `main` deploys the site. GitHub Pages serves the repo root.

---

## 3. Data sources

### 3.1 The Google Sheet ("Song list")

Aaron owns a Google Spreadsheet. A Zapier zap appends a row to its **Song list** tab whenever he likes a video on YouTube. Columns, A to G:

| Col | Header | Meaning |
|---|---|---|
| A | (checkbox) | unused by the app |
| B | Song | video title |
| C | Artist | channel name, often ends in " - Topic" (the app strips that) |
| D | album | usually blank |
| E | link | `https://www.youtube.com/embed/<11 char video id>` |
| F | date | when it was added |
| G | Genre | one of the app's genres (section 6.4). Written by the genre lookup, editable by hand |

Other tabs in the same spreadsheet: `Crate Digger Save` (hidden, written by the cloud sync script), `songs from spotify` (the original Spotify export, no longer updated), plus a few scratch tabs (`Sheet28`, `Sheet32`, `playlists`, `spotify review`).

The tab is **published to the web as CSV**, and the app reads that CSV directly. The URL is the `CSV_URL` constant near the top of the script in `index.html`. If the sheet is ever re-published, that URL changes and `CSV_URL` must be updated.

Row rules in the app (`parseRows`): needs `Song` and `link` headers; a blank title skips the row; artist loses a trailing "- Topic"; the song id is the YouTube video id from the link; if there is no video id the id is `x` plus a hash of title and artist; duplicate ids in one pass are ignored.

**Rule for assistants:** the only thing ever written back to this sheet is the Genre column of Song list. Do not edit anything else in it. Deleting a row is only done when Aaron explicitly asks.

### 3.2 Spotify library (`data/spotify.json`)

A JSON array. Each entry:

```json
{"i":"<22 char Spotify id>","t":"title","a":"artist, artist","g":"Indie rock","p":"<apple clip url>","u":"<album art url>","d":1}
```

* `i` Spotify track id. A 22 character id means "Spotify song" everywhere in the code (`isSpot(id)`).
* `g` genre (blank or "Other" means unknown).
* `p` Apple/iTunes 30 second preview URL, when found.
* `u` album art URL (Apple CDN), when found.
* `d` truthy once the song has been looked up. **Only songs with `d` become packs.** The rest wait their turn. Enrichment runs in the order packs unlock.

Songs the Spotify export has in common with the YouTube sheet were deduplicated (the sheet version wins; its Apple clip was copied into `data/art.json`).

### 3.3 `data/ytmap.json`

`{ "<spotifyId>": ["<youtube video id>", score] }`. Produced by `tools/yt_match.py` using ytmusicapi. It gives every Spotify song an exact YouTube video so the app can (a) play a 22 second snippet through the YouTube player, (b) borrow the video thumbnail as cover art when Apple has none, and (c) build exact-id YouTube queues. Score is a match confidence; hand-found links were written at 1.0. Songs without a clear match are deliberately absent.

### 3.4 `data/similar.json`

`{ "v":1, "n":[artist names], "s":{ "<index into n of a library artist>": [[<index of similar artist>, match 0-100], ...] } }`. Made on the Mac by `tools/similar_artists.py`. Source 1 is Deezer's public related-artists endpoint (no key; exact name match only; the ranked list becomes match 90 down to 40, top 20, kept including artists Aaron does not own so a "discover" feature is possible later). Source 2 fills artists Deezer cannot answer: cosine similarity of the Last.fm tags already cached on the Mac (`~/.crate-digger-spotify.json`, `~/.crate-digger-lastfm.json`), library artists only, match scored 20 to 80. Last.fm's own `artist.getSimilar` was dropped because Last.fm began requiring a Pro subscription for API keys (error 33, December 2026). The app lazy-loads it (`loadSimilar`), normalises names with `simNorm` (must match `norm()` in the script: lowercase, no accents, `&` becomes `and`, letters and digits only, leading "the" dropped) and builds `SIM[a][b]` = 0..1. Missing file means every similarity feature quietly does nothing. Used by: sort-screen deck recommendations (`recDecks`, up to 45 points), the Add songs "Similar bands" group (`addRelevance`), Fuse similar decks (`deckSim`, with a "Similar artists (X and Y)" reason). Deezer data is listener overlap too, so tiny artists often fall back to the coarser tag similarity or have nothing.

### 3.5 `data/art.json`

`{ "<videoId>": { "a": "<base64 jpeg>", "s": "yt", "p": "<apple clip url>", "bpm": <optional> } }`. Small square covers for sheet songs plus their Apple 30 second clip (`p`). `s:'yt'` means the cover came from a YouTube thumbnail and is cropped (square cover inside a 4:3 frame). An entry may hold only `p` (a clip with no cover). The app reads clips and covers only from this file; the old separate `previews.json` was never read and was merged into it and removed (2026-12-10).

If a song has no real art, the app draws a generated sleeve from the genre's motif (section 6.4).

---

## 4. The app (`index.html`)

One IIFE-style script. Section comments (`/* ---------- name ---------- */`) mark the parts, roughly in this order: state, sleeve art, synth previews, real song snippets, views, backup, cloud sync, fuse, roadtrips, mood tagging, listen, junk list, export, add songs sheet, radial menu, pack opening, actions (event delegation), reading the sheet, boot.

### 4.1 State

Everything is saved to `localStorage` under key `crate-digger-v3` as one object `S`:

```
S = {
  seq, nid,                 // counters; nid is the next pack/deck id
  opened, hold,             // opened = packs torn so far; hold = [{id, due}] recycled songs resting until opened >= due
  lroll, lcool,             // Listen cooldown: lroll = Any mood rolls so far; lcool = {deckId: roll it was played at}
  owned:  { songId: {n: order} },   // cards the player has opened
  packs:  [ {id, ids:[5 song ids]} ],  // unopened packs
  decks:  [ {id, name, ids:[...], ex?:timestamp, mood?:'chill'} ],
  songs:  { songId: {id,t,a,g} },   // metadata for every known song
  seen:   { songId: 1 },            // ids already turned into packs
  junk:   { songId: timestamp },    // cards the player threw away
  roads:  [ roadtrip configs ],
  moodv:  2                         // mood schema version; decks lose moods if this is not 2
}
```

Other keys: `crate-digger-auto` (auto advance), `crate-digger-lastbackup`, `crate-digger-cloud` and `crate-digger-cloudmeta` (cloud sync config and revision), `crate-dsort` (deck sort choice), `crate-opener` ('music' or default YouTube for queue links), `crate-longclip` ('1' when Full song previews are on).

Rules enforced by the code: a song is in at most one deck (`leaveOtherDecks`); `d.ex` marks an exported (archived) deck; moods only survive when `moodv===2`.

### 4.2 Tabs and features

* **Packs**: unopened packs. Opening shows cards face up one at a time, then a sort screen.
* **Previews**: Apple's 30 second clip is the default (also used by hold-to-preview). Buttons under the card (`-15s`, `+30s`, `Jump`) switch to the real song in YouTube's player (hidden, no end time, random start between 20% and 65% of the song) and skip around in it; they need a YouTube id (every sheet song, and Spotify songs with a `ytmap` entry). The `Full song` chip makes every preview start that way instead of the 30 second clip. On iPhone the next card's preview may need a tap in that mode, since only a shared audio element is unlocked for automatic starts.
* **Sort screen / radial menu**: per card, choose a deck, "+ New deck", Junk, or Recycle (each song rests for its own random 30 to 80 packs (`RECYCLE_MIN`, `RECYCLE_MAX`), so songs recycled together do not return together, then comes back in a "returning" pack that is offered before ordinary packs; if no packs are left, resting songs return early). A bottom row has `+ New deck`, `Junk`, `Recycle`. "Next song" and an auto advance toggle step through unsorted cards. While opening a pack the top bar has "Recycle rest" (asks for a second tap) which recycles the current and remaining cards that are not in a deck yet, and "Skip rest" which keeps them as unsorted cards.
* **Cards**: the collection grid. Filters: All, Unsorted, and per genre. Sort: Newest, Genre, Title A to Z, Artist A to Z. Search.
* **Decks**: list with search and a **sort menu** (Ready first, Most songs, Fewest songs, Name A to Z, Name Z to A, Mood low to high, Mood high to low, Newest, Oldest; stored in `crate-dsort`). Buttons: New deck, Tag moods, Fuse similar decks. Deck page: rename, add songs, remove, move, mood picker, Split by artist (30+ songs), export, archive.
* **Listen**: pick a mood ("Any mood" shows three decks from three different moods). A playlist you play sits out the next `LISTEN_COOLDOWN` (25) Any mood rolls (a roll is tapping the Any mood tile or "Show other choices"); if fewer than three are left the longest-rested ones return early; specific mood tiles are unaffected. Needs decks with at least `LISTEN_MIN` (20) songs. Plays a deck shuffled. "Open in" toggles regular YouTube vs YouTube Music. Plain `music.youtube.com/watch_videos` queues do not work, so YouTube Music mode needs the optional queue server (`server/README.md`, More tab, "YouTube Music queue server"; settings in localStorage `crate-queue`, per device). With it on, Play shuffled sends the shuffled ids to the server, which makes a private YouTube Music playlist and returns a link; a "last queue" card with an Open button stays on the Listen page. If the server is unreachable or its login expired, the app opens a regular YouTube queue instead.
* **Roadtrips**: builds a long playlist (by hours) from several decks, ordered low to high energy, high to low, or deck by deck, filtered by mood.
* **More**: library sync status, backup save and load, cloud sync setup, junk list, reset.

### 4.2a Vibe and energy tags
Each deck has two tags: a vibe (`d.mood`: sad, ponderous, dreamy, angsty, upbeat shown as Happy, dancy) and an energy level (`d.en`: low, mid, high). Angry was merged into Angsty (those decks keep `d.oldmood='angry'`, which only nudges the energy suggestion up). The old energy style moods (chill, energetic) are retired (dancy stays as a vibe): on load, and on every cloud pull, a deck that had one loses it and keeps the old value as `d.oldmood` (shown as a hint in the tag queue). Energy starts untagged. A suggestion (average tempo of the deck's genres from `GEN`, nudged by the vibe or old tag, about a third each) shows as a dashed chip on the deck screen and in the tag queue, and a button on the Decks tab fills it in for every deck without one (two taps). Set both on the deck screen, or use the tag queue on the Decks tab (picking both advances to the next deck). Listen has vibe tiles plus an Energy row, and an energy pick with no vibe means any vibe. Links: `?listen=<vibe>&energy=<low|mid|high>`, or just `?energy=high`.

**Sort screen Recommended bar.** Three energy chips (Low, Med, High; tap again to clear) sit in the header row, with the vibe slider under them (it picks a vibe on release and has an x to clear). State is `ST.ren` (`low|mid|high` or null) and `ST.rvib` (slider value 0 to 5, or null), both reset whenever the sort screen opens or closes. Ranking (`recDecks`, `recTier`): energy ranks first, a deck whose energy matches gets +2000, next to it +1000 (untagged decks use their suggested energy for this, nothing is saved), then same-artist and genre fit, and the vibe only breaks ties inside a tier. Decks of the chosen energy with no artist or genre match still join the list, behind the ones that match. The full playlist list under the recommendations is ordered the same way.

### 4.2b Home screen link (`?listen=`)
`index.html?listen=any` (or `?listen=<vibe>`: sad, ponderous, dreamy, angsty, upbeat, dancy, plus an optional `&energy=low|mid|high`) picks one playlist the way the Listen tab does (with Any vibe, the vibe is picked first with each vibe equally likely, then a playlist from it; same Any mood roll counter and 25 roll cooldown, so a widget and the Listen tab share one history) and builds its queue. It waits for the cloud copy and `ytmap.json` first (8 s at most). The Listen tab shows the playlist with an `Open in YouTube Music` button and scrolls to it; one tap opens the YouTube Music app. (`&auto=1` is accepted but ignored: a redirect from a link lands in the browser's web player, only a real tap hands the link to the app.) `?tab=listen` just opens the Listen tab (used by the widget's Open Listen button). The parameters are removed from the address bar after reading. The queue server settings are per browser (`crate-queue` in localStorage), so the link has to open in the browser where the server was connected. Nothing secret goes in the link.

### 4.2c `listen.html` (the lean launcher)
Widget links (`?listen=...`) are sent from `index.html` to `listen.html` right at the top of the script, before the app loads (add `&full=1` to stay in the full app). `listen.html` is one small file with no art, no YouTube player and no cloud sync. It reads the same localStorage as the app (same origin, which is why it must stay on the same site and not on a subdomain), picks a playlist with the same Any mood cooldown, writes only `lroll` and `lcool` back, asks the queue server for the queue and shows one big Open button. Without queue server settings it shows a plain YouTube link instead. Because it skips the cloud, a cooldown change made here reaches the cloud the next time the app saves something.

### 4.3 Key constants

```
PACK_SIZE=5   DECK_MAX=50   EXPORT_MIN=30   LISTEN_MIN=20   LISTEN_COOLDOWN=25   RECYCLE_MIN=30   RECYCLE_MAX=80
FUSE_SKIP=55  FUSE_MOOD_GAP=1   REC_MAX=6   REC_MOOD_SPAN=2
MIN_PER_SONG=3.5 (minutes, for roadtrip length)
```

### 4.4 Moods

Nine moods, ordered low to high energy in `MOODS`: sad, ponderous, dreamy, chill, angsty, dancy, upbeat, energetic, angry (each has a hue `h`). `moodRank(d)` is the index (99 = untagged). Fuse only suggests merging decks whose moods are within 1 step (`FUSE_MOOD_GAP`), and gives a small score bonus for matching moods. Recommendations in Listen span at most `REC_MOOD_SPAN` steps.

### 4.5 Deck splitting

`splitByArtist(ids, k)`: groups songs by first artist (split on `, & + feat ft with x`), then greedily places the largest groups into the lightest part that still fits, so one artist is never divided unless that artist alone exceeds `DECK_MAX`. Songs keep their original order inside each part. Parts keep the deck's mood and are named "Name Pt N". After a split, a naming sheet lists each new deck with its top artists so it can be renamed.

### 4.6 Playback

Order of preference for a song snippet: Apple clip (`p` in data/spotify.json or data/art.json) via an `<audio>` element; else the YouTube player (`ytVid(id)` maps a Spotify id to its video through `YTMAP`) playing about 22 seconds from inside the song; else a generated synth jingle (genre scale, tempo, drums, section "synth previews"). The YouTube player lives in a hidden 200 px box (`#ytbox`) off screen.

### 4.7 Cover art priority (`artUrl`)

1. `SPX[id].u` (Apple album art for Spotify songs)
2. `ytThumb(id)`: `https://i.ytimg.com/vi/<video>/hqdefault.jpg` for Spotify songs with no Apple art but a ytmap entry
3. `data/art.json` entry (base64 turned into a blob URL)
4. generated sleeve from the genre motif

### 4.8 Export

* Deck page "Export" builds `https://www.youtube.com/watch_videos?video_ids=<ids>` (comma separated) and opens it. YouTube temporary queues take at most 50 ids, which is why `DECK_MAX` is 50. `music.youtube.com/watch_videos` opens the YouTube Music app but loads no songs, so regular YouTube is the default and Music is an optional toggle only.
* For real saved YouTube Music playlists use `tools/yt_playlists.py` on the Mac (section 7).
* Exporting marks the deck `ex` (archived, shown under "Exported").

### 4.9 Backup and cloud sync

* **Backup**: More tab saves `crate-digger-backup.json` (the whole state `S` plus metadata) and can load one. On iOS it uses the share sheet; elsewhere it overwrites in place when the browser allows.
* **Cloud sync**: optional. The user pastes `cloud/cloud-sync.gs` (or `cloud/cloud-sync-multi.gs` for several people) into the sheet's Apps Script, deploys it as a Web app (execute as me, access anyone), and enters the Web app URL and a secret word in the app. The script stores the save in a hidden tab (`Crate Digger Save`) split into 40,000 character cells. It has revision numbers and the app prompts on conflict. The secret word and the Web app URL are **not** in the repo and must never be committed or pasted into chat. If lost, redeploy the script and set a new secret.

* **Merge, not overwrite**: when this device and the cloud both changed (push rejected, or pull finds both sides moved), `cloudMerge` does a 3-way merge instead of asking which side wins. The base is the snapshot taken after the last successful sync (`crate-digger-base`, from `baseOf`). `mergeStates(B,L,R)` keeps what either side added and drops what either side removed (no base means a plain union). A deck id clash is remapped; a song moved on both sides goes where this device put it; junk wins; nid, seq, opened, moodv, lroll and lcool take the max. The pre-merge local copy is kept in `crate-digger-premerge`. `showConflict` is only the fallback if the merge throws.

### 4.11 Offline mode, controller and Duo support

* **Installable offline app**: `sw.js` caches the shell (index.html, listen.html, manifest, icons) with network-first (4 s timeout) and cache fallback. Needs one online visit, then Add to Home screen / install. Media cache `crate-media-v1` is never versioned so app updates do not wipe it.
* **Take offline** (More tab): downloads Apple 30 s clips and covers into the media cache for packs where EVERY song has a clip (no YouTube offline). Chips 10 / 25 / 50 / All, Stop, "Only offline packs" toggle (`crate-offonly`), and "Remove saved songs". While offline (or with the toggle on) `choosePack` only picks saved packs. Roughly half of all sealed packs are fully clipped. Cover and clip hosts (itunes.apple.com, mzstatic.com) are served from the media cache only; the CORS download is tried first and an opaque no-cors copy is the fallback (cannot be range-seeked as well).
* **Controller / keyboard** (`PAD`, `padPress`): D-pad or left stick moves focus between buttons by position, A clicks, B or Escape goes back, X plays or stops the focused song (or the current card), a trigger previews while held, Y toggles auto preview, LB / RB switch tabs, Start taps the main button. Left / right on a slider changes it. Keyboard equivalents: arrows, Enter, Escape, X, Y, `[` and `]`. A `.gp-on` class (removed on any pointer press) shows a white focus ring. Listed on the More tab.
* **Phase 2**: see 4.12.

### 4.12 Android app (two screens)

`android/` is a small native shell (plain Android framework, no libraries, package `app.cratedigger`). Build: push a change under `android/` (or run the "Android APK" workflow by hand); GitHub Actions builds `crate-digger.apk` and publishes it as the `android-latest` release (stable link: `https://github.com/thisisntaron/crate-digger/releases/download/android-latest/crate-digger.apk`). Open that link in the Duo's browser and install (allow "install unknown apps" for the browser once). The APK is signed with `android/crate-digger.keystore` (password `crate-digger`, committed on purpose so every build has the same key and updates install over the old one; it protects nothing, so only install APKs you downloaded yourself from this release).

* **Web code**: `index.html`, `listen.html`, the manifest and `data/*.json` are copied into the APK (`assets/web`), so the first launch works with no connection. On each launch, when online, `WebHost.updateAsync` fetches newer copies from the site (`https://thisisntaaronswebsite.com/crate-digger/`, falling back to the github.io address) with ETag checks into `files/web`, used from the next launch. A new APK wipes those downloads first. Only a change to the Java or the `Bus` protocol needs a new APK.
* **Origin**: pages load from `https://appassets.androidplatform.net/` (served by `shouldInterceptRequest`), so localStorage works. The service worker is not registered in the app.
* **Clips and covers offline**: requests to itunes.apple.com, mzstatic.com and ytimg.com go through the shell, which saves each file in `files/media` (with Range support) and serves it from there when there is no connection. "Take offline" just fetches the files so they get saved; "Remove saved songs" calls `Bus.clearMedia()`.
* **Two screens**: if `DisplayManager` has a second display, the second screen (a `BottomScreen` `Presentation`) runs the whole app (`?role=main`) and the first screen shows a read-only "now playing" page (`?role=info`, 16:9: big card, title, artist, deck, preview state, progress dots, counts). With only one display the first screen runs the app. The shell reloads the first screen when a display appears or goes away. The main page owns all state; after changes it posts a small `{t:'state',...}` message (card HTML, song, deck, counts, `play`, current tab and deck) through `window.Bus.post`; the shell relays it to the other WebView's `window.__bus`. The info page posts `{t:'hello'}` when it loads so the main page sends state again. The info page never saves.
* **Wide layout** (`body.hw`, landscape): the tab bar becomes a left rail with L1 / R1 badges, the page uses the full width, deck and track lists are two columns, and the sort screen gives the playlist tiles 8/13 of the width.
* **Button badges**: `badgeScan` (a MutationObserver in the main page) stamps `data-pad` on buttons; CSS draws it as a small pill. PlayStation-style: B (bottom button) = confirm: selects the focused control, Open pack, Tear, Open next pack; A = back: Close / Done / Cancel / Back; Y = play or stop preview; X = Recycle; R1 = Next song / Next card (while sorting) and next tab (otherwise); L1 = Auto preview (while sorting) and previous tab (otherwise); Start = Next / Create in the new-deck panel and Done on the keyboard; Select = + New deck; L2 / R2 = hold to preview. With the keyboard open X is backspace and Y is space. Junk has no button on purpose. The Duo labels its face buttons Nintendo style but Android reports them by position, so `__pad` swaps A/B and X/Y (`PADLAB`) to match the printed labels.
* **Dual mode**: when the info page says hello the main page gets `body.dual`; the sort screen then hides the card art, title and artist (only the top screen shows them) and keeps the preview controls. The left column shrinks to about a quarter so the playlist tiles get four columns and five rows; the sort buttons stack.
* **On-screen keyboard** (`vkbOpen`, `vkbKey`): text and search inputs in the Duo app are made read-only with `inputmode=none` and open an app-drawn keyboard (`#vkb`) so typing always happens on the screen in use, not wherever Android decides to put its own keyboard. Touch or D-pad and A to type. New deck is three steps: name (keyboard), mood, energy; Start moves forward and the last step creates it.
* **Controller**: the shell (both windows, since key focus follows the last touched screen) turns D-pad, A, B, X, Y, L1, R1, Start, Select and L2 / R2 key events into `window.__pad(name)` / `window.__padTrig(on)`; Back acts as B.
* Known gaps: layout is tuned from screenshots, not a real Duo; YouTube previews in the app are untested.

### 4.10 Genres (`GEN`)

20 genres, each with a hue, a motif for generated art, and synth parameters (scale, bpm, instruments, drum patterns):

Pop punk, Rock, Americana, Soul, Folk, Ambient, Indie, Electronic, Post-rock, Hip hop, Synthpop, Pop, Latin pop, Indie rock, Indie pop, Dream & lo-fi, Psych & garage, Punk & hardcore, Alt & post-punk, Other.

Anything the sheet calls a genre the app does not know becomes **Other** (function `gname`). Blank also shows as Other. The Genre column should use exactly these names with this capitalization ("Indie rock", not "indie rock").

---

## 5. How a song gets its details

| Detail | YouTube sheet songs | Spotify songs |
|---|---|---|
| Genre | Last.fm artist tags, mapped by rules, written to sheet column G | Last.fm tags mapped in `spotify_enrich.py`, stored as `g` |
| Cover art | iTunes cover, or the YouTube thumbnail for "Topic" uploads, into `data/art.json` | Apple art URL `u`; else YouTube thumbnail via ytmap |
| Clip | iTunes 30 second preview into the `p` field in `data/art.json` | Apple preview `p`; else YouTube snippet via ytmap |
| Exact video | the id in the link | `data/ytmap.json` |

When Last.fm has nothing (small bands), genres are set by hand or by web search. Hand labels always win and are never overwritten.

---

## 6. Day-to-day operations (what Aaron and Claude do)

### 6.1 New songs arrive
Nothing to do. Zapier adds rows; the app picks them up on load and makes packs.

### 6.2 Get genre, art and clips for newly added YouTube songs
On the Mac, double-click `run-update-songs.command` in Downloads (section 7.2). It writes `song-genres.csv`, `crate-art.json`, `crate-previews.json` to Downloads. Then (Claude, with the files uploaded):
1. Write the genres into column G of Song list for the new rows only.
2. Merge `crate-art.json` into `data/art.json` and copy each clip from `crate-previews.json` into that song's `p` (a clip-only entry `{"p": url}` is fine).
3. Commit and push.

### 6.3 Enrich more Spotify songs
`python3 crate_update.py spotify 600` (or the launcher). Produces `crate-spotify.json` with new `g`, `p`, `u`, `d`. Merge into `data/spotify.json` by id, never dropping hand-made fixes. Then run `yt_match.py` for new songs, merge `crate-ytmap.json` into `data/ytmap.json`.

### 6.4 Fix "Other" and blank genres
Last.fm tag calls now need a paid Pro key (error 33, December 2026), so new tags come from `tools/genre_free.py` (MusicBrainz, exact name match only; low hit rate on obscure bands). The other route is a neighbor vote: guess an artist's genre from the genres of its similar artists in `data/similar.json` (leave-one-out accuracy about 74% against 46% for always guessing Indie rock; only artists with at least 1.0 of vote weight and a 50% share are guessed). Guesses are shown to Aaron before anything is applied. On 2026-12-09 this placed 67 songs; about 244 obscure one-song Spotify tracks are still "Other" and get labelled while listening.

### 6.5 Duplicates
Two checks, both report only. `tools/dupe_check.py` runs at the end of `crate_update.py all` and `songs` (also standalone: `python3 dupe_check.py "Song list.csv"`), writes `crate-dupes.txt` to Downloads and lists each group with where every copy lives. The app has the same check on the More tab ("Possible duplicates", `dupGroups` in `index.html`): per group, Junk a copy (leaves decks and unopened packs, restorable from Junk) or Keep both (stored in `S.dupeok`). Both match on normalised title plus first artist, ignoring "- Topic", remaster, mono, stereo, version, edit, deluxe, bonus, explicit and feat brackets; Live versions are not matched.

A song can exist as a sheet row and as a Spotify entry. Dedupe by normalised title plus first artist (strip "- Topic", brackets, "remaster"). Keep the sheet row, remove the Spotify entry from `data/spotify.json` and `data/ytmap.json`, copy its Apple clip into that row's `p` in `data/art.json`. Same song twice inside the sheet (for example "No Surprises" and "No Surprises (Remastered)"): ask before deleting a row.

### 6.6 Removing songs
Songs Aaron cannot find or no longer wants: remove from `data/spotify.json` (and `data/ytmap.json`). Sheet rows are only deleted on his explicit request. The in-app Junk list is per device state.

### 6.7 Deploying
Commit to `main` and push. GitHub Pages updates in about a minute; refresh the page. Commit messages in this project end with the attribution trailers the tooling asks for.

---

## 7. Mac tools (`tools/`)

The cloud workspace and the Linux VM Claude uses **cannot reach Apple (iTunes), YouTube or Last.fm**. Those lookups run on Aaron's Mac in Terminal, with the standard macOS `python3` and no installs (except yt_match, which makes its own venv). Results are saved in `~/Downloads`, uploaded to the chat, and merged into the repo by Claude.

### 7.1 Scripts

| Script | Purpose | Output |
|---|---|---|
| `crate_update.py` | One command to run the others. `songs` = YouTube sheet songs; `spotify [n]` = next n Spotify songs; no argument = both. It downloads the other scripts itself from the site's `tools/` folder into `~/.crate-digger-tools` | files below |
| `genre_lookup.py` | Last.fm artist tags (then track tags if the artist gives none), mapped to app genres. Needs `~/.lastfm_key` | `song-genres.csv` |
| `crate_extras.py` | Cover art (YouTube thumbnail for Topic uploads, iTunes otherwise), tempo from Deezer, shrunk with `sips` | `crate-art.json` |
| `previews_lookup.py` | Apple 30 second preview for each YouTube sheet song | `crate-previews.json` |
| `spotify_enrich.py` | Genre, Apple clip and art for Spotify songs, in pack unlock order | `crate-spotify.json` |
| `fix_missing.py` | Retries Spotify songs with no clip and no art using fuzzy matching, produces a review list for unsure matches | `crate-fixes.json` |
| `yt_match.py` | Finds the exact YouTube Music video for each Spotify song (ytmusicapi, private venv, no login) | `crate-ytmap.json` |
| `yt_playlists.py` | Creates real private YouTube Music playlists from decks using exact ids. Needs a one-time header copy (see its docstring); `list`, `--min 20`, `--again`, `--dry` options | playlists on YouTube |
| `genre_free.py` | Free tag source now that Last.fm tag calls need Pro (error 33, Dec 2026): MusicBrainz tags only (exact name, 1 call per second); Deezer album genres were tried and dropped as unreliable, so unknown artists get a genre guessed from similar artists instead. Fills only artists with no tags and writes into the caches the other tools read (`~/.crate-digger-spotify.json`, `~/.crate-digger-lastfm.json`); own cache `~/.crate-digger-freetags.json`. `--sample 40` first | `crate-genre-free-report.txt` |
| `similar_artists.py` | Similar artists for every library artist: Deezer related artists plus tag similarity fill. `--sample 50` first for a hit rate report; full run is about 4,000 Deezer calls (10 to 15 minutes), resumable, cache in `~/.crate-digger-deezer.json` | `crate-similar.json` (becomes `similar.json`), `crate-similar-report.txt` |

Apple allows about 20 lookups a minute, so the scripts sleep about 3.2 seconds between calls and cache answers in dot files in the home folder (`~/.crate-digger-*.json`, `~/.lastfm_key`). Ctrl-C is always safe and the next run resumes.

### 7.2 One-click launchers (not in the repo)

Aaron keeps small `.command` files in `~/Downloads`. They can be recreated like this (each needs `chmod +x`):

```bash
#!/bin/bash
# run-update-songs.command
cd "$HOME/Downloads"
curl -fsSL "https://thisisntaron.github.io/crate-digger/tools/crate_update.py?cb=$(date +%s)" -o crate_update.py
python3 crate_update.py songs 2>&1 | tee last-update-songs.log
read -p "Done. Press return to close."
```

The same shape works for `run-fixmissing.command` (`fix_missing.py`), `run-ytmatch.command` (`yt_match.py`) and `run-ytplaylists-*.command` (`yt_playlists.py` with `list`, `--min 10`, `--min 20`).

### 7.3 Secrets and login material

* The **Last.fm API key and secret** live only in `~/.lastfm_key` on the Mac. Never put them in the repo or in chat.
* **YouTube login headers** (`ytm-headers.txt`) are converted and deleted by `yt_playlists.py`. Never read, paste or commit them.
* The **cloud sync secret word and Web app URL** live in the app's local storage and the Apps Script, not in the repo.
* The **queue server secret word** is in `server/.env` on the server and in the app's local storage; the **YouTube Music login file** (`server/data/headers_auth.json`) lives only on the server. Both are git-ignored. Never read, paste or commit them.

---

## 8. Rebuilding from nothing

If the repo, the site and every device are gone:

1. Recreate the repo `crate-digger`, enable GitHub Pages from `main`, root folder.
2. Rebuild `index.html` from section 4 of this README. State schema (4.1), the song id rules (3.1, 3.2), the constants (4.3), and the file formats (section 3) are the contract. Keep it a single file with no dependencies.
3. Re-publish the Song list tab as CSV and set `CSV_URL`. Re-create the Zapier zap that appends to Song list (columns in 3.1).
4. Recover data: everything in `data/` is regenerable. Spotify songs can be re-exported from the `songs from spotify` tab, then run `spotify_enrich.py` and `yt_match.py`. Art and clips for sheet songs come from `crate_update.py songs`.
5. Recover progress (decks, packs, moods): the app's own backup file (`crate-digger-backup.json`, More tab) or the cloud save in the hidden `Crate Digger Save` tab of the sheet. A backup is the only copy of the user's sorting work, so keep a fresh one before large changes.
6. Recreate the Mac launchers (7.2) and the Last.fm key file.

---

## 9. Testing without the real data

Playwright (Python, Chromium) has been used against a local copy:

1. Copy the repo to a scratch folder and replace the `CSV_URL` line with a local `songs.csv` (a CSV with the columns in 3.1).
2. Serve it: `python3 -m http.server 8767` (start and stop it inside the same shell command so it does not linger).
3. Seed state before load with `page.add_init_script` that sets `localStorage['crate-digger-v3']` to a state object including `moodv:2` (otherwise decks lose their moods).
4. Click tabs with `get_by_role('button', name='Decks', exact=True)`; drive selects with `select_option`.

Past tests covered: split by artist, fuse mood gap, Listen "Any mood" showing three different moods, deck sort options and their persistence, Add songs moving a card between decks.

---

## 10. Working agreements (for Claude sessions)

These are Aaron's standing preferences for how the work is done:

* Ask clarifying questions before long, detailed work, and offer several options rather than one.
* Do not use em dashes or en dashes in writing.
* Do not be overly agreeable: challenge him when something is wrong or biased.
* Only write the Genre column of the Song list tab. Do not otherwise edit his sheet.
* Never paste the Last.fm key, login headers, cookies, secret words or Web app URLs into chat, files or commits.
* Hand labels (genres, links, name fixes) always beat automatic ones.
* After changes to data or the page, push to `main` and tell him to refresh in a minute.

---

## 11. Known limits and ideas

* About 244 Spotify songs are still genre "Other" (tiny bands with no tags and no similar artists in the library). Plan: label while listening.
* Cover thumbnails for songs matched to a regular (non "Topic") video can be letterboxed or off centre.
* YouTube Music's app ignores temporary queues, so saved playlists need `yt_playlists.py` and a fresh backup.
* Some uncertain artist or title name fixes from `crate-fixes.json` were deliberately skipped (for example Jaded juice raiders, bedfasion, Belganas, Early eyes Parasthesia, Chris farren).
* Ideas not built: a "closest to full" deck sort, last played sort, splitting into 3 or 4 parts by choice, a Genre column fill for the 14 newest songs on every run, an in-app genre editor.

---

## 12. Changelog (high level)

* Android app for the Retroid Pocket Duo: bundled web code with auto update, disk-cached clips, bottom screen deck picker (section 4.12).
* Offline mode (service worker, Take offline), 3-way cloud merge, controller and keyboard navigation (Phase 1 for the Retroid Pocket Duo).
* Duplicate check (More tab review list, `tools/dupe_check.py` in the update run).
* Angry merged into Angsty; Any vibe picks the vibe first; sort screen Recommended bar is now energy chips plus a vibe slider, energy first.
* Core app: packs, sort, decks, one deck per song, synth previews, Apple clips, YouTube snippets.
* Backup, cloud sync (single and multi user), library sync, More tab.
* Moods, Tag moods, Fuse similar decks, Roadtrips, Listen tab.
* Spotify library import with enrichment, ytmap exact ids, YouTube thumbnails as art.
* Deck cap 50, export from 30, split by artist with naming sheet, Add songs includes other decks.
* Listen "Any mood" with three distinct moods, mood-weighted fuse.
* Deck sort menu, genre cleanup (Other, blank, inconsistent labels), duplicate removal.
* Hold any listed song to preview it; sort-screen search also matches song titles.
* Optional queue server (`server/`) so Listen can start in YouTube Music.
* Last.fm similar artists (`similar.json`) feed recommendations, Add songs and Fuse.
* Genre guesses for 67 formerly Other or ungenred Spotify songs were applied 2026-12-09 from similar-artist votes (neighbors in `similar.json`, at least 50% agreement); 244 songs remain Other.
* Recycled songs rest for a random 30 to 80 packs each before returning (`S.hold` entries `{id,due,r}`, `S.opened`); "Recycle rest" button while opening a pack.
* `?listen=any` / `?listen=<mood>` home screen link (for widgets and shortcuts), one tap on the Open button then starts it.
* Full song previews (YouTube player from a random spot, `-15s`/`+30s`/`Jump`) and genre search in the sort screen (a deck matches when its songs have that genre, and the tile says e.g. `Indie rock (12)`).
* Listen playlist cooldown: a played playlist skips the next 25 Any mood rolls (`S.lroll`, `S.lcool`).
* Repo tidy 2026-12-10: data files moved to `data/`, icons to `icons/`, Apps Script to `cloud/`; removed the unused `previews.json` (merged into `data/art.json`) and the finished one-off tools `genre_retag.py` and `lastfm_check.py`.
* Add songs list is ordered by closeness to the open deck: same artist, similar bands (artists already placed in the same other decks as this deck's artists), same genre, everything else (`addRelevance`). Search keeps the same order without headers.

`git log` has the full history (about 105 commits).
- Safety sweep (`healPacks`): on load, after every sheet or cloud merge, any song already in a deck, owned or junk is dropped from packs. Packs under 5 songs are then pooled into packs of 5 (a leftover joins a pack, max 8) by `tidyPacks`.
