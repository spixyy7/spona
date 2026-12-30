package org.spona.mobile;

import android.app.job.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.net.Uri;
import android.os.Build;
import android.provider.MediaStore;
import java.io.*;
import java.util.Locale;
import java.util.concurrent.*;

public class Transfers extends JobService {
    static final Uri IMAGES = MediaStore.Images.Media.EXTERNAL_CONTENT_URI;
    static final ExecutorService worker = Executors.newSingleThreadExecutor();
    static final int WATCH = 81, PERIODIC = 82, RETRY = 83;
    static String permission() {
        return Build.VERSION.SDK_INT >= 33 ? "android.permission.READ_MEDIA_IMAGES" : "android.permission.READ_EXTERNAL_STORAGE";
    }

    static boolean access(Context c) {
        return c.checkSelfPermission(permission()) == PackageManager.PERMISSION_GRANTED;
    }

    static JobInfo.Builder job(Context c, int id) {
        return new JobInfo.Builder(id, new ComponentName(c, Transfers.class));
    }

    static void configure(Context c) {
        JobScheduler scheduler = c.getSystemService(JobScheduler.class);
        if (!Link.prefs(c).getBoolean("allow4",false) || !access(c)) {
            scheduler.cancelAll();
            return;
        }
        if (scheduler.getPendingJob(WATCH) == null) watch(c);
        if (scheduler.getPendingJob(PERIODIC) == null)
            scheduler.schedule(job(c,PERIODIC).setPeriodic(900000).setPersisted(true).build());
        worker.submit(() -> scan(c.getApplicationContext()));
    }

    static void watch(Context c) {
        c.getSystemService(JobScheduler.class).schedule(job(c,WATCH)
            .addTriggerContentUri(new JobInfo.TriggerContentUri(IMAGES, JobInfo.TriggerContentUri.FLAG_NOTIFY_FOR_DESCENDANTS))
            .addTriggerContentUri(new JobInfo.TriggerContentUri(MediaStore.AUTHORITY_URI, JobInfo.TriggerContentUri.FLAG_NOTIFY_FOR_DESCENDANTS))
            .setTriggerContentUpdateDelay(1200).setTriggerContentMaxDelay(4000).build());
    }

    static byte[] read(Context c, Uri uri) throws IOException {
        if (!"content".equals(uri.getScheme())) throw new IOException();
        try (InputStream stream = c.getContentResolver().openInputStream(uri);
             ByteArrayOutputStream result = new ByteArrayOutputStream()) {
            if (stream == null) throw new IOException();
            byte[] buffer = new byte[65536];
            int n;
            while ((n = stream.read(buffer)) != -1) {
                if (result.size() + n > Link.LIMIT) throw new Link.Rejected("Najviše 32 MB po slici.");
                result.write(buffer,0,n);
            }
            return result.toByteArray();
        }
    }

    static boolean screenshot(String folder, String name) {
        String path = folder.toLowerCase(Locale.ROOT);
        String file = name.toLowerCase(Locale.ROOT);
        boolean standard = path.equals("pictures/") || path.equals("dcim/") || path.equals("dcim/camera/");
        return path.equals("screenshots/") || path.endsWith("/screenshots/") ||
               path.endsWith("/snimci ekrana/") || path.endsWith("/снимци екрана/") ||
               standard && (file.startsWith("screenshot_") || file.startsWith("screenshot-") ||
                   file.startsWith("screenshot ") || file.startsWith("snimak ekrana"));
    }

    static void enable(Context c) {
        long start = System.currentTimeMillis();
        long last = 0;
        try (Cursor cursor = c.getContentResolver().query(IMAGES, new String[]{"_id"}, null, null, "_id DESC")) {
            if (cursor == null) throw new IllegalStateException();
            if (cursor.moveToFirst()) last = cursor.getLong(0);
        }
        Link.prefs(c).edit().putLong("start",start).putLong("last",last).putBoolean("allow4",true).apply();
        configure(c);
    }

    static void scan(Context c) {
        SharedPreferences p = Link.prefs(c);
        String link = p.getString("link","");
        long start = p.getLong("start",0);
        if (!Link.enabled(p,4,link,start) || !access(c)) return;
        String[] columns = {"_id","relative_path","_display_name","_size"};
        String[] args = {Long.toString(p.getLong("last",0)),Long.toString(start/1000)};
        try (Cursor cursor = c.getContentResolver().query(IMAGES, columns,
                "_id > ? AND date_added >= ? AND is_pending = 0", args, "_id ASC")) {
            if (cursor == null) return;
            while (cursor.moveToNext()) {
                if (!Link.enabled(p,4,link,start) || !access(c)) return;
                long id = cursor.getLong(0);
                if (screenshot(String.valueOf(cursor.getString(1)),String.valueOf(cursor.getString(2)))) {
                    if (cursor.getLong(3) == 0) continue;
                    try {
                        byte[] data = read(c,ContentUris.withAppendedId(IMAGES,id));
                        Link.transfer(c,link,4,data,start);
                        p.edit().putString("status","Snimak ekrana je poslat.").apply();
                    } catch (Link.Rejected e) {
                        p.edit().putString("status",e.getMessage()).apply();
                    }
                }
                if (Link.enabled(p,4,link,start)) p.edit().putLong("last",id).apply();
            }
        } catch (Exception e) {
            if (Link.enabled(p,4,link,start)) {
                p.edit().putString("status","Prijemnik nije dostupan. Pokušaću ponovo.").apply();
                JobScheduler scheduler = c.getSystemService(JobScheduler.class);
                if (scheduler.getPendingJob(RETRY) == null) scheduler.schedule(job(c,RETRY).setMinimumLatency(60000).build());
            }
        }
    }

    public boolean onStartJob(JobParameters params) {
        worker.submit(() -> {
            scan(this);
            getMainExecutor().execute(() -> {
                jobFinished(params,false);
                if (params.getJobId() == WATCH && Link.prefs(this).getBoolean("allow4",false) && access(this)) watch(this);
            });
        });
        return true;
    }

    public boolean onStopJob(JobParameters params) { return true; }
}
