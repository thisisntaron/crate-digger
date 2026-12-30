/* Crate Digger service worker: lets the app open with no connection.
   - The app files and data/*.json: network first (so updates arrive as soon as you are online), cache when offline.
   - Covers and Apple 30 second clips: only served from the saved copy made by "Take offline" (More tab). Never saved automatically.
   The media cache name never changes with app updates, so saved songs survive them. */
var SHELL = 'crate-shell-v1', MEDIA = 'crate-media-v1';
var CORE = ['./', 'index.html', 'listen.html', 'manifest.webmanifest', 'icons/icon-192.png', 'icons/icon-512.png'];

self.addEventListener('install', function (e) {
  e.waitUntil(caches.open(SHELL).then(function (c) {
    return Promise.all(CORE.map(function (u) { return c.add(u).catch(function () {}); }));
  }).then(function () { return self.skipWaiting(); }));
});

self.addEventListener('activate', function (e) {
  e.waitUntil(caches.keys().then(function (ks) {
    return Promise.all(ks.filter(function (k) { return k.indexOf('crate-shell-') === 0 && k !== SHELL; }).map(function (k) { return caches.delete(k); }));
  }).then(function () { return self.clients.claim(); }));
});

var MEDIA_HOST = /(^|\.)(itunes\.apple\.com|mzstatic\.com|ytimg\.com)$/;

self.addEventListener('fetch', function (e) {
  var req = e.request;
  if (req.method !== 'GET') return;
  var u = new URL(req.url);
  if (u.origin === self.location.origin) { e.respondWith(netFirst(req)); return; }
  if (MEDIA_HOST.test(u.hostname)) e.respondWith(mediaFirst(req));
});

function netFirst(req) {
  return new Promise(function (resolve) {
    var done = false;
    var nav = req.mode === 'navigate' || /\.html?$/.test(new URL(req.url).pathname);
    function fromCache() {
      return caches.match(req, { ignoreSearch: nav }).then(function (m) { if (m && !done) { done = true; resolve(m); return true; } return false; });
    }
    var t = setTimeout(fromCache, 4000);
    fetch(req).then(function (r) {
      clearTimeout(t);
      if (r && r.ok && r.type === 'basic') {
        var copy = r.clone();
        caches.open(SHELL).then(function (c) { c.put(req, copy); });
      }
      if (!done) { done = true; resolve(r); }
    }).catch(function () {
      clearTimeout(t);
      fromCache().then(function (ok) { if (!ok && !done) { done = true; resolve(Response.error()); } });
    });
  });
}

function mediaFirst(req) {
  return caches.open(MEDIA).then(function (c) {
    return c.match(req.url).then(function (m) {
      if (!m) return fetch(req);
      var range = req.headers.get('range');
      if (!range || m.type === 'opaque' || m.status !== 200) return m;
      return m.clone().arrayBuffer().then(function (buf) {
        var total = buf.byteLength, mm = /bytes=(\d*)-(\d*)/.exec(range);
        if (!mm) return m;
        var s = mm[1] === '' ? Math.max(0, total - parseInt(mm[2], 10)) : parseInt(mm[1], 10);
        var en = mm[1] === '' || mm[2] === '' ? total - 1 : Math.min(parseInt(mm[2], 10), total - 1);
        if (s >= total) return new Response(null, { status: 416, headers: { 'Content-Range': 'bytes */' + total } });
        return new Response(buf.slice(s, en + 1), {
          status: 206,
          headers: {
            'Content-Type': m.headers.get('Content-Type') || 'audio/mp4',
            'Content-Range': 'bytes ' + s + '-' + en + '/' + total,
            'Content-Length': String(en - s + 1),
            'Accept-Ranges': 'bytes'
          }
        });
      });
    });
  });
}
