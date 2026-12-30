package app.cratedigger;

import android.content.Context;
import android.content.SharedPreferences;
import android.net.ConnectivityManager;
import android.net.NetworkInfo;
import android.net.Uri;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;

import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.FilterInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.security.MessageDigest;
import java.util.HashMap;
import java.util.Map;

/**
 * Serves the web app to the WebViews from inside the APK (or from a newer copy downloaded into files/web),
 * and keeps a disk cache for song clips and covers so they play with no connection.
 */
final class WebHost {
    static final String HOST = "appassets.androidplatform.net";
    static final String[] FILES = {
            "index.html", "listen.html", "manifest.webmanifest",
            "data/spotify.json", "data/art.json", "data/ytmap.json", "data/similar.json"
    };
    static final String[] BASES = {
            "https://thisisntaaronswebsite.com/crate-digger/",
            "https://thisisntaron.github.io/crate-digger/"
    };

    private final Context ctx;
    private final File webDir;
    private final File mediaDir;

    WebHost(Context c, int versionCode) {
        ctx = c.getApplicationContext();
        webDir = new File(ctx.getFilesDir(), "web");
        mediaDir = new File(ctx.getFilesDir(), "media");
        SharedPreferences sp = ctx.getSharedPreferences("web", 0);
        if (sp.getInt("vc", -1) != versionCode) {
            // a new APK carries newer files than any older download: start from the bundled copy
            deleteAll(webDir);
            sp.edit().clear().putInt("vc", versionCode).apply();
        }
        webDir.mkdirs();
        mediaDir.mkdirs();
    }

    private static void deleteAll(File dir) {
        File[] fs = dir.listFiles();
        if (fs == null) return;
        for (File f : fs) {
            if (f.isDirectory()) deleteAll(f);
            f.delete();
        }
    }

    void clearMedia() {
        deleteAll(mediaDir);
        mediaDir.mkdirs();
    }

    boolean online() {
        try {
            ConnectivityManager cm = (ConnectivityManager) ctx.getSystemService(Context.CONNECTIVITY_SERVICE);
            NetworkInfo ni = cm.getActiveNetworkInfo();
            return ni != null && ni.isConnected();
        } catch (Exception e) {
            return true;
        }
    }

    // ---------------------------------------------------------------- requests

    WebResourceResponse serve(WebResourceRequest req) {
        Uri u = req.getUrl();
        String host = u.getHost();
        if (host == null) return null;
        if (HOST.equals(host)) return app(u.getPath());
        if (isMedia(host)) return media(req);
        return null;
    }

    private static boolean isMedia(String h) {
        return h.endsWith("itunes.apple.com") || h.endsWith("mzstatic.com") || h.endsWith("ytimg.com");
    }

    private static Map<String, String> headers() {
        Map<String, String> h = new HashMap<String, String>();
        h.put("Access-Control-Allow-Origin", "*");
        h.put("Cache-Control", "no-cache");
        return h;
    }

    private static WebResourceResponse notFound() {
        return new WebResourceResponse("text/plain", "utf-8", 404, "Not Found", headers(),
                new ByteArrayInputStream(new byte[0]));
    }

    private static String mime(String p) {
        String s = p.toLowerCase();
        if (s.endsWith(".html")) return "text/html";
        if (s.endsWith(".js")) return "text/javascript";
        if (s.endsWith(".json")) return "application/json";
        if (s.endsWith(".webmanifest")) return "application/manifest+json";
        if (s.endsWith(".png")) return "image/png";
        if (s.endsWith(".jpg") || s.endsWith(".jpeg")) return "image/jpeg";
        if (s.endsWith(".svg")) return "image/svg+xml";
        if (s.endsWith(".css")) return "text/css";
        return "application/octet-stream";
    }

    private WebResourceResponse app(String path) {
        if (path == null || path.length() == 0 || path.equals("/")) path = "/index.html";
        String p = path.substring(1);
        if (p.contains("..")) return notFound();
        try {
            File f = new File(webDir, p);
            InputStream in;
            if (f.isFile()) in = new FileInputStream(f);
            else in = ctx.getAssets().open("web/" + p);
            String m = mime(p);
            String enc = (m.startsWith("text/") || m.contains("json") || m.contains("javascript")) ? "utf-8" : null;
            return new WebResourceResponse(m, enc, 200, "OK", headers(), in);
        } catch (IOException e) {
            return notFound();
        }
    }

    // ---------------------------------------------------------------- media cache

    private static String sha1(String s) {
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-1");
            byte[] d = md.digest(s.getBytes("UTF-8"));
            StringBuilder sb = new StringBuilder();
            for (byte b : d) sb.append(String.format("%02x", b));
            return sb.toString();
        } catch (Exception e) {
            return Integer.toHexString(s.hashCode());
        }
    }

    private WebResourceResponse media(WebResourceRequest req) {
        if (!"GET".equalsIgnoreCase(req.getMethod())) return null;
        String url = req.getUrl().toString();
        String key = sha1(url);
        File f = new File(mediaDir, key);
        File m = new File(mediaDir, key + ".mime");
        if (!f.isFile() || !m.isFile()) {
            if (!online()) return notFound();
            if (!download(url, req.getRequestHeaders(), f, m, key)) {
                if (!f.isFile() || !m.isFile()) return null; // let the WebView try on its own
            }
        }
        return fromFile(f, readText(m, "application/octet-stream"), req.getRequestHeaders());
    }

    private static String readText(File f, String fallback) {
        try {
            FileInputStream in = new FileInputStream(f);
            byte[] b = new byte[(int) Math.min(f.length(), 200)];
            int n = in.read(b);
            in.close();
            if (n > 0) return new String(b, 0, n, "UTF-8");
        } catch (Exception e) {
            // fall through
        }
        return fallback;
    }

    private boolean download(String url, Map<String, String> rh, File f, File m, String key) {
        HttpURLConnection c = null;
        File tmp = new File(mediaDir, key + "." + Thread.currentThread().getId() + ".part");
        try {
            c = (HttpURLConnection) new URL(url).openConnection();
            c.setConnectTimeout(8000);
            c.setReadTimeout(15000);
            String ua = rh == null ? null : rh.get("User-Agent");
            if (ua != null) c.setRequestProperty("User-Agent", ua);
            if (c.getResponseCode() != 200) return false;
            String ct = c.getContentType();
            if (ct == null) ct = "application/octet-stream";
            int sc = ct.indexOf(';');
            if (sc > 0) ct = ct.substring(0, sc).trim();
            InputStream in = c.getInputStream();
            FileOutputStream out = new FileOutputStream(tmp);
            byte[] b = new byte[16384];
            int n;
            while ((n = in.read(b)) != -1) out.write(b, 0, n);
            out.close();
            in.close();
            FileOutputStream mo = new FileOutputStream(m);
            mo.write(ct.getBytes("UTF-8"));
            mo.close();
            if (!tmp.renameTo(f)) {
                tmp.delete();
                return f.isFile();
            }
            return true;
        } catch (Exception e) {
            tmp.delete();
            return false;
        } finally {
            if (c != null) c.disconnect();
        }
    }

    /** Stops after a fixed number of bytes (for Range requests). */
    private static final class Limited extends FilterInputStream {
        private long left;

        Limited(InputStream in, long left) {
            super(in);
            this.left = left;
        }

        @Override
        public int read() throws IOException {
            if (left <= 0) return -1;
            int r = super.read();
            if (r >= 0) left--;
            return r;
        }

        @Override
        public int read(byte[] b, int off, int len) throws IOException {
            if (left <= 0) return -1;
            int r = super.read(b, off, (int) Math.min(len, left));
            if (r > 0) left -= r;
            return r;
        }
    }

    private WebResourceResponse fromFile(File f, String mime, Map<String, String> rh) {
        long len = f.length();
        String range = null;
        if (rh != null) {
            for (Map.Entry<String, String> e : rh.entrySet()) {
                if ("range".equalsIgnoreCase(e.getKey())) range = e.getValue();
            }
        }
        Map<String, String> h = new HashMap<String, String>();
        h.put("Access-Control-Allow-Origin", "*");
        h.put("Accept-Ranges", "bytes");
        try {
            if (range != null && range.startsWith("bytes=")) {
                String[] p = range.substring(6).split("-", 2);
                long s;
                long e;
                if (p[0].trim().length() == 0) {
                    long suffix = Long.parseLong(p[1].trim());
                    s = Math.max(0, len - suffix);
                    e = len - 1;
                } else {
                    s = Long.parseLong(p[0].trim());
                    e = (p.length > 1 && p[1].trim().length() > 0) ? Long.parseLong(p[1].trim()) : len - 1;
                }
                if (e > len - 1) e = len - 1;
                if (s > e || s >= len) {
                    h.put("Content-Range", "bytes */" + len);
                    return new WebResourceResponse(mime, null, 416, "Range Not Satisfiable", h,
                            new ByteArrayInputStream(new byte[0]));
                }
                FileInputStream in = new FileInputStream(f);
                long skipped = 0;
                while (skipped < s) {
                    long k = in.skip(s - skipped);
                    if (k <= 0) break;
                    skipped += k;
                }
                h.put("Content-Range", "bytes " + s + "-" + e + "/" + len);
                h.put("Content-Length", String.valueOf(e - s + 1));
                return new WebResourceResponse(mime, null, 206, "Partial Content", h, new Limited(in, e - s + 1));
            }
            h.put("Content-Length", String.valueOf(len));
            return new WebResourceResponse(mime, null, 200, "OK", h, new FileInputStream(f));
        } catch (Exception ex) {
            return notFound();
        }
    }

    // ---------------------------------------------------------------- updates

    /** Pulls newer copies of the web files from the site when online. They are used from the next launch. */
    void updateAsync() {
        new Thread(new Runnable() {
            @Override
            public void run() {
                try {
                    updateNow();
                } catch (Exception e) {
                    // best effort
                }
            }
        }).start();
    }

    private void updateNow() {
        if (!online()) return;
        SharedPreferences sp = ctx.getSharedPreferences("web", 0);
        for (String name : FILES) {
            for (String base : BASES) {
                if (fetchOne(base + name, name, sp)) break;
            }
        }
    }

    /** true when the file is now current (downloaded or not modified). */
    private boolean fetchOne(String url, String name, SharedPreferences sp) {
        HttpURLConnection c = null;
        File dest = new File(webDir, name);
        File tmp = new File(webDir, name + ".part");
        try {
            File parent = dest.getParentFile();
            if (parent != null) parent.mkdirs();
            c = (HttpURLConnection) new URL(url).openConnection();
            c.setConnectTimeout(8000);
            c.setReadTimeout(30000);
            String etag = sp.getString("etag:" + name, null);
            if (etag != null && dest.isFile()) c.setRequestProperty("If-None-Match", etag);
            int code = c.getResponseCode();
            if (code == 304) return true;
            if (code != 200) return false;
            InputStream in = c.getInputStream();
            FileOutputStream out = new FileOutputStream(tmp);
            byte[] b = new byte[32768];
            int n;
            long total = 0;
            byte first = 0;
            while ((n = in.read(b)) != -1) {
                if (total == 0 && n > 0) first = b[0];
                out.write(b, 0, n);
                total += n;
            }
            out.close();
            in.close();
            boolean ok;
            if (name.endsWith(".json")) ok = total > 2 && (first == '[' || first == '{');
            else ok = total > 5000;
            if (ok && name.endsWith(".html")) ok = new String(readAll(tmp), "UTF-8").contains("</html>");
            if (!ok) {
                tmp.delete();
                return false;
            }
            if (dest.exists()) dest.delete();
            if (!tmp.renameTo(dest)) return false;
            String et = c.getHeaderField("ETag");
            SharedPreferences.Editor ed = sp.edit();
            if (et != null) ed.putString("etag:" + name, et);
            else ed.remove("etag:" + name);
            ed.apply();
            return true;
        } catch (Exception e) {
            tmp.delete();
            return false;
        } finally {
            if (c != null) c.disconnect();
        }
    }

    private static byte[] readAll(File f) throws IOException {
        FileInputStream in = new FileInputStream(f);
        byte[] b = new byte[(int) f.length()];
        int off = 0;
        while (off < b.length) {
            int r = in.read(b, off, b.length - off);
            if (r < 0) break;
            off += r;
        }
        in.close();
        return b;
    }
}
