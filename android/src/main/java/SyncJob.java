package dev.jimlewis.meatpilot;

import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;
import android.net.NetworkCapabilities;
import android.net.NetworkRequest;
import java.util.concurrent.Future;

/** Android can run a catch-up with the screen off once Wi-Fi is available. */
public final class SyncJob extends JobService {
    private static final int PERIODIC = 4201;
    private static final int CHANGED = 4202;
    private final android.util.SparseArray<JobParameters> jobs = new android.util.SparseArray<>();
    private final android.util.SparseArray<Future<?>> tasks = new android.util.SparseArray<>();
    private final android.os.Handler main = new android.os.Handler(android.os.Looper.getMainLooper());

    private static JobInfo.Builder builder(Context context, int id) {
        return new JobInfo.Builder(id, new ComponentName(context, SyncJob.class))
            .setRequiredNetwork(new NetworkRequest.Builder().addTransportType(NetworkCapabilities.TRANSPORT_WIFI).build())
            .setPersisted(true);
    }
    static void schedule(Context context, boolean changed) {
        JobScheduler scheduler = context.getSystemService(JobScheduler.class);
        if (scheduler.getPendingJob(PERIODIC) == null) {
            scheduler.schedule(builder(context, PERIODIC).setPeriodic(JobInfo.getMinPeriodMillis()).build());
        }
        if (changed && scheduler.getPendingJob(CHANGED) == null) {
            scheduler.schedule(builder(context, CHANGED).build());
        }
    }
    static void cancel(Context context) {
        JobScheduler scheduler = context.getSystemService(JobScheduler.class);
        scheduler.cancel(PERIODIC);
        scheduler.cancel(CHANGED);
    }
    @Override public boolean onStartJob(JobParameters params) {
        PeerSession session = PeerSession.get(this);
        if (!session.enabled() || !session.allowed()) return false;
        int id = params.getJobId();
        jobs.put(id, params);
        tasks.put(id, session.background(params.getNetwork(), () -> main.post(() -> {
            if (jobs.get(id) == params) {
                jobs.remove(id);
                tasks.remove(id);
                jobFinished(params, false);
            }
        })));
        return true;
    }
    @Override public boolean onStopJob(JobParameters params) {
        int id = params.getJobId();
        jobs.remove(id);
        Future<?> task = tasks.get(id);
        if (task != null) task.cancel(true);
        tasks.remove(id);
        return true;
    }
}
