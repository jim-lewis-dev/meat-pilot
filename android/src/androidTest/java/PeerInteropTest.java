package dev.jimlewis.meatpilot;

import android.app.job.JobScheduler;
import android.content.Context;
import android.os.SystemClock;
import androidx.test.core.app.ApplicationProvider;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import org.json.JSONArray;
import org.json.JSONObject;
import org.junit.Test;
import org.junit.runner.RunWith;

import java.io.File;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.concurrent.TimeUnit;

import static org.junit.Assert.*;
import static org.junit.Assume.assumeTrue;

@RunWith(AndroidJUnit4.class)
public class PeerInteropTest {
    private static final String BASELINE = "2026-01-01 08:05:10";
    private static final String GYM = "2026-01-02 07:21:37";
    private static final String HOME = "2026-01-02 09:24:12";

    private static final String BACKGROUND_PHONE = "2026-01-03 07:32:41";
    private static final String BACKGROUND_HOME = "2026-01-03 09:41:53";

    private Context context;
    private PeerSession session;
    private DocumentStore store;

    private Object act(String action, JSONObject payload) throws Exception {
        return session.submit(action, payload, store).get(60, TimeUnit.SECONDS);
    }
    private JSONObject state() throws Exception {
        JSONObject reply = store.call("state", "{}");
        assertTrue(reply.optString("error"), reply.getBoolean("ok"));
        return reply.getJSONObject("data");
    }
    private JSONObject observation(String timestamp) throws Exception {
        JSONArray rows = state().getJSONArray("observations");
        for (int i=0; i<rows.length(); i++) {
            JSONObject row = rows.getJSONObject(i);
            if (row.getInt("id")==13 && timestamp.equals(row.getString("timestamp"))) return row;
        }
        return null;
    }
    private boolean has(String timestamp, int value) throws Exception {
        JSONObject row = observation(timestamp);
        return row != null && row.getDouble("value") == value;
    }
    private void correct(String timestamp, int value) throws Exception {
        JSONObject original = observation(timestamp);
        assertNotNull(original);
        JSONObject revised = new JSONObject(original.toString()).put("value", value);
        JSONObject result = store.call("save", new JSONObject().put("record", revised)
                .put("original", original).toString());
        assertTrue(result.optString("error"), result.getBoolean("ok"));
    }
    private void save(String timestamp, int value) throws Exception {
        JSONObject row = new JSONObject().put("id",13).put("timestamp",timestamp).put("value",value);
        JSONObject result = store.call("save",new JSONObject().put("record",row).toString());
        assertTrue(result.optString("error"),result.getBoolean("ok"));
    }
    private File marker(String name) {
        return new File(context.getFilesDir(), "interop-" + name);
    }
    private void mark(String name, String text) throws Exception {
        Files.write(marker(name).toPath(), text.getBytes(StandardCharsets.UTF_8));
    }
    private interface Condition { boolean holds() throws Exception; }
    private static void until(String description, Condition condition) throws Exception {
        long deadline = SystemClock.elapsedRealtime() + 150_000;
        while (SystemClock.elapsedRealtime() < deadline) {
            if (condition.holds()) return;
            SystemClock.sleep(400);
        }
        fail(description);
    }

    @Test public void desktopHistoryAndOfflineChangesConvergeOnBothDevices() throws Exception {
        String host = InstrumentationRegistry.getArguments().getString("peerFixture", "");
        assumeTrue("Run together with tests/peer_fixture.py", !host.isEmpty());
        context = ApplicationProvider.getApplicationContext();
        PeerSession.initializePython(context);
        session = PeerSession.get(context);
        store = new DocumentStore(context);
        for (String name : new String[]{"proof","joined","offline","gym","desktop-verified","background-ready",
                "background-desktop-verified","verified"})
            Files.deleteIfExists(marker(name).toPath());

        session.foreground(true);
        try {
            JSONObject enabled = (JSONObject) act("enable", new JSONObject());
            assertTrue("CI must grant ACCESS_LOCAL_NETWORK", enabled.getBoolean("allowed"));
            String phone = enabled.getString("peer_id");
            act("pair_open", new JSONObject());
            JSONObject nearby = (JSONObject) act("pair_lookup", new JSONObject().put("address", host));
            JSONArray devices = nearby.getJSONArray("devices");
            JSONObject desktop = null;
            for (int i=0; i<devices.length(); i++) {
                if ("Linux interop fixture".equals(devices.getJSONObject(i).getString("name"))) {
                    desktop = devices.getJSONObject(i);
                    break;
                }
            }
            assertNotNull("Linux fixture should be visible", desktop);
            String peer = desktop.getString("peer_id");
            JSONObject request = ((JSONObject) act("pair_request", new JSONObject().put("peer_id", peer)))
                    .getJSONObject("request");
            mark("proof", phone + " " + request.getString("number"));
            until("Pairing should persist after the desktop approves the same code", () -> {
                act("pair_poll", new JSONObject());
                JSONArray peers = ((JSONObject)act("status", new JSONObject())).getJSONArray("peers");
                return peers.length()==1 && peer.equals(peers.getJSONObject(0).getString("peer_id"));
            });
            act("pair_close", new JSONObject());

            JSONArray offered = (JSONArray)act("available", new JSONObject());
            assertEquals("Only the shared desktop workbook appears", 1, offered.length());
            JSONObject item = offered.getJSONObject(0);
            assertEquals("Interop training.ods", item.getString("name"));
            act("join", new JSONObject().put("id", item.getString("id")).put("peer_id", peer));
            assertTrue("Original desktop entry should be in the phone workbook", has(BASELINE, 3));
            mark("joined", "yes");
            until("Desktop listener should stop before logging the gym result", () -> marker("offline").isFile());

            correct(BASELINE, 8);
            save(GYM, 12);
            assertTrue(has(GYM, 12));
            mark("gym", "yes");

            // Read local ODS values only. The foreground workers must find the retained pair
            // and exchange both edits; this test never presses Sync after the desktop returns.
            until("Android should receive the desktop edit after reconnection", () -> has(HOME, 6));
            until("Desktop should receive the Android edit after reconnection",
                    () -> marker("desktop-verified").isFile());
            assertEquals(3, state().getJSONArray("observations").length());
            assertTrue(has(GYM, 12));
            assertTrue(has(BASELINE, 8));
            assertEquals("Desktop note", observation(BASELINE).getString("notes"));
            // Isolate the scheduled periodic job from the foreground sync and the one-shot
            // created at join. The Linux fixture will force the real job once both edits exist.
            JobScheduler jobs = context.getSystemService(JobScheduler.class);
            jobs.cancel(4202);
            assertNotNull("The periodic Wi-Fi job must be registered", jobs.getPendingJob(4201));
            session.foreground(false);
            JSONObject stopped = (JSONObject) act("status", new JSONObject());
            assertTrue(stopped.getBoolean("enabled"));
            assertFalse("Foreground node must be closed before these edits", stopped.getBoolean("running"));
            correct(GYM, 10);
            save(BACKGROUND_PHONE, 7);
            assertTrue(has(BACKGROUND_PHONE, 7));
            assertFalse(has(BACKGROUND_HOME, 9));
            mark("background-ready", Long.toString(System.currentTimeMillis()));
            until("Android's background job should receive the new desktop result", () -> has(BACKGROUND_HOME, 9));
            until("Linux must persist the new phone result",
                    () -> marker("background-desktop-verified").isFile());
            assertEquals(5, state().getJSONArray("observations").length());
            assertTrue(has(BASELINE, 8));
            assertEquals("Desktop note", observation(BASELINE).getString("notes"));
            assertTrue("Later desktop correction should win in the background", has(GYM, 14));
            assertTrue(has(HOME, 6));
            assertTrue(has(BACKGROUND_PHONE, 7));
            assertTrue(has(BACKGROUND_HOME, 9));
            until("The job must release its listener", () ->
                    !((JSONObject) act("status", new JSONObject())).getBoolean("running"));
            mark("verified", "yes");
        } finally {
            try { act("disable", new JSONObject()); }
            finally { session.foreground(false); store.demo(); }
        }
    }
}
