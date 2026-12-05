package dev.jimlewis.trackmeat;

import android.content.Context;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;

import com.chaquo.python.PyObject;
import com.chaquo.python.android.AndroidPlatform;
import com.chaquo.python.Python;
import org.json.JSONArray;
import org.json.JSONObject;
import java.io.File;
import java.io.IOException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

/** Accessed on the peer executor. Slow network requests never block local logging. */
final class PeerSession {
    static final String LAN = "android.permission.ACCESS_LOCAL_NETWORK";
    private final Context context;
    private final SharedPreferences config;
    private static PeerSession instance;
    private final ExecutorService executor = Executors.newSingleThreadExecutor();
    private volatile boolean foreground;
    private PyObject service;
    static synchronized PeerSession get(Context context) {
        if (instance == null) instance = new PeerSession(context);
        return instance;
    }
    static synchronized void initializePython(Context context) {
        if (!Python.isStarted()) Python.start(new AndroidPlatform(context.getApplicationContext()));
    }
    Future<Object> submit(String action, JSONObject payload, DocumentStore store) {
        return executor.submit(() -> request(action, payload, store));
    }
    interface Callback { void done(Object value, String error); }
    void execute(String action, JSONObject payload, DocumentStore store, Callback callback) {
        executor.execute(() -> {
            try { callback.done(request(action, payload, store), null); }
            catch (Exception e) { callback.done(null, e.getMessage() == null ? e.toString() : e.getMessage()); }
        });
    }
    void foreground(boolean active) {
        foreground = active;
        executor.execute(() -> {
            try { if (active && foreground) start(); else if (!active) stop(); }
            catch (Exception e) { android.util.Log.w("TrackMeat", "Device sync lifecycle", e); }
        });
    }
    private PeerSession(Context context) {
        this.context = context.getApplicationContext();
        config = context.getSharedPreferences("device-sync", Context.MODE_PRIVATE);
        PeerHost.initialize(this.context);
    }
    boolean allowed() { return context.checkSelfPermission(LAN) == PackageManager.PERMISSION_GRANTED; }
    boolean enabled() { return config.getBoolean("enabled", false); }
    void start() throws IOException {
        if (!foreground || service != null || !enabled() || !allowed()) return;
        File directory = new File(context.getFilesDir(), "device-sync");
        if (!directory.isDirectory() && !directory.mkdirs()) throw new IOException("Could not create the sync folder.");
        initializePython(context);
        PeerHost.discovery(true);
        try {
            service = Python.getInstance().getModule("phone_peer").callAttr("start", directory.toString(), PeerHost.deviceName());
        } catch (RuntimeException e) {
            PeerHost.discovery(false);
            throw e;
        }
    }
    void stop() {
        try {
            if (service != null) {
                try { service.callAttr("request", "pair_close", "{}"); }
                finally { service.callAttr("close"); }
            }
        } finally {
            service = null;
            PeerHost.discovery(false);
        }
    }
    private Object send(String action, JSONObject payload) throws Exception {
        JSONObject reply = new JSONObject(service.callAttr("request", action, payload.toString()).toString());
        if (!reply.optBoolean("ok")) throw new IOException(reply.optString("error", "Device request failed."));
        return reply.get("data");
    }
    Object request(String action, JSONObject payload, DocumentStore store) throws Exception {
        if (action.equals("disable")) { config.edit().putBoolean("enabled", false).commit(); stop(); action = "status"; }
        if (action.equals("enable")) {
            if (!allowed()) throw new IOException("Allow nearby devices in Android settings to use device sync.");
            config.edit().putBoolean("enabled", true).commit();
            action = "status";
        }
        if (action.equals("open_copy")) {
            store.openPhoneCopy(payload.getString("key"));
            return JSONObject.NULL;
        }
        String startError = "";
        if (foreground) {
            try { start(); }
            catch (Exception e) {
                if (!action.equals("status")) throw e;
                startError = e.getMessage() == null ? e.toString() : e.getMessage();
            }
        }
        if (service == null) {
            if (action.equals("pair_close")) return JSONObject.NULL;
            if (!action.equals("status")) throw new IOException("Turn on device sync and allow local network access first.");
            return new JSONObject().put("enabled", enabled()).put("allowed", allowed()).put("running", false)
                .put("name", PeerHost.deviceName()).put("error", startError).put("peers", new JSONArray()).put("workbooks", new JSONArray()).put("copies", store.phoneCopies());
        }
        switch (action) {
            case "status":
                JSONObject status = (JSONObject) send("status", new JSONObject().put("path", store.activePath()));
                status.put("enabled", true).put("allowed", true).put("external", store.uri() != null).put("copies", store.phoneCopies());
                return status;
            case "share":
                return store.share((file, name) -> (JSONObject) send("share", new JSONObject()
                    .put("path", file.toString()).put("name", name)));
            case "join":
                JSONObject joined = (JSONObject) send("join", payload);
                store.openPeerFile(joined.getString("path"), joined.getString("name"));
                return joined;
            case "open":
                JSONArray books = ((JSONObject) send("status", new JSONObject().put("path", store.activePath()))).getJSONArray("workbooks");
                for (int i = 0; i < books.length(); i++) {
                    JSONObject b = books.getJSONObject(i);
                    if (b.getString("id").equals(payload.getString("id"))) {
                        store.openPeerFile(b.getString("path"), b.getString("name"));
                        return b;
                    }
                }
                throw new IOException("This workbook is no longer shared on this phone.");
            case "pair_open": case "pair_poll": case "pair_close": case "pair_lookup":
            case "pair_request": case "pair_approve": case "pair_cancel":
            case "available": case "unshare": case "sync": case "forget":
                return send(action, payload);
            default: throw new IOException("Unknown device sync action.");
        }
    }
}
