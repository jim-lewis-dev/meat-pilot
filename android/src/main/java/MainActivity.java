package dev.jimlewis.meatpilot;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.graphics.Color;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.window.OnBackInvokedDispatcher;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import androidx.webkit.WebViewAssetLoader;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONObject;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class MainActivity extends Activity {
    private static final String START_PAGE = "https://appassets.androidplatform.net/assets/index.html";
    private static final int OPEN=1, NEW=2, COPY=3, IMPORT=4, EXPORT=5, LEGACY=6, MIGRATED=7, EDIT_COPY=8;
    private static final int READ=Intent.FLAG_GRANT_READ_URI_PERMISSION, WRITE=Intent.FLAG_GRANT_WRITE_URI_PERMISSION;
    private final ExecutorService files = Executors.newSingleThreadExecutor();
    private volatile DocumentStore store;
    private FrameLayout content;
    private WebView web;
    private boolean ready;
    private static final int LAN_PERMISSION = 120;
    private PeerSession peers;
    private String permissionRequest;
    private final Handler mainThread = new Handler(Looper.getMainLooper());
    private String revision = "";
    private final Runnable checkWorkbook = new Runnable() {
        public void run() {
            DocumentStore active = store;
            if (ready && active != null && peers.enabled()) {
                String stamp = active.revision();
                if (!stamp.equals(revision)) { revision = stamp; refresh(); }
            }
            mainThread.postDelayed(this, 4000);
        }
    };
    private String exportId="";
    private Uri migrateSource;

    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        peers = PeerSession.get(this);
        if (saved != null) {
            exportId = saved.getString("export", "");
            String source = saved.getString("legacy");
            if (source != null) migrateSource = Uri.parse(source);
        }
        content = new FrameLayout(this);
        content.setBackgroundColor(Color.rgb(244, 244, 237));
        content.setOnApplyWindowInsetsListener((view, insets) -> {
            Insets safe = insets.getInsets(WindowInsets.Type.systemBars()
                | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
            view.setPadding(safe.left, safe.top, safe.right, safe.bottom);
            return WindowInsets.CONSUMED;
        });
        setContentView(content);
        int darkIcons = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
            | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
        getWindow().getInsetsController().setSystemBarsAppearance(darkIcons, darkIcons);
        getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
            OnBackInvokedDispatcher.PRIORITY_DEFAULT, this::handleBack);
        TextView splash = new TextView(this);
        splash.setText("Opening Meat Pilot…");
        splash.setGravity(android.view.Gravity.CENTER);
        content.addView(splash);
        files.execute(() -> {
            try {
                PeerSession.initializePython(this);
                store = new DocumentStore(getApplicationContext());
                runOnUiThread(() -> { if (!isDestroyed()) showWeb(); });
            } catch (Exception e) {
                runOnUiThread(() -> splash.setText("Could not open Meat Pilot.\n" + message(e)));
            }
        });
    }

    @Override public void onSaveInstanceState(Bundle out) {
        out.putString("export", exportId);
        if (migrateSource != null) out.putString("legacy", migrateSource.toString());
        super.onSaveInstanceState(out);
    }
    private void showWeb() {
        web = new WebView(this);
        web.setBackgroundColor(Color.rgb(247,247,240));
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setAllowFileAccess(false);
        web.getSettings().setAllowContentAccess(false);
        web.getSettings().setBlockNetworkLoads(true);
        web.getSettings().setTextZoom(100);
        WebViewAssetLoader assets = new WebViewAssetLoader.Builder()
            .addPathHandler("/assets/", new WebViewAssetLoader.AssetsPathHandler(this)).build();
        web.setWebViewClient(new WebViewClient() {
            @Override public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest req) {
                return assets.shouldInterceptRequest(req.getUrl());
            }
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) { return true; }
            @Override public void onPageFinished(WebView view, String url) {
                ready = START_PAGE.equals(url);
            }
        });
        web.addJavascriptInterface(new Bridge(), "MeatPilot");
        content.removeAllViews();
        content.addView(web);
        web.loadUrl(START_PAGE);
    }
    @Override public void onStart() {
        super.onStart();
        peers.foreground(true);
        mainThread.post(checkWorkbook);
    }
    @Override public void onStop() {
        mainThread.removeCallbacks(checkWorkbook);
        peers.foreground(false);
        super.onStop();
    }
    @Override public void onResume() { super.onResume(); if (ready) refresh(); }
    private String message(Exception e) { return e.getMessage()==null ? e.getClass().getSimpleName() : e.getMessage(); }
    private void refresh() {
        if (ready && web != null) web.evaluateJavascript("window.meatPilotRefresh && window.meatPilotRefresh()", null);
    }
    private void notice(String message) {
        if (isDestroyed()) return;
        if (ready) web.evaluateJavascript("window.meatPilotNotice && window.meatPilotNotice("+JSONObject.quote(message)+",true)", null);
        else Toast.makeText(this, message, Toast.LENGTH_LONG).show();
    }
    final class Bridge {
        @JavascriptInterface public String call(String method, String payload) {
            try {
                JSONObject result = store.call(method, payload);
                if (result.optBoolean("ok") && peers.enabled() && ("save".equals(method) || "delete".equals(method)
                        || "import_model".equals(method) || "add_tests".equals(method))) SyncJob.schedule(MainActivity.this, true);
                return result.toString();
            }
            catch (Exception e) { return "{\"ok\":false,\"error\":"+JSONObject.quote(message(e))+"}"; }
        }
        @JavascriptInterface public void peer(String id, String action, String json) {
            if ("enable".equals(action) && !peers.allowed()) {
                runOnUiThread(() -> {
                    if (permissionRequest != null) { peerResult(id, null, "A permission request is already open."); return; }
                    permissionRequest = id;
                    requestPermissions(new String[]{PeerSession.LAN}, LAN_PERMISSION);
                });
            } else runPeer(id, action, json);
        }
        @JavascriptInterface public void pick(String action) { runOnUiThread(() -> pickFile(action)); }
    }

    private void runPeer(String id, String action, String json) {
        try {
            JSONObject payload = new JSONObject(json);
            peers.execute(action, payload, store, (value, error) -> runOnUiThread(() -> peerResult(id, value, error)));
        } catch (Exception e) { runOnUiThread(() -> peerResult(id, null, message(e))); }
    }
    private void peerResult(String id, Object value, String error) {
        if (!ready || isDestroyed()) return;
        String result = error == null ? new org.json.JSONArray().put(value).toString() : "[null]";
        web.evaluateJavascript("window.MPPeer && window.MPPeer.receive(" + JSONObject.quote(id)
            + "," + result + "[0]," + (error == null ? "null" : JSONObject.quote(error)) + ")", null);
    }
    @Override public void onRequestPermissionsResult(int code, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(code, permissions, results);
        if (code != LAN_PERMISSION || permissionRequest == null) return;
        String id = permissionRequest;
        permissionRequest = null;
        if (peers.allowed()) runPeer(id, "enable", "{}");
        else peerResult(id, null, "Local network access was declined. Allow Nearby devices in Android app settings to sync.");
    }

    private void pickFile(String action) {
        try {
            if (action.startsWith("modelExport:") || action.equals("modelExport")) {
                exportId = action.length() > 12 ? action.substring(12) : "";
                createDocument(EXPORT, "application/json", "meat-pilot-model.json"); return;
            }
            switch (action) {
                case "new": createDocument(NEW,DocumentStore.ODS,"fitness-log.ods"); break;
                case "copy": createDocument(COPY,DocumentStore.ODS,"fitness-copy.ods"); break;
                case "open": openDocument(OPEN,"*/*"); break;
                case "modelImport": openDocument(IMPORT,"*/*"); break;
                case "migrate": openDocument(LEGACY,"*/*"); break;
                case "demo": change(() -> store.demo()); break;
                case "reload": refresh(); break;
                case "calc":
                    if (store.uri() == null) createDocument(EDIT_COPY,DocumentStore.ODS,store.name());
                    else openEditor(store.uri());
                    break;
                default: notice("Unknown file action.");
            }
        } catch (ActivityNotFoundException e) { notice("No document picker is available on this device."); }
    }
    private void createDocument(int code, String type, String suggested) {
        Intent intent = new Intent(Intent.ACTION_CREATE_DOCUMENT).setType(type).addCategory(Intent.CATEGORY_OPENABLE);
        intent.putExtra(Intent.EXTRA_TITLE, suggested);
        intent.addFlags(READ | WRITE | Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION);
        startActivityForResult(intent,code);
    }
    private void openDocument(int code, String type) {
        Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT).setType(type).addCategory(Intent.CATEGORY_OPENABLE);
        intent.addFlags(READ | WRITE | Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION);
        startActivityForResult(intent,code);
    }
    private void openEditor(Uri uri) {
        Intent edit = new Intent(Intent.ACTION_EDIT).setDataAndType(uri, DocumentStore.ODS).addFlags(READ | WRITE);
        try { startActivity(edit); }
        catch (ActivityNotFoundException e) {
            try { startActivity(new Intent(Intent.ACTION_VIEW).setDataAndType(uri,DocumentStore.ODS).addFlags(READ)); }
            catch (ActivityNotFoundException missing) { notice("Install an ODS-compatible spreadsheet app to open this workbook externally."); }
        }
    }

    interface Operation { void run() throws Exception; }
    private void change(Operation op) {
        files.execute(() -> {
            try { op.run(); runOnUiThread(() -> { if (!isDestroyed()) refresh(); }); }
            catch (Exception e) { runOnUiThread(() -> notice(message(e))); }
        });
    }
    @Override public void onActivityResult(int code,int result,Intent intent) {
        super.onActivityResult(code,result,intent);
        if (result != RESULT_OK || intent == null || intent.getData()==null) return;
        Uri uri = intent.getData();
        if (!"content".equals(uri.getScheme())) { notice("Choose a file through Android's document picker."); return; }
        int flags = intent.getFlags() & (READ|WRITE);
        try { getContentResolver().takePersistableUriPermission(uri,flags); }
        catch (SecurityException ignored) { /* Some providers grant access for this session only. */ }
        switch(code) {
            case OPEN: change(() -> store.openFromPicker(uri,(flags & WRITE) != 0)); break;
            case NEW: change(() -> store.create(uri,true)); break;
            case COPY: change(() -> store.create(uri,false)); break;
            case EDIT_COPY: change(() -> { store.create(uri,false); runOnUiThread(() -> openEditor(uri)); }); break;
            case IMPORT: change(() -> store.importModel(uri)); break;
            case EXPORT: String id=exportId; change(() -> store.exportModel(uri,id)); break;
            case LEGACY:
                migrateSource = uri;
                createDocument(MIGRATED,DocumentStore.ODS,"migrated-fitness.ods"); break;
            case MIGRATED:
                Uri original=migrateSource; migrateSource=null;
                if (original != null) change(() -> store.migrate(original,uri));
                else notice("Select the earlier workbook again.");
                break;
            default: break;
        }
    }

    private void handleBack() {
        if (!ready) { finish(); return; }
        web.evaluateJavascript("Boolean(window.meatPilotBack && window.meatPilotBack())", handled -> {
            if (!"true".equals(handled)) finish();
        });
    }
    @Override public void onDestroy() {
        ready=false;
        if (web != null) {
            content.removeView(web);
            web.removeJavascriptInterface("MeatPilot");
            web.destroy();
        }
        files.shutdown();
        super.onDestroy();
    }
}
