package cn.zhiyu.shared

import android.content.Context
import android.graphics.*
import android.graphics.drawable.GradientDrawable
import android.view.Gravity
import android.view.View
import android.widget.LinearLayout
import android.widget.TextView

object ZhiYuPalette {
    val bgObsidian = Color.rgb(7, 11, 18)
    val bgPureBlack = Color.rgb(0, 0, 0)
    val surface = Color.rgb(17, 25, 40)
    val surfaceElev = Color.rgb(24, 36, 56)
    val surfaceWatch = Color.rgb(20, 27, 38)
    val border = Color.argb(56, 148, 163, 184)
    val borderBright = Color.argb(115, 148, 163, 184)

    val textPrimary = Color.rgb(241, 245, 249)
    val textSub = Color.rgb(148, 163, 184)
    val textDim = Color.rgb(100, 116, 139)

    val cyan = Color.rgb(56, 189, 248)
    val safe = Color.rgb(16, 185, 129)
    val safeSoft = Color.argb(46, 16, 185, 129)
    val caution = Color.rgb(245, 158, 11)
    val cautionSoft = Color.argb(46, 245, 158, 11)
    val danger = Color.rgb(244, 63, 94)
    val dangerSoft = Color.argb(52, 244, 63, 94)
    val infoSoft = Color.argb(44, 56, 189, 248)
    val violet = Color.rgb(167, 139, 250)
    val violetSoft = Color.argb(46, 167, 139, 250)

    fun stateColor(state: String): Int =
        when (state) {
            "supported" -> safe
            "contradicted", "failed" -> danger
            "insufficient_evidence" -> caution
            else -> cyan
        }

    fun stateSoftBg(state: String): Int =
        when (state) {
            "supported" -> safeSoft
            "contradicted", "failed" -> dangerSoft
            "insufficient_evidence" -> cautionSoft
            else -> infoSoft
        }
}

fun Context.dp(v: Int): Int = (resources.displayMetrics.density * v + 0.5f).toInt()

fun Context.roundedCard(
    fillColor: Int,
    radiusDp: Int = 18,
    strokeColor: Int = ZhiYuPalette.border,
    strokeDp: Int = 1,
): GradientDrawable =
    GradientDrawable().apply {
        setColor(fillColor)
        cornerRadius = dp(radiusDp).toFloat()
        if (strokeDp > 0) setStroke(dp(strokeDp), strokeColor)
    }

fun Context.gradientPill(
    startColor: Int,
    endColor: Int,
    radiusDp: Int = 24,
): GradientDrawable =
    GradientDrawable(GradientDrawable.Orientation.TL_BR, intArrayOf(startColor, endColor)).apply {
        cornerRadius = dp(radiusDp).toFloat()
    }

fun Context.styledText(
    content: String,
    sp: Float = 14f,
    color: Int = ZhiYuPalette.textPrimary,
    bold: Boolean = false,
    center: Boolean = false,
): TextView =
    TextView(this).apply {
        text = content
        textSize = sp
        setTextColor(color)
        includeFontPadding = false
        typeface = Typeface.create("sans-serif", if (bold) Typeface.BOLD else Typeface.NORMAL)
        gravity = if (center) Gravity.CENTER else Gravity.START or Gravity.CENTER_VERTICAL
        setLineSpacing(dp(2).toFloat(), 1.05f)
    }

fun Context.pillBadge(label: String, textColor: Int, bgColor: Int): TextView =
    styledText(label, 11f, textColor, bold = true, center = true).apply {
        background = roundedCard(bgColor, 99, Color.argb(72, Color.red(textColor), Color.green(textColor), Color.blue(textColor)), 1)
        setPadding(dp(9), dp(3), dp(9), dp(3))
        layoutParams = LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.WRAP_CONTENT,
            LinearLayout.LayoutParams.WRAP_CONTENT,
        )
    }

/**
 * Circular AMOLED Edge Halo Ring for Wear OS (384x384 round display).
 * Draws a sleek outer track and rounded-cap gradient progress/status arc along the exact bezel edge.
 */
class WatchHaloView(ctx: Context) : View(ctx) {
    var progress: Float = 100f
        set(value) {
            field = value.coerceIn(5f, 100f)
            invalidate()
        }
    var primaryColor: Int = ZhiYuPalette.safe
        set(value) {
            field = value
            invalidate()
        }
    var secondaryColor: Int = ZhiYuPalette.cyan
        set(value) {
            field = value
            invalidate()
        }

    private val trackPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        color = Color.argb(45, 148, 163, 184)
    }
    private val arcPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
    }
    private val glowPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
    }
    private val rect = RectF()

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val size = minOf(width, height).toFloat()
        if (size <= 0f) return
        val stroke = context.dp(5).toFloat()
        val inset = stroke * 1.15f
        rect.set(inset, inset, size - inset, size - inset)

        trackPaint.strokeWidth = stroke
        canvas.drawOval(rect, trackPaint)

        val sweep = (progress / 100f) * 360f
        glowPaint.strokeWidth = stroke * 2.2f
        glowPaint.color = Color.argb(54, Color.red(primaryColor), Color.green(primaryColor), Color.blue(primaryColor))
        canvas.drawArc(rect, -90f, sweep, false, glowPaint)

        arcPaint.strokeWidth = stroke
        arcPaint.shader = LinearGradient(0f, 0f, size, size, primaryColor, secondaryColor, Shader.TileMode.CLAMP)
        canvas.drawArc(rect, -90f, sweep, false, arcPaint)
    }
}

/**
 * Flagship Watch-First Voice Quick-Check Orb (central glowing sonar button on circular face).
 */
class VoiceOrbView(ctx: Context) : View(ctx) {
    var label: String = "抬腕快核"
    var subLabel: String = "语音 · 首核"
    var active: Boolean = false
        set(value) {
            field = value
            invalidate()
        }

    private val p = Paint(Paint.ANTI_ALIAS_FLAG)
    private val textPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        textAlign = Paint.Align.CENTER
        typeface = Typeface.create("sans-serif", Typeface.BOLD)
    }

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        val d = context.dp(106)
        setMeasuredDimension(d, d)
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val cx = width / 2f
        val cy = height / 2f
        val r = minOf(cx, cy) - context.dp(4)

        // Outer soft sonar ring
        p.style = Paint.Style.FILL
        p.shader = null
        p.color = if (active) Color.argb(72, 244, 63, 94) else Color.argb(46, 56, 189, 248)
        canvas.drawCircle(cx, cy, r + context.dp(3), p)

        // Main radial gradient orb (reset alpha=255 after translucent outer glow!)
        p.alpha = 255
        val c1 = if (active) Color.rgb(251, 113, 133) else Color.rgb(14, 165, 233)
        val c2 = if (active) Color.rgb(190, 18, 60) else Color.rgb(5, 150, 105)
        p.shader = RadialGradient(cx - r * 0.25f, cy - r * 0.3f, r * 1.35f, c1, c2, Shader.TileMode.CLAMP)
        canvas.drawCircle(cx, cy, r - context.dp(3), p)

        // Crisp highlight rim
        p.shader = null
        p.style = Paint.Style.STROKE
        p.strokeWidth = context.dp(1).toFloat()
        p.color = Color.argb(175, 255, 255, 255)
        canvas.drawCircle(cx, cy, r - context.dp(3), p)

        // Waveform icon bars inside top half
        p.style = Paint.Style.FILL
        p.color = Color.WHITE
        val bars = floatArrayOf(0.42f, 0.78f, 1.0f, 0.72f, 0.38f)
        val barW = context.dp(3).toFloat()
        val gap = context.dp(6).toFloat()
        val startX = cx - (bars.size - 1) * gap / 2f
        val baseY = cy - context.dp(15)
        val maxH = context.dp(20).toFloat()
        for (i in bars.indices) {
            val h = maxH * bars[i]
            val bx = startX + i * gap
            canvas.drawRoundRect(bx - barW / 2, baseY - h / 2, bx + barW / 2, baseY + h / 2, barW, barW, p)
        }

        // High-contrast crisp white labels on glowing orb
        textPaint.color = Color.WHITE
        textPaint.textSize = context.dp(13).toFloat()
        canvas.drawText(label, cx, cy + context.dp(14), textPaint)

        textPaint.color = Color.rgb(224, 242, 254)
        textPaint.textSize = context.dp(9).toFloat()
        canvas.drawText(subLabel, cx, cy + context.dp(27), textPaint)
    }
}

/**
 * Sleek Horizontal Progress Strip for Phone MAR reasoning phases.
 */
class SleekProgressView(ctx: Context) : View(ctx) {
    var progress: Int = 0
        set(value) {
            field = value.coerceIn(0, 100)
            invalidate()
        }
    var fillColor: Int = ZhiYuPalette.cyan
        set(value) {
            field = value
            invalidate()
        }

    private val p = Paint(Paint.ANTI_ALIAS_FLAG)

    override fun onMeasure(w: Int, h: Int) {
        setMeasuredDimension(MeasureSpec.getSize(w), context.dp(6))
    }

    override fun onDraw(canvas: Canvas) {
        val rad = height / 2f
        p.shader = null
        p.color = Color.argb(46, 148, 163, 184)
        canvas.drawRoundRect(0f, 0f, width.toFloat(), height.toFloat(), rad, rad, p)
        val fw = (width * (progress / 100f)).coerceAtLeast(rad * 2)
        p.shader = LinearGradient(0f, 0f, fw, 0f, fillColor, ZhiYuPalette.safe, Shader.TileMode.CLAMP)
        canvas.drawRoundRect(0f, 0f, fw, height.toFloat(), rad, rad, p)
    }
}
