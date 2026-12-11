package cn.zhiyu.shared

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.HttpURLConnection
import java.net.InetAddress
import java.net.URL
import java.time.Instant
import java.util.UUID
import org.json.JSONArray
import org.json.JSONObject

fun obj(vararg pairs: Pair<String, Any?>): JSONObject =
    JSONObject().also { o -> pairs.forEach { (k, v) -> o.put(k, v ?: JSONObject.NULL) } }

fun JSONArray.objects(): List<JSONObject> = (0 until length()).mapNotNull { optJSONObject(it) }

fun uid(): String = UUID.randomUUID().toString()

fun verdictLabel(v: String): String =
    when (v) {
        "supported" -> "证据支持"
        "contradicted" -> "发现冲突"
        "insufficient_evidence" -> "待核实·拒判"
        "queued" -> "等待核验"
        "running" -> "MAR 辩论中"
        "failed" -> "核验异常"
        "cancelled" -> "已取消"
        else -> "处理中"
    }

fun distortionLabel(d: String?): String =
    when (d) {
        "none" -> "真实信息"
        "text" -> "文字事实失实"
        "image" -> "视觉/AI 伪造"
        "cross_modal" -> "旧图新用·错位"
        else -> ""
    }

fun dimLabel(v: String?): String =
    when (v) {
        "supported" -> "支持"
        "contradicted" -> "冲突"
        "not_applicable" -> "不适用"
        else -> "待核实"
    }

fun eventStateKey(e: JSONObject): String =
    if (e.optString("status") == "completed") {
        e.optJSONObject("result")?.optString("verdict")?.takeIf { it.isNotBlank() }
            ?: e.optString("verdict").takeIf { it.isNotBlank() }
            ?: "insufficient_evidence"
    } else {
        e.optString("status", "running")
    }

fun eventVersion(e: JSONObject): Int = e.optInt("latest_version", e.optInt("version", 1))

class ApiProblem(val http: Int, message: String) : Exception(message)

class ZhiYuClient(ctx: Context) {
    val prefs = ctx.getSharedPreferences("zhiyu_v2", Context.MODE_PRIVATE)

    val base: String
        get() = prefs.getString("base", "http://10.0.2.2:18765/api/v1")!!

    val token: String
        get() = prefs.getString("token", "")!!

    val deviceId: String
        get() = prefs.getString("device", "")!!

    val connected: Boolean
        get() = token.isNotEmpty() && deviceId.isNotEmpty()

    fun originRoot(): String = base.removeSuffix("/api/v1").trimEnd('/')

    fun call(
        method: String,
        route: String,
        body: JSONObject? = null,
        root: String = base,
        bearer: String = token,
    ): Any {
        val c = URL(root.trimEnd('/') + route).openConnection() as HttpURLConnection
        try {
            c.requestMethod = method
            c.connectTimeout = 5000
            c.readTimeout = 12000
            c.instanceFollowRedirects = false
            c.useCaches = false
            c.setRequestProperty("Accept", "application/json")
            if (bearer.isNotEmpty()) c.setRequestProperty("Authorization", "Bearer $bearer")
            if (body != null) {
                c.doOutput = true
                c.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                if (body.has("client_event_id")) {
                    c.setRequestProperty("Idempotency-Key", body.getString("client_event_id"))
                }
                c.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
            }
            return decode(c)
        } finally {
            c.disconnect()
        }
    }

    private fun decode(c: HttpURLConnection): Any {
        val code = c.responseCode
        val stream = if (code in 200..299) c.inputStream else c.errorStream
        val text = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty()
        if (code !in 200..299) {
            val msg =
                runCatching { JSONObject(text).optJSONObject("error")?.optString("message") }
                    .getOrNull()
            throw ApiProblem(code, msg?.takeIf { it.isNotBlank() } ?: "服务返回 HTTP $code")
        }
        return JSONObject(text).get("data")
    }

    private fun isLocalOrPrivateLanHost(host: String): Boolean {
        val h = host.lowercase().trim()
        if (h in listOf("10.0.2.2", "localhost", "127.0.0.1", "::1")) return true
        if (h.startsWith("192.168.") || h.startsWith("10.")) return true
        if (h.startsWith("172.")) {
            val second = h.split(".").getOrNull(1)?.toIntOrNull() ?: return false
            if (second in 16..31) return true
        }
        return false
    }

    fun discoverServer(timeoutMs: Int = 900, udpPort: Int = 18766): String {
        // Phase 1: Zero-config UDP broadcast / emulator bridge discovery
        runCatching {
            DatagramSocket().use { sock ->
                sock.broadcast = true
                sock.soTimeout = timeoutMs
                val req = "ZHIYU_DISCOVER_V1".toByteArray(Charsets.UTF_8)
                for (target in listOf("255.255.255.255", "10.0.2.2")) {
                    runCatching {
                        sock.send(DatagramPacket(req, req.size, InetAddress.getByName(target), udpPort))
                    }
                }
                val buf = ByteArray(2048)
                val pkt = DatagramPacket(buf, buf.size)
                sock.receive(pkt)
                val ack = JSONObject(String(pkt.data, 0, pkt.length, Charsets.UTF_8))
                if (ack.optString("magic") == "ZHIYU_DISCOVER_ACK_V1") {
                    val senderIp = pkt.address?.hostAddress.orEmpty()
                    val port = ack.optInt("api_port", 18765)
                    val path = ack.optString("api_path", "/api/v1")
                    if (senderIp.isNotBlank() && senderIp != "0.0.0.0") {
                        return "http://$senderIp:$port$path"
                    }
                    return ack.optString("preferred_lan_base", "http://10.0.2.2:$port$path")
                }
            }
        }
        // Phase 2: Emulator / Loopback HTTP discovery probe fallback
        for (candidate in listOf("http://10.0.2.2:18765/api/v1", "http://127.0.0.1:18765/api/v1")) {
            val ok =
                runCatching {
                    val d = call("GET", "/discovery", null, candidate, "") as JSONObject
                    d.optString("service").isNotBlank()
                }.getOrDefault(false)
            if (ok) return candidate
        }
        return base
    }

    fun bind(root: String, user: String, password: String, kind: String) {
        val cleanRoot = root.trimEnd('/')
        val url = URL(cleanRoot)
        require(
            url.protocol == "https" ||
                (url.protocol == "http" && isLocalOrPrivateLanHost(url.host))
        ) {
            "远程公网服务地址需要启用 HTTPS"
        }
        val auth =
            call("POST", "/auth/token", obj("username" to user, "password" to password), cleanRoot, "")
                as JSONObject
        val access = auth.getString("access_token")
        val caps =
            if (kind == "watch")
                JSONArray().put("voice_text").put("watch_chip").put("haptic").put("motion_sensor").put("lan_discovery")
            else
                JSONArray().put("text").put("image").put("share").put("ela_microscope").put("lan_discovery")
        val dev =
            call(
                "POST",
                "/devices",
                obj(
                    "device_type" to kind,
                    "display_name" to (if (kind == "watch") "知域圆屏手表" else "知域旗舰手机"),
                    "capabilities" to caps,
                ),
                cleanRoot,
                access,
            )
                as JSONObject
        prefs
            .edit()
            .clear()
            .putString("base", cleanRoot)
            .putString("token", access)
            .putString("device", dev.getString("device_id"))
            .commit()
    }

    fun listEvents(): List<JSONObject> {
        val data = call("GET", "/events?limit=30")
        val items = if (data is JSONArray) data else (data as JSONObject).getJSONArray("items")
        return items.objects()
    }

    fun eventDetail(eventId: String): JSONObject = call("GET", "/events/$eventId") as JSONObject

    fun deleteEvent(eventId: String): JSONObject = call("DELETE", "/events/$eventId") as JSONObject

    fun presets(): List<JSONObject> {
        val data = call("GET", "/presets") as JSONObject
        return data.optJSONArray("presets")?.objects().orEmpty()
    }

    fun health(): JSONObject = call("GET", "/health") as JSONObject

    fun launchPreset(caseId: String, mode: String = "deep"): JSONObject {
        val body = obj("device_id" to deviceId, "client_event_id" to uid(), "mode" to mode)
        return call("POST", "/presets/$caseId/launch", body) as JSONObject
    }

    fun preparePending(route: String, body: JSONObject): JSONObject {
        check(!prefs.contains("pending")) { "存在待确认离线提交，请先重试" }
        body.put("device_id", deviceId).put("client_event_id", uid())
        return obj("route" to route, "body" to body).also {
            check(prefs.edit().putString("pending", it.toString()).commit())
        }
    }

    fun pending(): JSONObject? = prefs.getString("pending", null)?.let { runCatching { JSONObject(it) }.getOrNull() }

    fun clearPending() {
        prefs.edit().remove("pending").commit()
    }

    fun sendPending(): JSONObject {
        val p = pending() ?: error("没有待重试的操作")
        try {
            val result = call("POST", p.getString("route"), p.getJSONObject("body")) as JSONObject
            prefs.edit().remove("pending").commit()
            return result
        } catch (problem: ApiProblem) {
            if (problem.http in listOf(400, 403, 404, 409, 413)) {
                prefs.edit().remove("pending").commit()
            }
            throw problem
        }
    }

    fun makeInput(
        text: String,
        kind: String = "text",
        source: String = "watch_input",
        chipLabel: String? = null,
        ambientContext: JSONObject? = null,
    ): JSONObject =
        obj(
            "type" to kind,
            "text" to text,
            "source" to source,
            "captured_at" to Instant.now().toString(),
        ).apply {
            if (!chipLabel.isNullOrBlank()) put("chip_label", chipLabel)
            if (ambientContext != null) put("ambient_context", ambientContext)
        }

    fun uploadImage(bytes: ByteArray, mime: String = "image/png", filename: String = "capture.png"): String {
        val boundary = "zhiyu-" + uid()
        val c = URL("$base/assets").openConnection() as HttpURLConnection
        try {
            c.requestMethod = "POST"
            c.doOutput = true
            c.connectTimeout = 6000
            c.readTimeout = 12000
            c.setRequestProperty("Authorization", "Bearer $token")
            c.setRequestProperty("Content-Type", "multipart/form-data; boundary=$boundary")
            c.outputStream.use { out ->
                out.write(
                    ("--$boundary\r\n" +
                        "Content-Disposition: form-data; name=\"file\"; filename=\"$filename\"\r\n" +
                        "Content-Type: $mime\r\n\r\n").toByteArray()
                )
                out.write(bytes)
                out.write("\r\n--$boundary--\r\n".toByteArray())
            }
            return (decode(c) as JSONObject).getString("asset_id")
        } finally {
            c.disconnect()
        }
    }

    fun fetchBitmap(pathOrUrl: String): Bitmap? {
        val target =
            if (pathOrUrl.startsWith("http://") || pathOrUrl.startsWith("https://")) pathOrUrl
            else originRoot() + pathOrUrl
        return runCatching {
            val c = URL(target).openConnection() as HttpURLConnection
            c.connectTimeout = 4500
            c.readTimeout = 8000
            if (token.isNotEmpty()) c.setRequestProperty("Authorization", "Bearer $token")
            try {
                if (c.responseCode in 200..299) BitmapFactory.decodeStream(c.inputStream) else null
            } finally {
                c.disconnect()
            }
        }.getOrNull()
    }
}
