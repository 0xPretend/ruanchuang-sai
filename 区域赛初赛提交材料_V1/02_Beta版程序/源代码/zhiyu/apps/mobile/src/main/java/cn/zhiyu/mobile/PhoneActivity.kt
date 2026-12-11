package cn.zhiyu.mobile

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Color
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.inputmethod.InputMethodManager
import android.widget.EditText
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import cn.zhiyu.shared.*
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executors
import org.json.JSONArray
import org.json.JSONObject

class PhoneActivity : Activity() {
    private lateinit var api: ZhiYuClient
    private lateinit var rootFrame: LinearLayout
    private lateinit var headerSlot: LinearLayout
    private lateinit var scroll: ScrollView
    private lateinit var col: LinearLayout
    private lateinit var tabBar: LinearLayout

    private val ui = Handler(Looper.getMainLooper())
    private val worker = Executors.newFixedThreadPool(3)
    private val bmpCache = ConcurrentHashMap<String, Bitmap>()

    private var page = "feed" // bind | feed | compose | detail | settings
    private var eventId = ""
    private var events = listOf<JSONObject>()
    private var presets = listOf<JSONObject>()
    private var currentEvent: JSONObject? = null
    private var healthInfo: JSONObject? = null
    private var showEla = false
    private var offline = false
    private var busy = false
    private var fetching = false
    private var visible = false
    private var note = ""
    private var sharedDraft = ""
    private var generation = 0
    private var signature = ""

    private val tick =
        object : Runnable {
            override fun run() {
                refresh()
                val fast = currentEvent?.optString("status") in listOf("queued", "running")
                ui.postDelayed(this, if (offline) 4500L else if (fast) 1200L else 2500L)
            }
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        api = ZhiYuClient(this)
        window.statusBarColor = ZhiYuPalette.bgObsidian
        window.navigationBarColor = Color.rgb(11, 17, 29)

        rootFrame = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(ZhiYuPalette.bgObsidian)
        }
        headerSlot = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(Color.rgb(11, 17, 29))
            setPadding(dp(18), dp(14), dp(18), dp(12))
        }
        rootFrame.addView(headerSlot, LinearLayout.LayoutParams(-1, -2))

        val dividerTop = View(this).apply { setBackgroundColor(ZhiYuPalette.border) }
        rootFrame.addView(dividerTop, LinearLayout.LayoutParams(-1, dp(1)))

        scroll = ScrollView(this).apply {
            isVerticalScrollBarEnabled = false
            isFillViewport = true
        }
        col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            isFocusableInTouchMode = true
        }
        scroll.addView(col, LinearLayout.LayoutParams(-1, -2))
        rootFrame.addView(scroll, LinearLayout.LayoutParams(-1, 0, 1f))

        val dividerBot = View(this).apply { setBackgroundColor(ZhiYuPalette.border) }
        rootFrame.addView(dividerBot, LinearLayout.LayoutParams(-1, dp(1)))

        tabBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setBackgroundColor(Color.rgb(11, 17, 29))
            setPadding(dp(10), dp(8), dp(10), dp(10))
        }
        rootFrame.addView(tabBar, LinearLayout.LayoutParams(-1, -2))
        setContentView(rootFrame)

        events =
            runCatching { JSONArray(api.prefs.getString("events", "[]")).objects() }
                .getOrDefault(emptyList())

        handleShareIntent(intent)
        if (!api.connected) page = "bind"
        render()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleShareIntent(intent)
        render()
    }

    private fun handleShareIntent(inIntent: Intent?) {
        if (inIntent?.action == Intent.ACTION_SEND && inIntent.type?.startsWith("text/") == true) {
            val shared = inIntent.getStringExtra(Intent.EXTRA_TEXT)?.trim().orEmpty()
            if (shared.isNotBlank()) {
                sharedDraft = shared
                if (api.connected) page = "compose"
            }
        }
    }

    override fun onResume() {
        super.onResume()
        visible = true
        ui.removeCallbacks(tick)
        ui.post(tick)
    }

    override fun onPause() {
        visible = false
        ui.removeCallbacks(tick)
        super.onPause()
    }

    override fun onDestroy() {
        ui.removeCallbacks(tick)
        worker.shutdownNow()
        super.onDestroy()
    }

    private fun go(target: String, key: String = eventId) {
        page = target
        eventId = key
        showEla = false
        generation++
        note = ""
        signature = ""
        if (target == "detail") {
            currentEvent =
                api.prefs.getString("event.$eventId", null)?.let {
                    runCatching { JSONObject(it) }.getOrNull()
                }
        }
        render()
        refresh()
    }

    private fun snapshot() =
        "$page|$offline|$showEla|${events.size}|${events.firstOrNull()?.optString("event_id")}|${events.firstOrNull()?.optInt("latest_version")}|${events.firstOrNull()?.optString("status")}|${presets.size}|${currentEvent?.toString()}|$note"

    private fun refresh() {
        if (!visible || busy || fetching || !api.connected || page == "bind") return
        fetching = true
        val g = generation
        val which = page
        val key = eventId
        worker.execute {
            val r =
                runCatching {
                    val list = api.listEvents()
                    val det = if (which == "detail" && key.isNotBlank()) api.eventDetail(key) else null
                    val pr = if (presets.isEmpty() || which == "compose") runCatching { api.presets() }.getOrDefault(presets) else presets
                    val h = runCatching { api.health() }.getOrNull()
                    arrayOf(list, det, pr, h)
                }
            ui.post {
                fetching = false
                if (isDestroyed || g != generation || !visible || busy) return@post
                r.onSuccess { arr ->
                        offline = false
                        @Suppress("UNCHECKED_CAST")
                        events = arr[0] as List<JSONObject>
                        api.prefs.edit().putString("events", JSONArray(events).toString()).apply()
                        val det = arr[1] as? JSONObject
                        if (det != null && (currentEvent == null || eventVersion(det) >= eventVersion(currentEvent!!))) {
                            currentEvent = det
                            api.prefs.edit().putString("event.$key", det.toString()).apply()
                        }
                        @Suppress("UNCHECKED_CAST")
                        presets = arr[2] as List<JSONObject>
                        healthInfo = (arr[3] as? JSONObject) ?: healthInfo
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
        val t = Toast.makeText(this, "正在提交至 MAR 引擎…", Toast.LENGTH_SHORT)
        val show = Runnable { if (busy && !isDestroyed) t.show() }
        ui.postDelayed(show, 650)
        worker.execute {
            val r = runCatching(task)
            ui.post {
                ui.removeCallbacks(show)
                t.cancel()
                if (isDestroyed) return@post
                busy = false
                if (g != generation) return@post
                r.onSuccess {
                        offline = false
                        after(it)
                    }
                    .onFailure { e ->
                        offline = e !is ApiProblem && e !is IllegalArgumentException && e !is IllegalStateException
                        note = if (offline) "未连上后端，请检查服务是否启动" else e.message ?: "请求失败"
                        render()
                    }
            }
        }
    }

    private fun loadImageAsync(urlPath: String, target: ImageView) {
        val cached = bmpCache[urlPath]
        if (cached != null) {
            target.setImageBitmap(cached)
            return
        }
        worker.execute {
            val bmp = api.fetchBitmap(urlPath)
            if (bmp != null) {
                bmpCache[urlPath] = bmp
                ui.post {
                    if (!isDestroyed) target.setImageBitmap(bmp)
                }
            }
        }
    }

    private fun render(keepScroll: Boolean = false) {
        val y = if (keepScroll) scroll.scrollY else 0
        renderHeader()
        renderTabBar()

        col.removeAllViews()
        col.setPadding(dp(16), dp(14), dp(16), dp(24))

        if (note.isNotBlank()) {
            val banner = styledText(note, 12.5f, ZhiYuPalette.caution, bold = true).apply {
                background = roundedCard(ZhiYuPalette.cautionSoft, 12, ZhiYuPalette.caution, 1)
                setPadding(dp(12), dp(8), dp(12), dp(8))
            }
            add(banner, 0)
        }
        if (offline && page != "bind") {
            val off = styledText("连接中断 · 当前显示本地缓存记录", 12f, ZhiYuPalette.caution, bold = true).apply {
                background = roundedCard(ZhiYuPalette.cautionSoft, 12, ZhiYuPalette.caution, 1)
                setPadding(dp(12), dp(7), dp(12), dp(7))
            }
            add(off, 6)
        }

        when (page) {
            "bind" -> renderBind()
            "feed" -> renderFeed()
            "compose" -> renderCompose()
            "detail" -> renderDetail()
            "settings" -> renderSettings()
        }

        if (y > 0) scroll.post { scroll.scrollTo(0, y) }
        signature = snapshot()
    }

    private fun renderHeader() {
        headerSlot.removeAllViews()
        val mark = styledText("知", 15f, ZhiYuPalette.bgObsidian, bold = true, center = true).apply {
            background = gradientPill(ZhiYuPalette.cyan, ZhiYuPalette.safe, 10)
            layoutParams = LinearLayout.LayoutParams(dp(32), dp(32))
        }
        headerSlot.addView(mark)

        val titleCol = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(10), 0, 0, 0)
        }
        titleCol.addView(styledText("知域 ZhiYu", 16f, ZhiYuPalette.textPrimary, bold = true))
        val engLabel =
            if (healthInfo?.optBoolean("has_live_llm") == true) {
                "DeepSeek 实时 MAR · 手机显微镜"
            } else {
                "MAR 多智能体 · 双端协同"
            }
        titleCol.addView(styledText(engLabel, 11f, ZhiYuPalette.textSub))
        headerSlot.addView(titleCol, LinearLayout.LayoutParams(0, -2, 1f))

        val statusPill =
            if (!api.connected) pillBadge("未绑定", ZhiYuPalette.caution, ZhiYuPalette.cautionSoft)
            else if (offline) pillBadge("离线", ZhiYuPalette.caution, ZhiYuPalette.cautionSoft)
            else pillBadge("⌚ 双端同步", ZhiYuPalette.safe, ZhiYuPalette.safeSoft)
        headerSlot.addView(statusPill)
    }

    private fun renderTabBar() {
        tabBar.removeAllViews()
        tabBar.visibility = if (page == "bind") View.GONE else View.VISIBLE
        if (page == "bind") return

        val tabs = listOf(
            Triple("feed", "🛡️ 核验动态", page == "feed" || page == "detail"),
            Triple("compose", "➕ 图文采集", page == "compose"),
            Triple("settings", "⌚ 双端守护", page == "settings"),
        )
        for ((key, label, active) in tabs) {
            val item = styledText(
                label,
                12.5f,
                if (active) ZhiYuPalette.cyan else ZhiYuPalette.textSub,
                bold = active,
                center = true,
            ).apply {
                background = if (active) roundedCard(ZhiYuPalette.infoSoft, 12, Color.argb(90, 56, 189, 248), 1) else null
                setPadding(dp(8), dp(9), dp(8), dp(9))
                setOnClickListener { if (!busy) go(key) }
            }
            tabBar.addView(item, LinearLayout.LayoutParams(0, -2, 1f).apply { setMargins(dp(4), 0, dp(4), 0) })
        }
    }

    private fun add(v: View, topDp: Int = 10) {
        col.addView(v, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(topDp) })
    }

    private fun actionBtn(label: String, primary: Boolean = false, danger: Boolean = false, onClick: () -> Unit): TextView {
        val fg = if (primary) ZhiYuPalette.bgObsidian else if (danger) Color.rgb(254, 205, 211) else ZhiYuPalette.textPrimary
        val bg =
            when {
                primary -> gradientPill(ZhiYuPalette.cyan, ZhiYuPalette.safe, 14)
                danger -> roundedCard(ZhiYuPalette.dangerSoft, 14, ZhiYuPalette.danger, 1)
                else -> roundedCard(ZhiYuPalette.surfaceElev, 14, ZhiYuPalette.borderBright, 1)
            }
        return styledText(label, 14f, fg, bold = true, center = true).apply {
            background = bg
            minHeight = dp(44)
            setPadding(dp(14), dp(10), dp(14), dp(10))
            setOnClickListener { if (!busy) onClick() }
        }
    }

    private fun fieldInput(hint: String, initial: String = "", multiLine: Boolean = false, type: Int = InputType.TYPE_CLASS_TEXT): EditText =
        EditText(this).apply {
            this.hint = hint
            setText(initial)
            setTextColor(ZhiYuPalette.textPrimary)
            setHintTextColor(ZhiYuPalette.textDim)
            textSize = 14f
            background = roundedCard(Color.rgb(11, 17, 29), 14, ZhiYuPalette.borderBright, 1)
            setPadding(dp(12), dp(10), dp(12), dp(10))
            if (multiLine) {
                minLines = 3
                gravity = Gravity.TOP or Gravity.START
            } else {
                setSingleLine(true)
                inputType = type
                minHeight = dp(44)
            }
        }

    private fun renderFeed() {
        // 3-Column Daily Guard KPI Row
        val kpiRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        val total = events.size
        val blocked = events.count { it.optString("verdict") == "contradicted" }
        val pending = events.count { it.optString("verdict") == "insufficient_evidence" }

        fun kpi(num: Int, lbl: String, colr: Int): LinearLayout =
            LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                gravity = Gravity.CENTER
                background = roundedCard(ZhiYuPalette.surface, 16)
                setPadding(dp(8), dp(12), dp(8), dp(12))
                addView(styledText(num.toString(), 21f, colr, bold = true, center = true))
                addView(styledText(lbl, 11f, ZhiYuPalette.textSub, center = true).apply { setPadding(0, dp(3), 0, 0) })
            }

        kpiRow.addView(kpi(total, "累计核验", ZhiYuPalette.cyan), LinearLayout.LayoutParams(0, -2, 1f).apply { rightMargin = dp(6) })
        kpiRow.addView(kpi(blocked, "高危拦截", ZhiYuPalette.danger), LinearLayout.LayoutParams(0, -2, 1f).apply { leftMargin = dp(3); rightMargin = dp(3) })
        kpiRow.addView(kpi(pending, "待腕确认", ZhiYuPalette.caution), LinearLayout.LayoutParams(0, -2, 1f).apply { leftMargin = dp(6) })
        add(kpiRow, 2)

        // Quick CTA
        add(actionBtn("➕ 新建图文核验 / 体验 6 大日常场景", primary = true) { go("compose") }, 12)

        add(styledText("跨端实时核验动态", 14f, ZhiYuPalette.textSub, bold = true), 14)

        if (events.isEmpty()) {
            val empty = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                gravity = Gravity.CENTER
                background = roundedCard(ZhiYuPalette.surface, 18)
                setPadding(dp(20), dp(26), dp(20), dp(26))
                addView(styledText("尚无核验事件", 16f, ZhiYuPalette.textPrimary, bold = true, center = true))
                addView(styledText("可从手机采集图文，或直接抬起手表语音首核。", 12.5f, ZhiYuPalette.textSub, center = true).apply { setPadding(0, dp(6), 0, 0) })
            }
            add(empty, 8)
            return
        }

        for (ev in events) {
            val st = eventStateKey(ev)
            val c = ZhiYuPalette.stateColor(st)
            val card = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = roundedCard(ZhiYuPalette.surface, 18, Color.argb(72, Color.red(c), Color.green(c), Color.blue(c)), 1)
                setPadding(dp(14), dp(12), dp(14), dp(12))
                setOnClickListener { if (!busy) go("detail", ev.getString("event_id")) }
            }

            val topRow = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            topRow.addView(pillBadge(verdictLabel(st), c, ZhiYuPalette.stateSoftBg(st)))
            val spacer = View(this)
            topRow.addView(spacer, LinearLayout.LayoutParams(0, 1, 1f))
            val origin = if (ev.optString("origin_device") == "watch") "⌚ 手表首核" else "📱 手机发起"
            topRow.addView(styledText("$origin · V${eventVersion(ev)}", 11.5f, ZhiYuPalette.textSub, bold = true))
            card.addView(topRow)

            card.addView(
                styledText(ev.optString("title", "多模态核验"), 15.5f, ZhiYuPalette.textPrimary, bold = true).apply {
                    setPadding(0, dp(8), 0, dp(4))
                }
            )
            val summary = ev.optString("summary").takeIf { it.isNotBlank() } ?: ev.optString("detail", "MAR 多智能体分析中…")
            card.addView(styledText(summary, 12.5f, ZhiYuPalette.textSub).apply { maxLines = 2 })

            if (ev.optString("status") in listOf("queued", "running")) {
                val bar = SleekProgressView(this).apply { progress = ev.optInt("progress", 30) }
                card.addView(bar, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(8) })
            } else {
                val metaText = "📱 手机 ${ev.optInt("phone_inputs", 0)} 条  ·  ⌚ 手表 ${ev.optInt("watch_inputs", 0)} 条"
                card.addView(styledText(metaText, 11f, ZhiYuPalette.textDim).apply { setPadding(0, dp(6), 0, 0) })
            }
            add(card, 10)
        }
    }

    private fun renderCompose() {
        add(styledText("新建多模态图文核验", 18f, ZhiYuPalette.textPrimary, bold = true), 2)
        add(styledText("提交后由 MAR 多智能体辩论，手表实时承接防谣护栏与 1 秒介入。", 12.5f, ZhiYuPalette.textSub), 4)

        val formCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = roundedCard(ZhiYuPalette.surface, 18)
            setPadding(dp(14), dp(14), dp(14), dp(14))
        }
        val titleIn = fieldInput("事件标题（可选）")
        val textIn = fieldInput("输入或粘贴待核验文案、通知或谣言…", sharedDraft, multiLine = true)
        formCard.addView(titleIn, LinearLayout.LayoutParams(-1, -2))
        formCard.addView(textIn, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(10) })
        val submitBtn = actionBtn("🚀 启动 MAR 跨端核验", primary = true) {
            val txt = textIn.text.toString().trim()
            if (txt.isEmpty()) {
                textIn.error = "请输入待核验内容"
            } else {
                val t = titleIn.text.toString().trim().ifEmpty { txt.take(24) }
                runAction({
                    val inputs = JSONArray().put(api.makeInput(txt, "text", "phone_compose"))
                    api.preparePending("/events", obj("title" to t, "mode" to "deep", "inputs" to inputs))
                    api.sendPending()
                }) {
                    sharedDraft = ""
                    go("detail", (it as JSONObject).getString("event_id"))
                }
            }
        }
        formCard.addView(submitBtn, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(12) })
        add(formCard, 10)

        add(styledText("日常高频多模态场景库（含真实测试图卡）", 14f, ZhiYuPalette.cyan, bold = true), 16)
        for (p in presets) {
            val card = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = roundedCard(ZhiYuPalette.surface, 16)
                setPadding(dp(14), dp(12), dp(14), dp(12))
                setOnClickListener {
                    if (!busy) {
                        val cid = p.getString("case_id")
                        runAction({ api.launchPreset(cid, "deep") }) {
                            go("detail", (it as JSONObject).getString("event_id"))
                        }
                    }
                }
            }
            val top = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
            val isWatch = p.optString("recommended_origin") == "watch"
            top.addView(
                pillBadge(
                    p.optString("badge", "日常场景"),
                    if (isWatch) ZhiYuPalette.safe else ZhiYuPalette.cyan,
                    if (isWatch) ZhiYuPalette.safeSoft else ZhiYuPalette.infoSoft,
                )
            )
            card.addView(top)
            card.addView(styledText(p.optString("title"), 15f, ZhiYuPalette.textPrimary, bold = true).apply { setPadding(0, dp(6), 0, dp(3)) })
            card.addView(styledText(p.optString("description"), 12f, ZhiYuPalette.textSub))
            add(card, 8)
        }
    }

    private fun renderDetail() {
        val e = currentEvent
        if (e == null) {
            add(styledText("正在同步 MAR 详情…", 16f, ZhiYuPalette.textPrimary, bold = true), 16)
            add(actionBtn("返回动态") { go("feed") }, 12)
            return
        }

        val st = eventStateKey(e)
        val c = ZhiYuPalette.stateColor(st)
        val res = e.optJSONObject("result")

        // Top nav + version pills
        val navRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        val backBtn = styledText("← 动态", 13f, ZhiYuPalette.cyan, bold = true).apply {
            setPadding(dp(6), dp(4), dp(10), dp(4))
            setOnClickListener { go("feed") }
        }
        navRow.addView(backBtn)
        navRow.addView(View(this), LinearLayout.LayoutParams(0, 1, 1f))
        val hist = e.optJSONArray("history")?.objects().orEmpty()
        for (h in hist) {
            val v = h.optInt("version", 1)
            val isLatest = v == eventVersion(e)
            navRow.addView(
                pillBadge(
                    "V$v",
                    if (isLatest) ZhiYuPalette.cyan else ZhiYuPalette.textSub,
                    if (isLatest) ZhiYuPalette.infoSoft else ZhiYuPalette.surface,
                ).apply {
                    (layoutParams as LinearLayout.LayoutParams).leftMargin = dp(4)
                }
            )
        }
        add(navRow, 0)

        // Verdict Hero Card
        val hero = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = roundedCard(ZhiYuPalette.surface, 20, c, 1)
            setPadding(dp(16), dp(14), dp(16), dp(14))
        }
        val badges = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        badges.addView(pillBadge("V${eventVersion(e)} · ${verdictLabel(st)}", c, ZhiYuPalette.stateSoftBg(st)))
        val dist = distortionLabel(res?.optString("distortion_type"))
        if (dist.isNotBlank()) {
            badges.addView(
                pillBadge(dist, ZhiYuPalette.violet, ZhiYuPalette.violetSoft).apply {
                    (layoutParams as LinearLayout.LayoutParams).leftMargin = dp(6)
                }
            )
        }
        hero.addView(badges)
        hero.addView(styledText(e.optString("title"), 18f, ZhiYuPalette.textPrimary, bold = true).apply { setPadding(0, dp(8), 0, dp(6)) })
        hero.addView(
            styledText(
                res?.optString("summary")?.takeIf { it.isNotBlank() } ?: e.optString("detail", "MAR 多智能体辩论中…"),
                13.5f,
                Color.rgb(226, 232, 240),
            )
        )

        val diff = res?.optJSONObject("version_diff")
        if (diff?.optBoolean("has_previous") == true) {
            val diffBox = styledText("✨ " + diff.optString("change_note"), 12f, Color.rgb(209, 250, 229), bold = true).apply {
                background = roundedCard(ZhiYuPalette.safeSoft, 12, ZhiYuPalette.safe, 1)
                setPadding(dp(10), dp(8), dp(10), dp(8))
            }
            hero.addView(diffBox, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(10) })
        }
        add(hero, 10)

        // Original Image + ELA Forensic Heatmap Toggle
        val assetId = e.optString("image_asset_id")
        val vf = res?.optJSONObject("visual_forensics")
        val elaFile = vf?.optString("ela_preview_asset").orEmpty()
        if (assetId.isNotBlank()) {
            val imgCard = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = roundedCard(ZhiYuPalette.surface, 18)
                setPadding(dp(12), dp(12), dp(12), dp(12))
            }
            val hdr = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
            hdr.addView(styledText("🔬 图像与 ELA 物理取证", 13.5f, ZhiYuPalette.textPrimary, bold = true), LinearLayout.LayoutParams(0, -2, 1f))
            if (elaFile.isNotBlank()) {
                val toggle = styledText(
                    if (showEla) "查看原图" else "切换 ELA 热力图",
                    11.5f,
                    ZhiYuPalette.cyan,
                    bold = true,
                ).apply {
                    background = roundedCard(ZhiYuPalette.infoSoft, 10, ZhiYuPalette.cyan, 1)
                    setPadding(dp(9), dp(4), dp(9), dp(4))
                    setOnClickListener {
                        showEla = !showEla
                        render(keepScroll = true)
                    }
                }
                hdr.addView(toggle)
            }
            imgCard.addView(hdr)

            val iv = ImageView(this).apply {
                adjustViewBounds = true
                scaleType = ImageView.ScaleType.FIT_CENTER
                maxHeight = dp(200)
            }
            imgCard.addView(iv, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(8) })
            val path = if (showEla && elaFile.isNotBlank()) "/api/v1/assets/ela/$elaFile" else "/api/v1/assets/$assetId"
            loadImageAsync(path, iv)

            val ela = vf?.optJSONObject("ela")
            if (ela != null) {
                imgCard.addView(
                    styledText(
                        "${ela.optString("note")}（异常度 ${ela.optDouble("anomaly_score")} · pHash ${vf.optString("phash")}）",
                        11.5f,
                        ZhiYuPalette.textSub,
                    ).apply { setPadding(0, dp(8), 0, 0) }
                )
            }
            add(imgCard, 10)
        }

        // 3-Agent Dimensions Grid
        val dims = res?.optJSONObject("dimensions")
        val reasons = res?.optJSONObject("dimension_reasons")
        if (dims != null) {
            val dimRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            val items = listOf(
                Triple("文本真实", dims.optString("text"), reasons?.optString("text").orEmpty()),
                Triple("图像真实", dims.optString("image"), reasons?.optString("image").orEmpty()),
                Triple("图文一致", dims.optString("consistency"), reasons?.optString("consistency").orEmpty()),
            )
            items.forEachIndexed { idx, (label, code, _) ->
                val dc = ZhiYuPalette.stateColor(if (code == "not_applicable") "queued" else code)
                val box = LinearLayout(this).apply {
                    orientation = LinearLayout.VERTICAL
                    gravity = Gravity.CENTER
                    background = roundedCard(ZhiYuPalette.surface, 14)
                    setPadding(dp(8), dp(10), dp(8), dp(10))
                    addView(styledText(label, 11f, ZhiYuPalette.textSub, center = true))
                    addView(
                        pillBadge(dimLabel(code), dc, ZhiYuPalette.stateSoftBg(code)).apply {
                            (layoutParams as LinearLayout.LayoutParams).topMargin = dp(6)
                        }
                    )
                }
                dimRow.addView(
                    box,
                    LinearLayout.LayoutParams(0, -2, 1f).apply {
                        if (idx > 0) leftMargin = dp(6)
                    },
                )
            }
            add(dimRow, 10)
        }

        // MAR Metacognitive Debate Theater (Paper Core!)
        val trace = res?.optJSONObject("mar_trace")
        if (trace != null) {
            val marCard = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = roundedCard(ZhiYuPalette.surface, 18, Color.argb(80, 56, 189, 248), 1)
                setPadding(dp(14), dp(12), dp(14), dp(12))
            }
            marCard.addView(styledText("🧬 MAR 元认知辩论剧场（正方 vs 反方）", 14f, ZhiYuPalette.cyan, bold = true))
            marCard.addView(
                styledText(
                    "专家角色：${trace.optString("role_title")} — ${trace.optString("role_profile")}",
                    12f,
                    ZhiYuPalette.textSub,
                ).apply { setPadding(0, dp(6), 0, dp(6)) }
            )

            val rounds = trace.optJSONArray("debate_rounds")?.objects().orEmpty()
            for (r in rounds) {
                val b = r.optJSONObject("believer")
                val s = r.optJSONObject("skeptic")
                val rt = r.optJSONObject("routing")
                marCard.addView(
                    styledText(
                        "Round ${r.optInt("round")} · Routing: ${rt?.optString("decision")} (D=${rt?.optDouble("confidence_score")})",
                        12f,
                        ZhiYuPalette.violet,
                        bold = true,
                    ).apply { setPadding(0, dp(8), 0, dp(4)) }
                )
                if (b != null) {
                    val bBox = LinearLayout(this).apply {
                        orientation = LinearLayout.VERTICAL
                        background = roundedCard(Color.rgb(11, 24, 28), 12, Color.argb(90, 16, 185, 129), 1)
                        setPadding(dp(10), dp(8), dp(10), dp(8))
                    }
                    bBox.addView(styledText("🛡️ Believer 正方（Draft → Self-Critique → Refine）", 11.5f, ZhiYuPalette.safe, bold = true))
                    bBox.addView(styledText("初判：${b.optString("draft")}", 11.5f, ZhiYuPalette.textPrimary).apply { setPadding(0, dp(4), 0, 0) })
                    bBox.addView(styledText("自省：${b.optString("self_critique")}", 11.5f, ZhiYuPalette.caution).apply { setPadding(0, dp(3), 0, 0) })
                    bBox.addView(styledText("修正：${b.optString("refine")}", 11.5f, Color.rgb(209, 250, 229)).apply { setPadding(0, dp(3), 0, 0) })
                    marCard.addView(bBox, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(4) })
                }
                if (s != null) {
                    val sBox = LinearLayout(this).apply {
                        orientation = LinearLayout.VERTICAL
                        background = roundedCard(Color.rgb(28, 14, 22), 12, Color.argb(90, 244, 63, 94), 1)
                        setPadding(dp(10), dp(8), dp(10), dp(8))
                    }
                    sBox.addView(styledText("🔍 Skeptic 反方（Draft → Self-Critique → Refine）", 11.5f, ZhiYuPalette.danger, bold = true))
                    sBox.addView(styledText("初判：${s.optString("draft")}", 11.5f, ZhiYuPalette.textPrimary).apply { setPadding(0, dp(4), 0, 0) })
                    sBox.addView(styledText("自省：${s.optString("self_critique")}", 11.5f, ZhiYuPalette.caution).apply { setPadding(0, dp(3), 0, 0) })
                    sBox.addView(styledText("修正：${s.optString("refine")}", 11.5f, Color.rgb(254, 205, 211)).apply { setPadding(0, dp(3), 0, 0) })
                    marCard.addView(sBox, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(6) })
                }
            }
            val ltm = trace.optString("long_term_memory")
            if (ltm.isNotBlank()) {
                marCard.addView(styledText("🧠 LTM 长期记忆共识：$ltm", 11.5f, ZhiYuPalette.textSub).apply { setPadding(0, dp(8), 0, 0) })
            }
            add(marCard, 10)
        }

        // Authoritative External Evidence Cards
        val evs = res?.optJSONArray("evidence")?.objects().orEmpty()
        if (evs.isNotEmpty()) {
            add(styledText("📚 权威外部溯源依据（${evs.size}）", 14f, ZhiYuPalette.textPrimary, bold = true), 14)
            for (src in evs) {
                val url = src.optString("source_url")
                val card = LinearLayout(this).apply {
                    orientation = LinearLayout.VERTICAL
                    background = roundedCard(ZhiYuPalette.surface, 16)
                    setPadding(dp(14), dp(11), dp(14), dp(11))
                }
                card.addView(styledText(src.optString("title"), 13.5f, ZhiYuPalette.cyan, bold = true))
                card.addView(styledText(src.optString("excerpt"), 12f, ZhiYuPalette.textSub).apply { setPadding(0, dp(4), 0, dp(6)) })
                if (url.startsWith("https://")) {
                    card.addView(
                        styledText("🔗 打开权威原文链接 ↗", 12f, ZhiYuPalette.safe, bold = true).apply {
                            setOnClickListener {
                                runCatching { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) }
                                    .onFailure { note = url; render(keepScroll = true) }
                            }
                        }
                    )
                }
                add(card, 8)
            }
        }

        // Cross-device timeline
        val inputs = e.optJSONArray("inputs")?.objects().orEmpty()
        val timeCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = roundedCard(ZhiYuPalette.surface, 16)
            setPadding(dp(14), dp(12), dp(14), dp(12))
        }
        timeCard.addView(styledText("🔄 跨端证据汇聚时间线", 13.5f, ZhiYuPalette.textPrimary, bold = true))
        for (inp in inputs) {
            val isWatch = inp.optString("device_type") == "watch"
            val ctxObj = inp.optJSONObject("ambient_context")
            val ctxSuffix =
                when (ctxObj?.optString("motion_state")) {
                    "walking" -> " · 步行通勤态"
                    "stationary" -> " · 静坐专注态"
                    else -> ""
                }
            val tag =
                (if (isWatch) "⌚ 手表端 V${inp.optInt("version", 1)}" else "📱 手机端 V${inp.optInt("version", 1)}") +
                    ctxSuffix
            val content = if (inp.optString("type") == "image") "图像附件（已完成 OCR + ELA + pHash 取证）" else inp.optString("text")
            timeCard.addView(styledText(tag, 11.5f, if (isWatch) ZhiYuPalette.safe else ZhiYuPalette.cyan, bold = true).apply { setPadding(0, dp(8), 0, dp(2)) })
            timeCard.addView(styledText(content, 12.5f, ZhiYuPalette.textPrimary))
        }
        add(timeCard, 10)

        // Bottom actions
        val actRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        actRow.addView(
            actionBtn("🔁 深度复核") {
                runAction({
                    api.preparePending("/events/$eventId/recheck", obj("mode" to "deep"))
                    api.sendPending()
                }) { go("detail", eventId) }
            },
            LinearLayout.LayoutParams(0, -2, 1f).apply { rightMargin = dp(6) },
        )
        actRow.addView(
            actionBtn("🗑 删除事件", danger = true) {
                runAction({ api.deleteEvent(eventId) }) {
                    currentEvent = null
                    eventId = ""
                    go("feed", "")
                }
            },
            LinearLayout.LayoutParams(0, -2, 1f).apply { leftMargin = dp(6) },
        )
        add(actRow, 12)
    }

    private fun renderSettings() {
        add(styledText("双端协同与引擎状态", 18f, ZhiYuPalette.textPrimary, bold = true), 2)
        val infoCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = roundedCard(ZhiYuPalette.surface, 18)
            setPadding(dp(14), dp(14), dp(14), dp(14))
        }
        val mode = healthInfo?.optString("engine_mode", "mar-hybrid-local") ?: "mar-hybrid-local"
        val model = healthInfo?.optString("model", "MAR-Hybrid-Local-v2") ?: "MAR-Hybrid-Local-v2"
        infoCard.addView(styledText("当前后端地址：${api.base}", 13f, ZhiYuPalette.textPrimary, bold = true))
        infoCard.addView(styledText("MAR 引擎模式：$mode（$model）", 12.5f, ZhiYuPalette.cyan).apply { setPadding(0, dp(6), 0, 0) })
        infoCard.addView(styledText("双端共享配对账号：demo / 202688", 12.5f, ZhiYuPalette.textSub).apply { setPadding(0, dp(6), 0, 0) })
        infoCard.addView(
            styledText(
                "提示：在电脑浏览器打开 http://127.0.0.1:18765/ 可随时填入 DeepSeek API Key 并同步展示 MAR 元认知大屏。",
                12f,
                ZhiYuPalette.safe,
            ).apply { setPadding(0, dp(8), 0, 0) }
        )
        add(infoCard, 10)
        add(actionBtn("重新绑定服务器与账号") { go("bind") }, 12)
    }

    private fun renderBind() {
        add(styledText("连接知域跨端服务", 22f, ZhiYuPalette.textPrimary, bold = true), 16)
        add(styledText("手机端与 Wear OS 手表端使用同一账号与配对码绑定后，即刻开启 MAR 双端实时协同。", 13f, ZhiYuPalette.textSub), 6)

        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = roundedCard(ZhiYuPalette.surface, 20)
            setPadding(dp(16), dp(16), dp(16), dp(16))
        }
        val codeIn = fieldInput("配对码", "202688")
        val srvIn = fieldInput("服务地址", api.base, type = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI)
        val userIn = fieldInput("账号", "demo")
        card.addView(styledText("配对码", 12f, ZhiYuPalette.textSub, bold = true))
        card.addView(codeIn, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(4) })
        card.addView(styledText("服务地址", 12f, ZhiYuPalette.textSub, bold = true).apply { setPadding(0, dp(10), 0, 0) })
        card.addView(srvIn, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(4) })
        card.addView(styledText("账号", 12f, ZhiYuPalette.textSub, bold = true).apply { setPadding(0, dp(10), 0, 0) })
        card.addView(userIn, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(4) })

        card.addView(
            actionBtn("📡 局域网自动发现知域服务") {
                runAction({ api.discoverServer() }) { found ->
                    srvIn.setText(found as String)
                    Toast.makeText(this, "已自动发现服务：$found", Toast.LENGTH_SHORT).show()
                }
            },
            LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(12) },
        )

        card.addView(
            actionBtn("一键绑定知域服务", primary = true) {
                runAction({
                    api.bind(srvIn.text.toString().trim(), userIn.text.toString().trim(), codeIn.text.toString().trim(), "mobile")
                }) {
                    events = emptyList()
                    currentEvent = null
                    go("feed", "")
                }
            },
            LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(10) },
        )
        add(card, 14)
        if (api.connected) add(actionBtn("返回首页") { go("feed") }, 10)
    }

    @Deprecated("platform back")
    override fun onBackPressed() {
        when (page) {
            "feed" -> super.onBackPressed()
            "bind" -> if (api.connected) go("feed") else super.onBackPressed()
            else -> go("feed")
        }
    }
}
