package com.local.streaming4free

import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent

/**
 * The catalog's check while the app is closed, every two hours with a network, also after the TV restarts: one small
 * file, and the catalog only when it changed. Nothing on screen, no sound, no player.
 * `adb shell cmd jobscheduler run -f com.local.streaming4free 1` runs it now (tools/catalog_parity.py).
 */
class SyncJob : JobService() {
    override fun onStartJob(p: JobParameters): Boolean {
        IO.execute {
            Catalog.refresh(applicationContext, force = true)
            jobFinished(p, false)
        }
        return true
    }

    override fun onStopJob(p: JobParameters) = true // the network went: again later

    companion object {
        private const val ID = 1
        private const val EVERY = 2 * 3600_000L

        fun schedule(c: Context) {
            val jobs = c.getSystemService(Context.JOB_SCHEDULER_SERVICE) as JobScheduler
            if (jobs.allPendingJobs.any { it.id == ID && it.intervalMillis == EVERY }) return // asking again would start the two hours over
            jobs.schedule(JobInfo.Builder(ID, ComponentName(c, SyncJob::class.java)).setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setPeriodic(EVERY).setPersisted(true).build())
        }
    }
}

/** The app was updated: the background check starts without waiting for somebody to open it. */
class Updated : BroadcastReceiver() {
    override fun onReceive(c: Context, i: Intent) {
        if (i.action == Intent.ACTION_MY_PACKAGE_REPLACED) SyncJob.schedule(c)
    }
}
