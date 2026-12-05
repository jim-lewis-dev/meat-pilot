package dev.jimlewis.trackmeat;

import android.content.ContentResolver;
import android.content.Context;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.net.Uri;
import android.provider.OpenableColumns;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;

import org.json.JSONObject;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;
import java.security.MessageDigest;
import java.util.Arrays;

/** A private working file supplies seekable ODS access to Android document providers. */
final class DocumentStore {
    static final String ODS = "application/vnd.oasis.opendocument.spreadsheet";
    private final Context context;
    private final ContentResolver resolver;
    private final SharedPreferences prefs;
    private final File folder;
    private final PyObject api;

    DocumentStore(Context context) throws IOException {
        this.context = context;
        resolver = context.getContentResolver();
        prefs = context.getSharedPreferences("workbook", Context.MODE_PRIVATE);
        folder = new File(context.getFilesDir(), "workbooks");
        if (!folder.isDirectory() && !folder.mkdirs()) throw new IOException("Cannot create workbook folder");
        api = Python.getInstance().getModule("mobile_api");
    }

    private File working() {
        String peer = prefs.getString("peerPath", "");
        return peer.isEmpty() ? new File(folder, prefs.getString("file", "track-meat.ods")) : new File(peer);
    }
    synchronized String activePath() { return working().getAbsolutePath(); }
    String revision() {
        File file = working();
        return file.getPath()+"|"+file.lastModified()+"|"+file.length();
    }
    Uri uri() {
        String value = prefs.getString("uri", "");
        return value.isEmpty() ? null : Uri.parse(value);
    }
    private SharedPreferences phoneBooks() { return context.getSharedPreferences("phone-copies", Context.MODE_PRIVATE); }
    synchronized org.json.JSONArray phoneCopies() throws Exception {
        org.json.JSONArray copies = new org.json.JSONArray();
        for (java.util.Map.Entry<String, ?> entry : phoneBooks().getAll().entrySet()) {
            File book = new File(entry.getKey());
            if (book.isFile()) copies.put(new JSONObject().put("key", book.toString()).put("name", entry.getValue())
                .put("current", book.equals(working())));
        }
        return copies;
    }
    synchronized void openPhoneCopy(String key) throws Exception {
        String title = phoneBooks().getString(key, null);
        if (title == null) throw new IOException("Choose a saved phone workbook.");
        openPeerFile(key, title);
    }
    synchronized String name() { return prefs.getString("name", "track-meat.ods"); }

    String displayName(Uri uri) {
        try (Cursor c = resolver.query(uri, new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (c != null && c.moveToFirst() && !c.isNull(0)) return c.getString(0);
        } catch (RuntimeException ignored) { }
        return "workbook.ods";
    }

    private static void copy(InputStream in, OutputStream out) throws IOException {
        byte[] bytes = new byte[32768];
        int n;
        while ((n = in.read(bytes)) != -1) out.write(bytes, 0, n);
    }
    private static MessageDigest sha() {
        try { return MessageDigest.getInstance("SHA-256"); }
        catch (java.security.NoSuchAlgorithmException e) { throw new AssertionError(e); }
    }
    private static String hex(byte[] bytes) {
        char[] out = new char[bytes.length * 2];
        String digits = "0123456789abcdef";
        for (int i=0; i<bytes.length; i++) {
            out[2*i] = digits.charAt((bytes[i] & 255) >>> 4);
            out[2*i+1] = digits.charAt(bytes[i] & 15);
        }
        return new String(out);
    }
    private static String digest(File file) throws IOException {
        MessageDigest h = sha();
        try (InputStream in = new FileInputStream(file)) {
            byte[] bytes = new byte[32768]; int n;
            while ((n = in.read(bytes)) != -1) h.update(bytes, 0, n);
        }
        return hex(h.digest());
    }
    private File cacheFile(Uri u) {
        return new File(folder, hex(sha().digest(u.toString().getBytes(StandardCharsets.UTF_8))) + ".ods");
    }
    private File temp(String suffix) throws IOException { return File.createTempFile("track-meat-", suffix, folder); }
    private InputStream input(Uri uri) throws IOException {
        InputStream in = resolver.openInputStream(uri);
        if (in == null) throw new IOException("The document provider could not open the file.");
        return in;
    }
    private File receive(Uri u, String suffix) throws IOException {
        File file = temp(suffix);
        try (InputStream in = input(u); OutputStream out = new FileOutputStream(file)) {
            copy(in, out);
        } catch (Exception e) { file.delete(); throw e; }
        return file;
    }
    private void write(Uri dest, InputStream source) throws IOException {
        OutputStream stream;
        try { stream = resolver.openOutputStream(dest, "rwt"); }
        catch (FileNotFoundException unsupported) { stream = resolver.openOutputStream(dest, "wt"); }
        if (stream == null) throw new IOException("The document provider could not save the file.");
        try (OutputStream out = stream) { copy(source, out); }
    }
    private void send(Uri uri, File file) throws IOException {
        try (InputStream in = new FileInputStream(file)) { write(uri, in); }
    }
    private JSONObject run(File file, String method, String payload) throws Exception {
        return new JSONObject(api.callAttr("dispatch", file.toString(), method, payload).toString());
    }
    private static Object data(JSONObject result) throws Exception {
        if (!result.getBoolean("ok")) throw new IOException(result.optString("error", "Workbook operation failed."));
        return result.get("data");
    }
    private void select(File file, Uri uri, String name, String hash) {
        prefs.edit().remove("peerPath").putString("file", file.getName()).putString("uri", uri == null ? "" : uri.toString())
             .putString("name", name).putString("baseline", hash).putBoolean("readOnly",false).commit();
    }
    private void replace(File source, File target) throws IOException {
        Files.move(source.toPath(), target.toPath(), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
    }

    // Compare the provider, our working copy, and the last successful transfer.
    // A pending local edit survives provider errors and remains available to Save a copy.
    private void reconcile() throws Exception {
        Uri u = uri();
        if (u == null) return;
        File other = receive(u, ".ods");
        try {
            File local = working();
            String remote = digest(other);
            String own = local.isFile() ? digest(local) : "";
            String base = prefs.getString("baseline", "");
            if (remote.equals(own)) {
                if (!remote.equals(base)) prefs.edit().putString("baseline", remote).commit();
                return;
            }
            if (own.equals(base) || !local.isFile()) {
                data(run(other, "state", "{}"));
                replace(other, local);
                prefs.edit().putString("baseline", remote).commit();
            } else if (remote.equals(base)) {
                send(u, local);
                prefs.edit().putString("baseline", own).commit();
            } else {
                throw new IOException("Both copies changed. Use Save a copy to keep the phone edits, then reopen the other workbook.");
            }
        } finally { other.delete(); }
    }
    synchronized JSONObject call(String method, String payload) throws Exception {
        File local = working();
        // Refresh before applying an edit. The Python store checks the original measurement as well.
        Uri selected = uri();
        if (selected != null) {
            reconcile();
            boolean edits = Arrays.asList("save","delete","select_model","set_cutoff","add_tests","import_model").contains(method);
            if (edits && prefs.getBoolean("readOnly",false)) {
                throw new IOException("This document is read-only. Use Save a copy to edit a writable workbook.");
            }
        }
        String before = uri() != null && local.isFile() ? digest(local) : "";
        JSONObject result = run(local, method, payload);
        if (result.optBoolean("ok") && uri() != null && !before.equals(digest(local))) reconcile();
        if ("state".equals(method) && result.optBoolean("ok")) {
            result.getJSONObject("data").put("file_name", name());
        }
        return result;
    }
    interface ShareFile { JSONObject register(File file, String name) throws Exception; }

    // A SAF provider can replace its ODS outside our process. Register a private snapshot
    // instead so that the peer engine and foreground logging always lock the same file.
    synchronized JSONObject share(ShareFile register) throws Exception {
        if (uri() != null) reconcile();
        File local = working();
        if (!local.isFile()) data(run(local, "state", "{}"));
        if (uri() == null) {
            JSONObject shared = register.register(local, name());
            phoneBooks().edit().putString(local.toString(), name()).commit();
            return shared;
        }
        File snapshot = File.createTempFile("shared-", ".ods", folder);
        boolean registered = false;
        try {
            Files.copy(local.toPath(), snapshot.toPath(), StandardCopyOption.REPLACE_EXISTING);
            JSONObject result = register.register(snapshot, name());
            registered = true;
            openPeerFile(result.getString("path"), result.getString("name"));
            return result;
        } finally { if (!registered) snapshot.delete(); }
    }
    synchronized void openPeerFile(String path, String title) throws Exception {
        File next = new File(path).getCanonicalFile();
        if (!next.toPath().startsWith(context.getFilesDir().getCanonicalFile().toPath())
                || !next.isFile() || !next.getName().toLowerCase(java.util.Locale.ROOT).endsWith(".ods")) {
            throw new IOException("Cannot open the shared phone workbook.");
        }
        if (uri() != null && working().isFile() && !digest(working()).equals(prefs.getString("baseline", ""))) reconcile();
        data(run(next, "state", "{}"));
        phoneBooks().edit().putString(next.toString(), title).commit();
        prefs.edit().putString("peerPath", next.toString()).putString("name", title)
            .remove("uri").remove("baseline").putBoolean("readOnly", false).commit();
    }
    synchronized void open(Uri u) throws Exception {
        if (u.equals(uri())) { reconcile(); return; }
        if (working().exists() && uri() != null && !digest(working()).equals(prefs.getString("baseline",""))) reconcile();
        selectDocument(u);
    }
    synchronized void openFromPicker(Uri u, boolean writable) throws Exception {
        open(u);
        prefs.edit().putBoolean("readOnly",!writable).commit();
    }
    private void selectDocument(Uri u) throws Exception {
        File next = receive(u, ".ods");
        try {
            data(run(next, "state", "{}"));
            File dest = cacheFile(u);
            String hash = digest(next);
            replace(next, dest);
            select(dest, u, displayName(u), hash);
        } finally { next.delete(); }
    }
    synchronized void create(Uri dest, boolean blank) throws Exception {
        if (dest.equals(uri())) throw new IOException("Choose a different document for the new copy.");
        File built = null;
        try {
            File source = working();
            if (uri() != null && (blank || !source.exists() || digest(source).equals(prefs.getString("baseline","")))) reconcile();
            if (blank) {
                built = temp(".ods");
                if (!built.delete()) throw new IOException("Cannot initialize workbook.");
                data(run(built, "state", "{}")); source = built;
            } else if (!source.isFile()) { data(run(source, "state", "{}")); }
            send(dest, source);
            if (blank || !phoneBooks().contains(source.toString())) selectDocument(dest);
        } finally { if (built != null) built.delete(); }
    }
    synchronized void demo() throws Exception {
        if (working().exists() && uri() != null && !digest(working()).equals(prefs.getString("baseline",""))) reconcile();
        File demo = new File(folder, "demo.ods");
        if (!demo.isFile()) {
            File staged = temp(".ods");
            try {
                try (InputStream in = context.getAssets().open("demo.ods");
                     OutputStream out = new FileOutputStream(staged)) { copy(in, out); }
                replace(staged, demo);
            } finally { staged.delete(); }
        }
        data(run(demo, "state", "{}"));
        select(demo, null, "demo.ods", "");
    }
    synchronized void migrate(Uri old, Uri destination) throws Exception {
        String n = displayName(old);
        String suffix = n.contains(".") ? n.substring(n.lastIndexOf('.')).toLowerCase(java.util.Locale.ROOT) : "";
        if (!Arrays.asList(".xlsx",".ods",".sqlite",".db",".sqlite3").contains(suffix))
            throw new IOException("Choose an earlier ODS, XLSX or SQLite log.");
        if (old.equals(destination)) throw new IOException("Choose a new destination for the migrated workbook.");
        File source = receive(old, suffix), target = temp(".ods");
        try {
            if (!target.delete()) throw new IOException("Cannot initialize the destination.");
            api.callAttr("migrate_file", source.toString(), target.toString());
            send(destination, target);
            open(destination);
        } finally { source.delete(); target.delete(); }
    }
    synchronized void importModel(Uri u) throws Exception {
        ByteArrayOutputStream buf = new ByteArrayOutputStream();
        try (InputStream in = input(u)) { copy(in, buf); }
        JSONObject bundle = new JSONObject(buf.toString("UTF-8"));
        data(call("import_model", new JSONObject().put("bundle", bundle).toString()));
    }
    synchronized void exportModel(Uri u, String id) throws Exception {
        if (u.equals(uri())) throw new IOException("Choose a JSON file for the scoring model.");
        if (id == null || id.isEmpty()) {
            id = ((JSONObject) data(call("state", "{}"))).getString("selected_model");
        }
        Object bundle = data(call("export_model", new JSONObject().put("id", id).toString()));
        try (InputStream in = new ByteArrayInputStream(bundle.toString().getBytes(StandardCharsets.UTF_8))) { write(u, in); }
    }
}
