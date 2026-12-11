package cn.zhiyu.watch

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.VibrationEffect
import android.os.Vibrator
import android.speech.RecognizerIntent
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.view.inputmethod.InputMethodManager
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import cn.zhiyu.shared.*
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.Executors
import kotlin.math.sqrt
import org.json.JSONArray
import org.json.JSONObject

class WatchActivity : Activity(), SensorEventListener {
    private lateinit var api: ZhiYuClient
    private lateinit var halo: WatchHaloView
    private lateinit var scroll: ScrollView
    private lateinit var col: LinearLayout
    private val ui = Handler(Looper.getMainLooper())
    private val worker = Executors.newSingleThreadExecutor()

    private var page = "home" // bind | home | voice | list | detail | compose | pending | settings
    private var eventId = ""
    private var events = listOf<JSONObject>()
    private var currentEvent: JSONObject? = null
    private var offline = false
    private var busy = false
    private var fetching = false
    private var visible = false
    private var note = ""
    private var generation = 0
    private var signature = ""
    private var lastVibratedKey = ""

    private var creating = false
    private var draft = ""
    private var inputKind = "voice_text"
    private var editor: EditText? = null

    // Wearable Sensor Context Fusion & Wrist-Flick Action Interaction
    private var sensorMgr: SensorManager? = null
    private var accelSensor: Sensor? = null
    private val gravity = FloatArray(3)
    private var smoothedLinearAccel = 0f
    private var motionState = "stationary" // stationary | walking
    private var lastFlickAt = 0L
    private var lastGestureTriggeredAt = 0L
    private var gestureTriggeredFlag = false

    private val timeFmt = SimpleDateFormat("HH:mm", Locale.getDefault())

    private val tick =
        object : Runnable {
            override fun run() {
                refresh()
                val fast = currentEvent?.optString("status") in listOf("queued", "running")
                ui.postDelayed(this, if (offline) 4200L else if (fast) 1200L else 2400L)
            }
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        api = ZhiYuClient(this)
        window.statusBarColor = ZhiYuPalette.bgPureBlack
        window.navigationBarColor = ZhiYuPalette.bgPureBlack
        window.addFlags(WindowManager.LayoutParams.FLAG_FULLSCREEN)

        val root = FrameLayout(this)
        root.setBackgroundColor(ZhiYuPalette.bgPureBlack)

        scroll = ScrollView(this).apply {
            setBackgroundColor(ZhiYuPalette.bgPureBlack)
            isVerticalScrollBarEnabled = false
            isFillViewport = true
        }
        col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            isFocusableInTouchMode = true
        }
        scroll.addView(col, FrameLayout.LayoutParams(-1, -2))
        root.addView(scroll, FrameLayout.LayoutParams(-1, -1))

        halo = WatchHaloView(this).apply { isClickable = false; isFocusable = false }
        root.addView(halo, FrameLayout.LayoutParams(-1, -1))
        setContentView(root)

        sensorMgr = getSystemService(Context.SENSOR_SERVICE) as? SensorManager
        accelSensor = sensorMgr?.getDefaultSensor(Sensor.TYPE_ACCELEROMETER)

        events =
            runCatching { JSONArray(api.prefs.getString("events", "[]")).objects() }
                .getOrDefault(emptyList())

        if (!api.connected) {
            page = "bind"
        } else {
            val fromNotif = intent.getStringExtra("event_id")
            if (!fromNotif.isNullOrBlank()) {
                eventId = fromNotif
                page = "detail"
                loadCache()
            }
        }
        render()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        val key = intent.getStringExtra("event_id")
        if (api.connected && !key.isNullOrBlank()) go("detail", key)
    }

    override fun onResume() {
        super.onResume()
        visible = true
        accelSensor?.let { sensorMgr?.registerListener(this, it, SensorManager.SENSOR_DELAY_UI) }
        ui.removeCallbacks(tick)
        ui.post(tick)
    }

    override fun onPause() {
        visible = false
        sensorMgr?.unregisterListener(this)
        ui.removeCallbacks(tick)
        super.onPause()
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) {}

    override fun onSensorChanged(event: SensorEvent?) {
        if (event == null || event.sensor.type != Sensor.TYPE_ACCELEROMETER) return
        val alpha = 0.82f
        gravity[0] = alpha * gravity[0] + (1 - alpha) * event.values[0]
        gravity[1] = alpha * gravity[1] + (1 - alpha) * event.values[1]
        gravity[2] = alpha * gravity[2] + (1 - alpha) * event.values[2]
        val lx = event.values[0] - gravity[0]
        val ly = event.values[1] - gravity[1]
        val lz = event.values[2] - gravity[2]
        val linMag = sqrt(lx * lx + ly * ly + lz * lz)
        smoothedLinearAccel = 0.88f * smoothedLinearAccel + 0.12f * linMag
        val nextState = if (smoothedLinearAccel >= 1.35f) "walking" else "stationary"
        if (nextState != motionState) {
            motionState = nextState
        }
        // Double wrist-flick hands-free gesture (>12.5 m/s^2 twice within 900ms)
        val now = System.currentTimeMillis()
        if (linMag > 12.5f && !busy && now - lastGestureTriggeredAt > 1800L) {
            if (now - lastFlickAt in 140L..900L) {
                lastGestureTriggeredAt = now
                lastFlickAt = 0L
                gestureTriggeredFlag = true
                vibratePattern("safe")
                if (page == "home" && api.connected) {
                    note = "甩腕动作已唤醒语音首核"
                    go("voice")
                } else if (page == "detail") {
                    note = "甩腕就绪：轻触首枚芯片1秒补证"
                    scroll.smoothScrollTo(0, 0)
                    render()
                }
            } else {
                lastFlickAt = now
            }
        }
    }

    private fun buildAmbientContext(modality: String): JSONObject =
        obj(
            "motion_state" to motionState,
            "linear_accel_mps2" to (kotlin.math.round(smoothedLinearAccel * 100f) / 100f),
            "gesture_triggered" to gestureTriggeredFlag,
            "interaction_modality" to modality,
        ).also { gestureTriggeredFlag = false }

    override fun onDestroy() {
        ui.removeCallbacks(tick)
        worker.shutdownNow()
        super.onDestroy()
    }

    private fun vibratePattern(level: String) {
        runCatching {
            val v = getSystemService(Context.VIBRATOR_SERVICE) as? Vibrator ?: return
            if (!v.hasVibrator()) return
            val pattern =
                when (level) {
                    "danger" -> longArrayOf(0, 90, 65, 90, 65, 130)
                    "caution" -> longArrayOf(0, 75, 80, 75)
                    else -> longArrayOf(0, 55)
                }
            if (Build.VERSION.SDK_INT >= 26) {
                v.vibrate(VibrationEffect.createWaveform(pattern, -1))
            } else {
                @Suppress("DEPRECATION")
                v.vibrate(pattern, -1)
            }
        }
    }

    private fun loadCache() {
        currentEvent =
            api.prefs.getString("event.$eventId", null)?.let {
                runCatching { JSONObject(it) }.getOrNull()
            }
    }

    private fun go(target: String, key: String = eventId) {
        page = target
        eventId = key
        generation++
        note = ""
        signature = ""
        if (target == "detail") loadCache()
        render()
        refresh()
    }

    private fun snapshot() =
        "$page|$offline|${events.size}|${events.firstOrNull()?.optString("event_id")}|${events.firstOrNull()?.optInt("latest_version")}|${events.firstOrNull()?.optString("status")}|${currentEvent?.toString()}|$note"

    private fun refresh() {
        if (!visible || busy || fetching || !api.connected || page !in listOf("home", "list", "detail")) {
            return
        }
        fetching = true
        val g = generation
        val which = page
        val key = eventId
        worker.execute {
            val res =
                runCatching {
                    val list = api.listEvents()
                    val det = if (which == "detail" && key.isNotBlank()) api.eventDetail(key) else null
                    Pair(list, det)
                }
            ui.post {
                fetching = false
                if (isDestroyed || g != generation || !visible || busy) return@post
                res.onSuccess { (list, det) ->
                        offline = false
                        events = list
                        api.prefs.edit().putString("events", JSONArray(list).toString()).apply()
                        if (det != null && (currentEvent == null || eventVersion(det) >= eventVersion(currentEvent!!))) {
                            currentEvent = det
                            api.prefs.edit().putString("event.$key", det.toString()).apply()
                            val vKey = "${det.optString("event_id")}:v${eventVersion(det)}:${det.optString("status")}"
                            if (det.optString("status") == "completed" && vKey != lastVibratedKey) {
                                lastVibratedKey = vKey
                                val alert = det.optJSONObject("result")?.optString("watch_alert_level", "caution") ?: "caution"
                                vibratePattern(alert)
                            }
                        }
                    }
                    .onFailure { err ->
                        if (err is ApiProblem && err.http == 401) {
                            note = "连接已失效，请重新绑定"
                            page = "bind"
                            render()
                            return@post
                        }
                        offline = true
                    }
                if (snapshot() != signature) render(keepScroll = true)
            }
        }
    }

    private fun runAction(task: () -> Any?, after: (Any?) -> Unit) {
        if (busy) return
        busy = true
        val g = generation
        (getSystemService(Context.INPUT_METHOD_SERVICE) as InputMethodManager)
            .hideSoftInputFromWindow(col.windowToken, 0)
        val toast = Toast.makeText(this, "同步至 MAR…", Toast.LENGTH_SHORT)
        val show = Runnable { if (busy && !isDestroyed) toast.show() }
        ui.postDelayed(show, 650)
        worker.execute {
            val r = runCatching(task)
            ui.post {
                ui.removeCallbacks(show)
                toast.cancel()
                if (isDestroyed) return@post
                busy = false
                if (g != generation) return@post
                r.onSuccess {
                        offline = false
                        after(it)
                    }
                    .onFailure { e ->
                        offline = e !is ApiProblem && e !is IllegalArgumentException && e !is IllegalStateException
                        if (e is ApiProblem && e.http == 401 && page != "bind") {
                            go("bind")
                            note = e.message.orEmpty()
                            render()
                        } else {
                            note = if (offline) "已离线缓存，联网后一键重发" else e.message ?: "提交失败"
                            if (api.pending() != null && page != "bind") page = "pending"
                            render()
                        }
                    }
            }
        }
    }

    private fun submitIdempotent(route: String, body: JSONObject) {
        runAction({
            api.preparePending(route, body)
            api.sendPending()
        }) {
            val out = it as JSONObject
            go("detail", out.getString("event_id"))
        }
    }

    private fun updateHalo() {
        when (page) {
            "detail" -> {
                val e = currentEvent
                if (e == null) {
                    halo.progress = 40f
                    halo.primaryColor = ZhiYuPalette.cyan
                    halo.secondaryColor = ZhiYuPalette.safe
                } else {
                    val st = e.optString("status")
                    if (st == "queued" || st == "running") {
                        halo.progress = e.optInt("progress", 35).toFloat().coerceAtLeast(18f)
                        halo.primaryColor = ZhiYuPalette.cyan
                        halo.secondaryColor = ZhiYuPalette.safe
                    } else {
                        val v = eventStateKey(e)
                        halo.progress = 100f
                        when (v) {
                            "contradicted", "failed" -> {
                                halo.primaryColor = ZhiYuPalette.danger
                                halo.secondaryColor = Color.rgb(251, 146, 60)
                            }
                            "insufficient_evidence" -> {
                                halo.primaryColor = ZhiYuPalette.caution
                                halo.secondaryColor = Color.rgb(253, 224, 71)
                            }
                            else -> {
                                halo.primaryColor = ZhiYuPalette.safe
                                halo.secondaryColor = ZhiYuPalette.cyan
                            }
                        }
                    }
                }
            }
            "pending" -> {
                halo.progress = 72f
                halo.primaryColor = ZhiYuPalette.caution
                halo.secondaryColor = ZhiYuPalette.danger
            }
            else -> {
                val top = events.firstOrNull()
                if (top != null && top.optString("status") in listOf("queued", "running")) {
                    halo.progress = top.optInt("progress", 40).toFloat()
                    halo.primaryColor = ZhiYuPalette.cyan
                    halo.secondaryColor = ZhiYuPalette.safe
                } else if (offline) {
                    halo.progress = 100f
                    halo.primaryColor = ZhiYuPalette.caution
                    halo.secondaryColor = ZhiYuPalette.caution
                } else {
                    halo.progress = 100f
                    halo.primaryColor = ZhiYuPalette.safe
                    halo.secondaryColor = ZhiYuPalette.cyan
                }
            }
        }
    }

    private fun render(keepScroll: Boolean = false) {
        val prevY = if (keepScroll) scroll.scrollY else 0
        col.removeAllViews()
        val side = dp(30)
        col.setPadding(side, dp(18), side, dp(42))
        updateHalo()

        // Top Watch Micro Clock + Guard Tag (fits circular top chord!)
        val statusLabel = if (offline) "离线" else "知域守护"
        val topBar = styledText(
            "${timeFmt.format(Date())} · $statusLabel",
            10.5f,
            if (offline) ZhiYuPalette.caution else ZhiYuPalette.cyan,
            bold = true,
            center = true,
        )
        addViewCentered(topBar, 0)

        if (note.isNotBlank()) {
            val n = styledText(note, 11f, ZhiYuPalette.caution, bold = true, center = true)
            addViewCentered(n, 4)
        }

        when (page) {
            "bind" -> renderBind()
            "home" -> renderHome()
            "voice" -> renderVoiceHub()
            "list" -> renderList()
            "detail" -> renderSentinelDetail()
            "compose" -> renderCompose()
            "pending" -> renderPending()
            "settings" -> renderSettings()
        }

        if (prevY > 0) scroll.post { scroll.scrollTo(0, prevY) }
        signature = snapshot()
    }

    private fun addViewCentered(v: View, topDp: Int = 6, matchWidth: Boolean = false) {
        val lp =
            LinearLayout.LayoutParams(
                if (matchWidth) LinearLayout.LayoutParams.MATCH_PARENT else LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply {
                topMargin = dp(topDp)
                gravity = Gravity.CENTER_HORIZONTAL
            }
        col.addView(v, lp)
    }

    private fun watchPillButton(
        text: String,
        style: String = "surface", // primary | danger | caution | surface
        onClick: () -> Unit,
    ): TextView {
        val fg =
            when (style) {
                "primary" -> ZhiYuPalette.bgObsidian
                "danger" -> Color.rgb(254, 205, 211)
                "caution" -> Color.rgb(254, 240, 138)
                else -> ZhiYuPalette.textPrimary
            }
        val bg =
            when (style) {
                "primary" -> gradientPill(ZhiYuPalette.safe, ZhiYuPalette.cyan, 24)
                "danger" -> roundedCard(ZhiYuPalette.dangerSoft, 24, ZhiYuPalette.danger, 1)
                "caution" -> roundedCard(ZhiYuPalette.cautionSoft, 24, ZhiYuPalette.caution, 1)
                else -> roundedCard(ZhiYuPalette.surfaceWatch, 24, ZhiYuPalette.borderBright, 1)
            }
        val btn = styledText(text, 12.5f, fg, bold = true, center = true).apply {
            background = bg
            minHeight = dp(38)
            setPadding(dp(12), dp(7), dp(12), dp(7))
            isFocusable = true
            setOnClickListener { if (!busy) onClick() }
        }
        addViewCentered(btn, 6, matchWidth = true)
        return btn
    }

    private fun watchEditText(hint: String, initial: String = "", type: Int = InputType.TYPE_CLASS_TEXT): EditText {
        val et = EditText(this).apply {
            this.hint = hint
            setText(initial)
            inputType = type
            setSingleLine(true)
            textSize = 12.5f
            setTextColor(ZhiYuPalette.textPrimary)
            setHintTextColor(ZhiYuPalette.textDim)
            background = roundedCard(ZhiYuPalette.surfaceWatch, 14, ZhiYuPalette.borderBright, 1)
            setPadding(dp(10), dp(7), dp(10), dp(7))
            minHeight = dp(38)
        }
        addViewCentered(et, 6, matchWidth = true)
        return et
    }

    private fun renderHome() {
        val blocked = events.count { it.optString("verdict") == "contradicted" }
        addViewCentered(styledText("今日守护 ${events.size} · 拦截 $blocked", 10.5f, ZhiYuPalette.textSub, center = true), 3)
        val ctxLabel = if (motionState == "walking") "情境：步行移动 · 震动优先" else "情境：静坐专注 · 甩腕快核"
        addViewCentered(styledText(ctxLabel, 9.8f, ZhiYuPalette.safe, center = true), 2)

        // Central Glowing Voice Quick-Check Orb (Watch-First Independent Entry!)
        val orb = VoiceOrbView(this).apply {
            label = "抬腕快核"
            subLabel = "无手机独立首核"
            setOnClickListener { if (!busy) go("voice") }
        }
        addViewCentered(orb, 6)

        // Latest Active Event Pill (1-tap jump into Sentinel / 1-Tap Chips!)
        val latest = events.firstOrNull()
        if (latest != null) {
            val st = eventStateKey(latest)
            val head = latest.optString("watch_headline").takeIf { it.isNotBlank() } ?: verdictLabel(st)
            val style =
                when (st) {
                    "contradicted" -> "danger"
                    "insufficient_evidence" -> "caution"
                    else -> "surface"
                }
            watchPillButton("⚡ $head · V${eventVersion(latest)}", style) {
                go("detail", latest.getString("event_id"))
            }
        }

        if (api.pending() != null) {
            watchPillButton("⏳ 重试离线待确认提交", "caution") { go("pending") }
        }

        watchPillButton("核验动态 (${events.size})") { go("list") }
        watchPillButton("提醒与绑定") { go("settings") }
    }

    private fun renderVoiceHub() {
        addViewCentered(styledText("抬腕独立首核", 15f, ZhiYuPalette.textPrimary, bold = true, center = true), 4)
        addViewCentered(styledText("无需掏手机，口述或轻点场景即刻核验", 10.5f, ZhiYuPalette.textSub, center = true), 3)

        val voiceIntent =
            Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
                .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                .putExtra(RecognizerIntent.EXTRA_LANGUAGE, "zh-CN")
        if (voiceIntent.resolveActivity(packageManager) != null) {
            watchPillButton("🎙️ 按此语音口述核验", "primary") {
                creating = true
                draft = ""
                inputKind = "voice_text"
                runCatching { startActivityForResult(voiceIntent, 21) }
                    .onFailure {
                        note = "语音识别不可用，请用下方快捷口述"
                        render()
                    }
            }
        }

        // Daily Watch-First Scenarios (zero typing on circular screen!)
        watchPillButton("🍲 白醋泡鸡蛋治糖尿病", "primary") {
            submitWatchVoice(
                "长辈口述：白醋泡鸡蛋治糖尿病",
                "饭局听长辈说每天空腹喝白醋泡鸡蛋加柠檬水，坚持一个月就能彻底根治糖尿病还能抗癌。",
            )
        }
        watchPillButton("🚇 地铁2号线暴雨停运", "surface") {
            submitWatchVoice(
                "通勤听闻：地铁2号线暴雨停运",
                "地铁口听人说刚刚暴雨倒灌导致本市地铁2号线全线停运。",
            )
        }
        watchPillButton("⌨ 手动输入主张", "surface") {
            creating = true
            draft = ""
            inputKind = "text"
            go("compose", "")
        }
        watchPillButton("返回表盘") { go("home") }
    }

    private fun submitWatchVoice(title: String, utterance: String) {
        val inputs =
            JSONArray().put(
                api.makeInput(
                    utterance,
                    "voice_text",
                    "watch_voice_primary",
                    ambientContext = buildAmbientContext("voice"),
                )
            )
        submitIdempotent("/events", obj("title" to title, "mode" to "deep", "inputs" to inputs))
    }

    private fun renderList() {
        addViewCentered(styledText("跨端核验动态", 15f, ZhiYuPalette.textPrimary, bold = true, center = true), 4)
        if (events.isEmpty()) {
            addViewCentered(styledText("尚无事件，可从表盘发起或手机提交", 11.5f, ZhiYuPalette.textSub, center = true), 10)
        } else {
            for (ev in events.take(8)) {
                val st = eventStateKey(ev)
                val c = ZhiYuPalette.stateColor(st)
                val card = LinearLayout(this).apply {
                    orientation = LinearLayout.VERTICAL
                    background = roundedCard(ZhiYuPalette.surfaceWatch, 18, Color.argb(90, Color.red(c), Color.green(c), Color.blue(c)), 1)
                    setPadding(dp(12), dp(8), dp(12), dp(8))
                    setOnClickListener { if (!busy) go("detail", ev.getString("event_id")) }
                }
                val head = ev.optString("watch_headline").takeIf { it.isNotBlank() } ?: verdictLabel(st)
                card.addView(styledText("V${eventVersion(ev)} · $head", 11f, c, bold = true))
                card.addView(
                    styledText(ev.optString("title", "核验事件"), 12f, ZhiYuPalette.textPrimary, bold = true).apply {
                        maxLines = 1
                        setPadding(0, dp(2), 0, 0)
                    }
                )
                addViewCentered(card, 6, matchWidth = true)
            }
        }
        watchPillButton("返回表盘") { go("home") }
    }

    private fun renderSentinelDetail() {
        val e = currentEvent
        if (e == null) {
            addViewCentered(styledText("同步事件中…", 14f, ZhiYuPalette.textPrimary, bold = true, center = true), 14)
            watchPillButton("返回表盘") { go("home") }
            return
        }

        val st = eventStateKey(e)
        val res = e.optJSONObject("result")
        val stateColor = ZhiYuPalette.stateColor(st)
        val badge = pillBadge("V${eventVersion(e)} · ${verdictLabel(st)}", stateColor, ZhiYuPalette.stateSoftBg(st))
        addViewCentered(badge, 5)

        if (e.optString("status") in listOf("queued", "running")) {
            val pct = e.optInt("progress", 35)
            addViewCentered(styledText("MAR 辩论中 $pct%", 16f, ZhiYuPalette.cyan, bold = true, center = true), 6)
            addViewCentered(
                styledText(e.optString("detail", "正反智能体交叉核验证据…"), 11.5f, ZhiYuPalette.textSub, center = true),
                4,
            )
            watchPillButton("返回表盘（后台继续）") { go("home") }
            return
        }

        val headline = res?.optString("watch_headline")?.takeIf { it.isNotBlank() } ?: verdictLabel(st)
        val brief = res?.optString("watch_brief")?.takeIf { it.isNotBlank() }
            ?: res?.optString("summary")?.take(24)
            ?: "请在手机端查看完整证据链"

        addViewCentered(styledText(headline, 17f, stateColor, bold = true, center = true), 5)
        addViewCentered(styledText(brief, 11.5f, ZhiYuPalette.textPrimary, center = true), 3)

        // 1-Tap Metacognitive Intervention Chips from MAR Engine! (Zero keyboard needed!)
        val prompts = res?.optJSONArray("watch_prompts")?.objects().orEmpty()
        if (prompts.isNotEmpty()) {
            addViewCentered(styledText("轻触 1 秒元认知介入", 10f, ZhiYuPalette.textSub, center = true), 6)
            prompts.take(3).forEachIndexed { idx, chip ->
                val label = chip.optString("label", "补充线索")
                val payload = chip.optString("payload", label)
                val actType = chip.optString("action_type", "evidence")
                val style =
                    if (idx == 0) (if (st == "contradicted") "danger" else "primary") else "surface"
                watchPillButton("⚡ $label", style) {
                    if (actType == "deep_recheck") {
                        submitIdempotent("/events/$eventId/recheck", obj("mode" to "deep"))
                    } else {
                        val inputs =
                            JSONArray().put(
                                api.makeInput(
                                    payload,
                                    "watch_chip",
                                    "watch_metacognitive_chip",
                                    label,
                                    ambientContext = buildAmbientContext("watch_chip"),
                                )
                            )
                        submitIdempotent("/events/$eventId/evidence", obj("mode" to "deep", "inputs" to inputs))
                    }
                }
            }
        }

        watchPillButton("补充口述 / 文字") {
            creating = false
            draft = ""
            inputKind = "text"
            go("compose", eventId)
        }
        watchPillButton("返回表盘") { go("home") }
    }

    private fun renderCompose() {
        addViewCentered(
            styledText(if (creating) "发起新核验" else "手动补充线索", 14.5f, ZhiYuPalette.textPrimary, bold = true, center = true),
            4,
        )
        val f = watchEditText(if (creating) "输入要核验的主张" else "输入地点、年份或线索", draft)
        editor = f
        watchPillButton(if (creating) "创建事件" else "提交补证", "primary") {
            val txt = f.text.toString().trim()
            if (txt.isEmpty()) f.error = "请输入内容"
            else {
                val inputs = JSONArray().put(api.makeInput(txt, inputKind, "watch_manual"))
                val payload = obj("mode" to "deep", "inputs" to inputs)
                if (creating) payload.put("title", txt.take(26))
                submitIdempotent(if (creating) "/events" else "/events/$eventId/evidence", payload)
            }
        }
        watchPillButton("取消") { if (creating) go("home") else go("detail") }
    }

    private fun renderPending() {
        addViewCentered(styledText("离线队列待确认", 15f, ZhiYuPalette.caution, bold = true, center = true), 6)
        addViewCentered(styledText("已持久化幂等编号，恢复联网后重试不会重复创建版本。", 11f, ZhiYuPalette.textSub, center = true), 4)
        watchPillButton("立即重试提交", "primary") {
            runAction({ api.sendPending() }) {
                go("detail", (it as JSONObject).getString("event_id"))
            }
        }
        watchPillButton("返回表盘") { go("home") }
    }

    private fun renderSettings() {
        addViewCentered(styledText("守护提醒与配对", 14.5f, ZhiYuPalette.textPrimary, bold = true, center = true), 4)
        val enabled = api.prefs.getBoolean("reminders", false)
        addViewCentered(
            styledText(if (enabled) "后台通知守护已开启" else "前台实时同步中", 11.5f, ZhiYuPalette.safe, center = true),
            4,
        )
        watchPillButton(if (enabled) "关闭后台通知" else "开启后台通知", "primary") {
            if (enabled) {
                stopService(Intent(this, ReminderService::class.java))
                api.prefs.edit().putBoolean("reminders", false).apply()
                render()
            } else if (
                Build.VERSION.SDK_INT >= 33 &&
                    checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
            ) {
                requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 30)
            } else {
                startReminders()
            }
        }
        watchPillButton("重新配对服务") { go("bind") }
        watchPillButton("返回表盘") { go("home") }
    }

    private fun renderBind() {
        addViewCentered(styledText("连接知域服务", 15f, ZhiYuPalette.textPrimary, bold = true, center = true), 4)
        addViewCentered(styledText("与手机共用账号实现双端实时协同", 10.5f, ZhiYuPalette.textSub, center = true), 2)
        val code = watchEditText("配对码", "202688")
        val srv = watchEditText("服务地址", api.base, InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI)
        val user = watchEditText("账号", "demo")
        watchPillButton("📡 局域网自动发现") {
            runAction({ api.discoverServer() }) { found ->
                val url = found as String
                srv.setText(url)
                note = "已发现服务：$url"
                Toast.makeText(this, "已发现知域服务", Toast.LENGTH_SHORT).show()
            }
        }
        watchPillButton("一键配对绑定", "primary") {
            val root = srv.text.toString().trim()
            val who = user.text.toString().trim()
            val pass = code.text.toString().trim()
            runAction({ api.bind(root, who, pass, "watch") }) {
                events = emptyList()
                currentEvent = null
                go("home", "")
            }
        }
        if (api.connected) watchPillButton("返回表盘") { go("home") }
    }

    private fun startReminders() {
        api.prefs.edit().putBoolean("reminders", true).apply()
        startForegroundService(Intent(this, ReminderService::class.java))
        render()
    }

    override fun onRequestPermissionsResult(code: Int, permissions: Array<String>, results: IntArray) {
        super.onRequestPermissionsResult(code, permissions, results)
        if (code == 30) {
            if (results.firstOrNull() == PackageManager.PERMISSION_GRANTED) startReminders()
            else {
                note = "未授予通知权限，应用内仍可正常同步"
                render()
            }
        }
    }

    @Deprecated("platform activity result")
    override fun onActivityResult(code: Int, result: Int, data: Intent?) {
        super.onActivityResult(code, result, data)
        if (code == 21 && result == Activity.RESULT_OK) {
            val words = data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull() ?: return
            if (creating) submitWatchVoice(words.take(24), words)
            else {
                draft = words
                inputKind = "voice_text"
                editor?.setText(words)
            }
        }
    }

    @Deprecated("platform back")
    override fun onBackPressed() {
        when (page) {
            "home" -> super.onBackPressed()
            "bind" -> if (api.connected) go("home") else super.onBackPressed()
            "compose" -> if (creating) go("voice") else go("detail")
            else -> go("home")
        }
    }
}
