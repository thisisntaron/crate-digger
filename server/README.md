# Crate Digger queue server

Optional. Makes the **Listen** tab start in the **YouTube Music app** instead of regular YouTube, so plays count toward your music history and do not replace the video you were watching.

How it works: tapping Play shuffled sends the shuffled song ids to this server. It makes a private playlist called "Crate Digger <deck name>" in your YouTube Music library in one call (unofficial `ytmusicapi`, so no YouTube Data API quota and no daily limit), and returns a link that starts playing it. It keeps the last 2 playlists it made and deletes older ones. If the server cannot be reached, the app opens a regular YouTube queue instead, so Listen never just fails.

Cost on the host: about 30 to 60 MB of RAM idle, under 200 MB of disk, effectively no CPU.

## One-time setup (about an hour, on the Ubuntu server)

You need Docker with the compose plugin, and Tailscale already running on the server and your phone. In the Tailscale admin console (DNS page) turn on **MagicDNS** and **HTTPS certificates**; the app is served over HTTPS, so the server has to be too.

1. **Get the code**
   ```
   git clone https://github.com/thisisntaron/crate-digger.git
   cd crate-digger/server
   ```
2. **Make your settings file**
   ```
   cp .env.example .env
   openssl rand -hex 16        # prints a random secret word
   nano .env                   # paste it after QUEUE_TOKEN=
   ```
3. **Add your YouTube Music login file** (do this yourself; never paste its contents anywhere)
   * Easiest: your Mac already has one from `yt_playlists.py`. Copy it to the server:
     ```
     mkdir -p data
     scp ~/.crate-digger-tools/ytm-auth.json YOU@SERVER:~/crate-digger/server/data/headers_auth.json
     ```
     then on the server: `sudo chown -R 1000:1000 data && chmod 600 data/headers_auth.json`
   * If that file does not exist or no longer works, copy fresh request headers from music.youtube.com (same steps as the SETUP note at the top of `tools/yt_playlists.py`), save them on the server as `data/ytm-headers.txt`, then run:
     ```
     docker compose build
     docker compose run --rm crate-queue python setup_headers.py /data/ytm-headers.txt
     ```
     It writes `data/headers_auth.json` and deletes the text file.
4. **Start it**
   ```
   docker compose up -d --build
   curl http://127.0.0.1:8099/health      # should print {"ok": true, "auth": true}
   ```
5. **Put HTTPS in front with Tailscale Serve** (tailnet only; do not use Funnel)
   ```
   sudo tailscale serve --bg --https=8443 http://127.0.0.1:8099
   tailscale serve status                 # shows your address, like https://yourserver.yourtailnet.ts.net:8443
   ```
6. **Check from your phone** with Tailscale on: open `https://yourserver.yourtailnet.ts.net:8443/health` in Safari. You should see `{"ok": true, "auth": true}`.
7. **Connect the app**: Crate Digger, More tab, YouTube Music queue server. Paste the address (no trailing slash needed) and the secret word from step 2, tap Connect. It tests the login before saving. Then Listen, pick a mood, Play shuffled.

Settings are per device, so do step 7 on each phone or iPad.

## When something goes wrong

| What you see | Meaning | Fix |
|---|---|---|
| "Could not reach the queue server. Is Tailscale on?" and a regular YouTube queue opens | Phone has no route to the server | Turn Tailscale on (it can be set to always on), check the server is running: `docker compose ps` |
| "The server could not sign in to YouTube Music" | The login file expired (you signed out of Google, or it rotated) | Replace `data/headers_auth.json` (step 3), then `docker compose restart` |
| "Wrong secret word" | App and `.env` disagree | Re-enter it in More, or fix `QUEUE_TOKEN` and `docker compose up -d` |
| "YouTube Music would not make the queue" | YouTube changed something, or none of the songs were accepted | `docker compose logs --tail 50`, then update: `git pull && docker compose up -d --build` (this pulls the newest `ytmusicapi`) |
| The queue page opens on the web instead of the app | The browser did not hand the link to the YouTube Music app | Tap **Open in YouTube Music** under the Listen mood buttons; a real tap usually opens the app |

Useful commands: `docker compose logs -f` (live log, never contains your login or song lists), `docker compose restart`, `docker compose down`.

## Security notes

* The login file is a copy of your signed-in session. Keep `data/` and `.env` out of git (the `.gitignore` here already does), out of shared folders, and off any machine you do not control.
* The server only listens on `127.0.0.1`; Tailscale Serve is the only way in, and only devices on your tailnet can reach it. Every request also needs the secret word, and browsers are only allowed to call it from `https://thisisntaron.github.io` (`ALLOW_ORIGIN`).
* This uses an unofficial API with your real login. It is the same library and the same kind of login as `tools/yt_playlists.py`, but if YouTube changes something it can break until `ytmusicapi` is updated.

## Files

| File | Purpose |
|---|---|
| `queue_server.py` | The server (Python standard library plus `ytmusicapi`). Endpoints: `GET /health`, `GET /check`, `POST /queue` |
| `setup_headers.py` | Turns copied request headers into the login file, then deletes the text file |
| `Dockerfile`, `docker-compose.yml` | Container setup (binds to 127.0.0.1:8099, data in `./data`) |
| `.env.example` | Settings template: `QUEUE_TOKEN`, `ALLOW_ORIGIN`, `KEEP` |
