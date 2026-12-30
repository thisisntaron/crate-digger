package app.cratedigger;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.hardware.display.DisplayManager;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.Display;
import android.view.KeyEvent;
import android.view.View;
import android.view.WindowManager;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import org.json.JSONObject;

/**
 * Crate Digger for the Retroid Pocket Duo. The top screen runs the whole web app. If a second display
 * is present, the bottom screen shows the deck picker and the two pages talk through relay().
 */
public class MainActivity extends Activity {
    static String url(String role) {
        return "https://" + WebHost.HOST + "/index.html?role=" + role;
    }

    WebHost host;
    private WebView top;
    private String topRole = "main";
    private volatile BottomScreen bottom;
    private DisplayManager dm;

    private final DisplayManager.DisplayListener listener = new DisplayManager.DisplayListener() {
        @Override
        public void onDisplayAdded(int id) {
            checkDisplays();
        }

        @Override
        public void onDisplayRemoved(int id) {
            checkDisplays();
        }

        @Override
        public void onDisplayChanged(int id) {
            // nothing: a changed display keeps its presentation
        }
    };

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        int vc = 1;
        try {
            PackageInfo pi = getPackageManager().getPackageInfo(getPackageName(), 0);
            vc = pi.versionCode;
        } catch (Exception e) {
            // keep 1
        }
        host = new WebHost(this, vc);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        top = makeWebView(this, "top");
        setContentView(top);
        dm = (DisplayManager) getSystemService(Context.DISPLAY_SERVICE);
        // with a second screen the second screen runs the app and this one only shows what is going on
        topRole = findOther() != null ? "info" : "main";
        top.loadUrl(url(topRole));
        host.updateAsync();
        dm.registerDisplayListener(listener, new Handler(Looper.getMainLooper()));
    }

    @Override
    protected void onResume() {
        super.onResume();
        checkDisplays();
    }

    @Override
    protected void onDestroy() {
        super.onDestroy();
        try {
            dm.unregisterDisplayListener(listener);
        } catch (Exception e) {
            // ignore
        }
        BottomScreen bs = bottom;
        bottom = null;
        if (bs != null) {
            try {
                bs.dismiss();
            } catch (Exception e) {
                // ignore
            }
        }
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) {
            getWindow().getDecorView().setSystemUiVisibility(
                    View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                            | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                            | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                            | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                            | View.SYSTEM_UI_FLAG_FULLSCREEN
                            | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY);
        }
    }

    // ---------------------------------------------------------------- web views

    WebView makeWebView(Context c, final String role) {
        WebView w = new WebView(c);
        WebSettings s = w.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setAllowFileAccess(false);
        s.setSupportMultipleWindows(false);
        w.addJavascriptInterface(new BusBridge(this, role), "Bus");
        w.setWebViewClient(new WebViewClient() {
            @Override
            public WebResourceResponse shouldInterceptRequest(WebView v, WebResourceRequest r) {
                return host.serve(r);
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                if (WebHost.HOST.equals(r.getUrl().getHost())) return false;
                try {
                    Intent i = new Intent(Intent.ACTION_VIEW, r.getUrl());
                    i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                    startActivity(i);
                } catch (Exception e) {
                    // no app can open it
                }
                return true;
            }
        });
        w.setWebChromeClient(new WebChromeClient());
        return w;
    }

    // ---------------------------------------------------------------- two screens

    private Display findOther() {
        try {
            Display mine = getWindowManager().getDefaultDisplay();
            Display[] cand = dm.getDisplays(DisplayManager.DISPLAY_CATEGORY_PRESENTATION);
            if (cand == null || cand.length == 0) cand = dm.getDisplays();
            for (Display d : cand) {
                if (d.getDisplayId() != mine.getDisplayId() && d.isValid()) return d;
            }
        } catch (Exception e) {
            // no second display
        }
        return null;
    }

    private void checkDisplays() {
        try {
            Display other = findOther();
            BottomScreen cur = bottom;
            if (other == null) {
                if (cur != null) {
                    bottom = null;
                    try {
                        cur.dismiss();
                    } catch (Exception e) {
                        // ignore
                    }
                }
                if (!"main".equals(topRole)) {
                    topRole = "main";
                    top.loadUrl(url("main"));
                }
                return;
            }
            if (cur != null && cur.getDisplay() != null && cur.getDisplay().getDisplayId() == other.getDisplayId()) return;
            if (cur != null) {
                bottom = null;
                try {
                    cur.dismiss();
                } catch (Exception e) {
                    // ignore
                }
            }
            if (!"info".equals(topRole)) {
                topRole = "info";
                top.loadUrl(url("info"));
            }
            BottomScreen bs = new BottomScreen(this, other);
            bs.show();
            bottom = bs;
        } catch (Exception e) {
            // a display that cannot take a presentation: stay on one screen
        }
    }

    /** The page that runs the app: the second screen when there is one, else the first. */
    private WebView appView() {
        BottomScreen bs = bottom;
        if (bs != null && bs.web != null) return bs.web;
        return top;
    }

    /** Called from a page's JavaScript thread: forwards a JSON message to the other screen. */
    void relay(String from, String json) {
        final WebView target;
        if ("top".equals(from)) {
            BottomScreen bs = bottom;
            target = bs == null ? null : bs.web;
        } else {
            target = top;
        }
        if (target == null) return;
        final String code = "window.__bus&&window.__bus(" + JSONObject.quote(json) + ")";
        runOnUiThread(new Runnable() {
            @Override
            public void run() {
                target.evaluateJavascript(code, null);
            }
        });
    }

    void clearMedia() {
        host.clearMedia();
    }

    private void js(final String code) {
        runOnUiThread(new Runnable() {
            @Override
            public void run() {
                WebView w = appView();
                if (w != null) w.evaluateJavascript(code, null);
            }
        });
    }

    // ---------------------------------------------------------------- controller

    private static String padName(int k) {
        switch (k) {
            case KeyEvent.KEYCODE_DPAD_UP: return "up";
            case KeyEvent.KEYCODE_DPAD_DOWN: return "down";
            case KeyEvent.KEYCODE_DPAD_LEFT: return "left";
            case KeyEvent.KEYCODE_DPAD_RIGHT: return "right";
            case KeyEvent.KEYCODE_BUTTON_A: return "A";
            case KeyEvent.KEYCODE_BUTTON_B: return "B";
            case KeyEvent.KEYCODE_BUTTON_X: return "X";
            case KeyEvent.KEYCODE_BUTTON_Y: return "Y";
            case KeyEvent.KEYCODE_BUTTON_L1: return "LB";
            case KeyEvent.KEYCODE_BUTTON_R1: return "RB";
            case KeyEvent.KEYCODE_BUTTON_START: return "START";
            case KeyEvent.KEYCODE_BUTTON_SELECT: return "SELECT";
            default: return null;
        }
    }

    @Override
    public boolean dispatchKeyEvent(KeyEvent e) {
        if (handleKey(e)) return true;
        return super.dispatchKeyEvent(e);
    }

    /** Turns controller keys into page calls. Used by both windows, since key focus follows the last touched screen. */
    boolean handleKey(KeyEvent e) {
        int k = e.getKeyCode();
        boolean down = e.getAction() == KeyEvent.ACTION_DOWN;
        String n = padName(k);
        if (n != null) {
            boolean dir = n.equals("up") || n.equals("down") || n.equals("left") || n.equals("right");
            if (down && (e.getRepeatCount() == 0 || dir)) js("window.__pad&&window.__pad('" + n + "')");
            return true;
        }
        if (k == KeyEvent.KEYCODE_BUTTON_L2 || k == KeyEvent.KEYCODE_BUTTON_R2) {
            if (e.getRepeatCount() == 0) js("window.__padTrig&&window.__padTrig(" + down + ")");
            return true;
        }
        return false;
    }

    @Override
    public void onBackPressed() {
        js("window.__pad&&window.__pad('B')");
    }
}
