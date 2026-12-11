package cn.zhiyu.watch

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import cn.zhiyu.shared.ZhiYuClient
import cn.zhiyu.shared.eventStateKey
import cn.zhiyu.shared.eventVersion
import cn.zhiyu.shared.verdictLabel
import java.util.concurrent.Executors

class ReminderService : Service() {
    private lateinit var api: ZhiYuClient
    private val ui = Handler(Looper.getMainLooper())
    private val worker = Executors.newSingleThreadExecutor()
    private val seen = mutableSetOf<String>()
    private var primed = false

    private val poll =
        object : Runnable {
            override fun run() {
                if (api.connected) {
                    worker.execute {
                        runCatching { api.listEvents() }.onSuccess { list ->
                            for (e in list) {
                                if (e.optString("status") != "completed") continue
                                val id = e.optString("event_id")
                                val key = "$id:${eventVersion(e)}"
                                if (seen.add(key) && primed) {
                                    notifyEvent(
                                        id,
                                        e.optString("watch_headline").takeIf { it.isNotBlank() }
                                            ?: verdictLabel(eventStateKey(e)),
                                        e.optString("watch_brief").takeIf { it.isNotBlank() }
                                            ?: e.optString("title", "核验更新"),
                                    )
                                }
                            }
                            primed = true
                        }
                    }
                }
                ui.postDelayed(this, 4500L)
            }
        }

    override fun onCreate() {
        super.onCreate()
        api = ZhiYuClient(this)
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(
            NotificationChannel("zhiyu_bg", "知域腕上守护", NotificationManager.IMPORTANCE_LOW)
        )
        nm.createNotificationChannel(
            NotificationChannel("zhiyu_alert", "知域可信预警", NotificationManager.IMPORTANCE_HIGH)
        )
        val openHome =
            PendingIntent.getActivity(
                this,
                0,
                Intent(this, WatchActivity::class.java),
                PendingIntent.FLAG_IMMUTABLE,
            )
        val fg =
            Notification.Builder(this, "zhiyu_bg")
                .setSmallIcon(R.drawable.mark)
                .setContentTitle("知域腕上守护运行中")
                .setContentText("实时监测多端核验预警")
                .setContentIntent(openHome)
                .setOngoing(true)
                .build()
        startForeground(101, fg)
        ui.post(poll)
    }

    private fun notifyEvent(eventId: String, title: String, body: String) {
        val intent = Intent(this, WatchActivity::class.java).putExtra("event_id", eventId)
        val pi =
            PendingIntent.getActivity(
                this,
                eventId.hashCode(),
                intent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
            )
        val n =
            Notification.Builder(this, "zhiyu_alert")
                .setSmallIcon(R.drawable.mark)
                .setContentTitle("知域 · $title")
                .setContentText(body)
                .setContentIntent(pi)
                .setAutoCancel(true)
                .build()
        getSystemService(NotificationManager::class.java).notify(eventId.hashCode(), n)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int = START_STICKY

    override fun onDestroy() {
        ui.removeCallbacks(poll)
        worker.shutdownNow()
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null
}
