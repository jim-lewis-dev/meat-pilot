package dev.jimlewis.trackmeat;

import android.content.ContentValues;
import android.content.Context;
import android.net.Uri;
import android.provider.MediaStore;
import android.webkit.WebView;
import android.view.View;
import android.view.ViewGroup;

import androidx.test.core.app.ActivityScenario;
import androidx.test.core.app.ApplicationProvider;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;

import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;
import org.json.JSONArray;
import org.json.JSONObject;
import org.json.JSONTokener;
import org.junit.Test;
import org.junit.runner.RunWith;

import java.io.*;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.TimeUnit;
import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public class PreviewTest {
    private WebView find(View view) {
        if (view instanceof WebView) return (WebView) view;
        if (view instanceof ViewGroup) {
            ViewGroup group=(ViewGroup)view;
            for (int i=0;i<group.getChildCount();i++) {
                WebView result=find(group.getChildAt(i));
                if (result!=null) return result;
            }
        }
        return null;
    }
    private Object js(ActivityScenario<MainActivity> a, String expr) throws Exception {
        ArrayBlockingQueue<String> response=new ArrayBlockingQueue<>(1);
        a.onActivity(activity -> {
            WebView web=find(activity.getWindow().getDecorView());
            if (web == null) response.offer("null");
            else web.evaluateJavascript(expr,response::offer);
        });
        String answer=response.poll(20,TimeUnit.SECONDS);
        assertNotNull("WebView did not respond: "+expr,answer);
        return new JSONTokener(answer).nextValue();
    }
    private void await(ActivityScenario<MainActivity> a, String expr) throws Exception {
        long end=System.currentTimeMillis()+60000;
        while (System.currentTimeMillis()<end) {
            if (Boolean.TRUE.equals(js(a,"Boolean("+expr+")"))) return;
            Thread.sleep(300);
        }
        fail(expr+"; visible text: "+js(a,"document.body.innerText.slice(0,1200)"));
    }
    private void screenshot(String name) throws IOException {
        Context context = ApplicationProvider.getApplicationContext();
        File output = new File(context.getExternalFilesDir(null), name);
        android.graphics.Bitmap image = InstrumentationRegistry.getInstrumentation().getUiAutomation().takeScreenshot();
        assertNotNull("The emulator did not return a screenshot", image);
        try (FileOutputStream stream = new FileOutputStream(output)) {
            assertTrue(image.compress(android.graphics.Bitmap.CompressFormat.PNG, 100, stream));
        } finally {
            image.recycle();
        }
    }
    @Test public void allSixScreensAndLatestScore() throws Exception {
        try (ActivityScenario<MainActivity> a=ActivityScenario.launch(MainActivity.class)) {
            await(a,"window.TM && window.TM.state && window.TM.state.selected_model");
            await(a,"document.querySelector('.brand .mark')?.naturalWidth > 0");
            assertEquals("Track Meat", js(a,"document.querySelector('.brand').innerText.trim()"));
            js(a,"window.TrackMeat.pick('demo')");
            await(a,"window.TM.state.observations.length === 226");
            String[] pages={"scorecard","tests","trends","changes","whatif","models"};
            for (String page:pages) {
                js(a,"document.getElementById('nav-"+page+"').click()");
                await(a,"window.TM.page === '"+page+"' && document.querySelector('main').innerText.length > 50");
                if (page.equals("scorecard")) screenshot("android-scorecard.png");
            }
            js(a,"document.getElementById('nav-tests').click()");
            await(a,"document.querySelector('.log-header') && document.querySelector('.log-header').innerText.includes('Latest Score')");
            assertEquals(Boolean.TRUE,js(a,"(() => {const h=document.querySelector('.log-header');"
                    +"const c=[...h.children];return c[1].textContent==='Latest Result' && c[2].textContent==='Latest Score' "
                    +"&& c[1].scrollWidth<=c[1].clientWidth+1 && c[2].scrollWidth<=c[2].clientWidth+1 "
                    +"&& c[2].getBoundingClientRect().right<=innerWidth+1;})()"));
            screenshot("android-test-log.png");
            js(a,"document.getElementById('workbook-button').click()");
            js(a,"Array.from(document.querySelectorAll('button')).find(b => b.textContent==='Device sync').click()");
            await(a,"document.getElementById('peer-panel') && document.getElementById('peer-panel').innerText.includes('sync')");
        }
    }
    private static JSONObject ok(JSONObject result) throws Exception {
        assertTrue(result.optString("error"),result.getBoolean("ok"));
        return result.getJSONObject("data");
    }
    private static void transfer(InputStream input, OutputStream output) throws IOException {
        try(InputStream in=input; OutputStream out=output) {
            byte[] b=new byte[32768];int n;
            while((n=in.read(b))!=-1)out.write(b,0,n);
        }
    }
    @Test public void sharingExternalWorkbookCreatesDurableIndependentPhoneCopy() throws Exception {
        Context ctx=ApplicationProvider.getApplicationContext();
        PeerSession.initializePython(ctx);
        ContentValues values=new ContentValues();
        values.put(MediaStore.MediaColumns.DISPLAY_NAME,"track-meat-share-test-"+System.nanoTime()+".ods");
        values.put(MediaStore.MediaColumns.MIME_TYPE,DocumentStore.ODS);
        Uri source=ctx.getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI,values);
        assertNotNull(source);
        values.put(MediaStore.MediaColumns.DISPLAY_NAME,"track-meat-export-test-"+System.nanoTime()+".ods");
        Uri exported=ctx.getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI,values);
        assertNotNull(exported);
        DocumentStore store=new DocumentStore(ctx);
        File replica=null;
        try {
            store.create(source,true);
            JSONObject shared=store.share((file,name) -> new JSONObject().put("path",file.toString()).put("name",name));
            replica=new File(shared.getString("path"));
            assertNull(store.uri());
            JSONObject row=new JSONObject().put("id",13).put("timestamp","2025-10-01 10:30:31").put("value",4);
            ok(store.call("save",new JSONObject().put("record",row).toString()));
            DocumentStore reopened=new DocumentStore(ctx);
            assertEquals(replica.getCanonicalPath(),new File(reopened.activePath()).getCanonicalPath());
            assertEquals(1,ok(reopened.call("state","{}")).getJSONArray("observations").length());
            reopened.create(exported,false);
            assertEquals(replica.getCanonicalPath(),new File(reopened.activePath()).getCanonicalPath());
            reopened.open(source);
            assertEquals(0,ok(reopened.call("state","{}")).getJSONArray("observations").length());
            reopened.open(exported);
            assertEquals(1,ok(reopened.call("state","{}")).getJSONArray("observations").length());
            PeerSession.get(ctx).submit("open_copy",new JSONObject().put("key",replica.getCanonicalPath()),reopened)
                .get(20,TimeUnit.SECONDS);
            assertEquals(1,ok(reopened.call("state","{}")).getJSONArray("observations").length());
        } finally {
            store.demo();
            ctx.getContentResolver().delete(source,null,null);
            ctx.getContentResolver().delete(exported,null,null);
            if (replica!=null) {
                ctx.getSharedPreferences("phone-copies",Context.MODE_PRIVATE).edit().remove(replica.getCanonicalPath()).commit();
                replica.delete();
            }
        }
    }
    @Test public void sameDocumentSurvivesRestartAndExternalEdit() throws Exception {
        Context ctx=ApplicationProvider.getApplicationContext();
        if(!Python.isStarted())Python.start(new AndroidPlatform(ctx));
        ContentValues values=new ContentValues();
        values.put(MediaStore.MediaColumns.DISPLAY_NAME,"track-meat-device-test-"+System.nanoTime()+".ods");
        values.put(MediaStore.MediaColumns.MIME_TYPE,DocumentStore.ODS);
        Uri u=ctx.getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI,values);
        assertNotNull(u);
        File outside=File.createTempFile("track-meat-external-",".ods",ctx.getCacheDir());
        DocumentStore store=new DocumentStore(ctx);
        try {
            store.create(u,true);
            JSONObject raw=new JSONObject().put("id",13).put("timestamp","2025-09-12 09:14:37").put("value",12);
            ok(store.call("save",new JSONObject().put("record",raw).toString()));
            DocumentStore reopened=new DocumentStore(ctx);
            JSONObject state=ok(reopened.call("state","{}"));
            JSONObject measured=state.getJSONArray("observations").getJSONObject(0);
            assertEquals(1000,measured.getDouble("grade"),0.00001);
            assertEquals("2025-09-12 09:14:37",measured.getString("timestamp"));
            transfer(ctx.getContentResolver().openInputStream(u),new FileOutputStream(outside));
            JSONObject corrected = new JSONObject(raw.toString()).put("value",3);
            String request=new JSONObject().put("original",measured).put("record",corrected).toString();
            String result=Python.getInstance().getModule("mobile_api").callAttr("dispatch",outside.toString(),"save",request).toString();
            ok(new JSONObject(result));
            transfer(new FileInputStream(outside),ctx.getContentResolver().openOutputStream(u,"rwt"));
            JSONObject latest=ok(reopened.call("state","{}")).getJSONArray("observations").getJSONObject(0);
            assertEquals(3,latest.getInt("value"));assertEquals(500,latest.getDouble("grade"),0.00001);
            JSONObject projections=reopened.call("sensitivity","{}");
            assertTrue(projections.optString("error"),projections.getBoolean("ok"));
            assertEquals(1,ok(reopened.call("state","{}")).getJSONArray("observations").length());
        }finally{
            store.demo();
            outside.delete();
            ctx.getContentResolver().delete(u,null,null);
        }
    }
}
