package app.cratedigger;

import android.webkit.JavascriptInterface;

/** The object the web pages see as window.Bus. */
final class BusBridge {
    private final MainActivity act;
    private final String role;

    BusBridge(MainActivity act, String role) {
        this.act = act;
        this.role = role;
    }

    /** Sends a JSON message to the other screen's page. */
    @JavascriptInterface
    public void post(String json) {
        act.relay(role, json);
    }

    /** Deletes the saved clips and covers. */
    @JavascriptInterface
    public void clearMedia() {
        act.clearMedia();
    }
}
