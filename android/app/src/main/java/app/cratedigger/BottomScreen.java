package app.cratedigger;

import android.app.Presentation;
import android.os.Bundle;
import android.view.Display;
import android.view.KeyEvent;
import android.webkit.WebView;

/** The second (bottom) screen: a WebView with the deck picker. */
final class BottomScreen extends Presentation {
    private final MainActivity act;
    volatile WebView web;

    BottomScreen(MainActivity act, Display display) {
        super(act, display);
        this.act = act;
    }

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        WebView w = act.makeWebView(getContext(), "bottom");
        web = w;
        setContentView(w);
        w.loadUrl(MainActivity.url("main"));
    }

    @Override
    public boolean dispatchKeyEvent(KeyEvent e) {
        if (act.handleKey(e)) return true;
        return super.dispatchKeyEvent(e);
    }
}
