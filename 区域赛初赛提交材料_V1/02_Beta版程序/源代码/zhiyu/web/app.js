/* ZhiYu Flagship Dual-Device Interactive Showcase & MAR Brain Console */

const state = {
  token: "",
  pairingCode: "",
  phoneDeviceId: "",
  watchDeviceId: "",
  presets: [],
  events: [],
  selectedEventId: null,
  selectedEvent: null,
  phoneTab: "feed", // feed | compose | detail
  watchPage: "home", // home | sentinel | queue
  watchOffline: false,
  watchPendingQueue: [],
  showElaMode: false,
  selectedHistoryVer: null,
  liveProgress: {}, // event_id -> {phase, progress, detail}
  uploadedAssetId: null,
  uploadedPreviewUrl: null,
  composeTitle: "",
  composeText: "",
  composeMode: "deep",
  ws: null,
  config: null,
  voiceListening: false,
};

const VERDICT_META = {
  supported: { label: "证据支持", cls: "safe", color: "#10b981", ring: "url(#ringGradSafe)" },
  contradicted: { label: "发现冲突", cls: "danger", color: "#f43f5e", ring: "url(#ringGradDanger)" },
  insufficient_evidence: { label: "待核实·拒判", cls: "caution", color: "#f59e0b", ring: "url(#ringGradCaution)" },
  queued: { label: "队列等待", cls: "info", color: "#38bdf8", ring: "url(#ringGradSafe)" },
  running: { label: "MAR 辩论中", cls: "info", color: "#38bdf8", ring: "url(#ringGradSafe)" },
  failed: { label: "核验异常", cls: "danger", color: "#f43f5e", ring: "url(#ringGradDanger)" },
};

const DISTORTION_CN = {
  none: "真实信息（无篡改）",
  text: "文字事实失实",
  image: "视觉/AI 图像伪造",
  cross_modal: "图文错位 / 旧图新用",
};

function esc(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function uid() {
  return (crypto.randomUUID ? crypto.randomUUID() : "cid-" + Date.now() + "-" + Math.random().toString(16).slice(2));
}

let toastTimer = null;
function toast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 3000);
}

async function api(method, path, body = null, isForm = false) {
  const headers = {};
  if (state.token) headers["Authorization"] = "Bearer " + state.token;
  const opts = { method, headers };
  if (body !== null) {
    if (isForm) {
      opts.body = body;
    } else {
      headers["Content-Type"] = "application/json";
      if (body.client_event_id) headers["Idempotency-Key"] = body.client_event_id;
      opts.body = JSON.stringify(body);
    }
  }
  const resp = await fetch("/api/v1" + path, opts);
  const json = await resp.json();
  if (!resp.ok) {
    throw new Error(json?.error?.message || `HTTP ${resp.status}`);
  }
  return json.data;
}

function updateClocks() {
  const d = new Date();
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  const t = `${hh}:${mm}`;
  const pc = document.getElementById("phoneClock");
  const wc = document.getElementById("watchClock");
  if (pc) pc.textContent = t;
  if (wc) wc.textContent = t;
}

function triggerWatchBuzz(level) {
  const chassis = document.getElementById("watchChassis");
  if (!chassis) return;
  chassis.classList.remove("buzz-danger", "buzz-caution", "buzz-safe");
  void chassis.offsetWidth;
  if (level === "danger") chassis.classList.add("buzz-danger");
  else if (level === "caution") chassis.classList.add("buzz-caution");
  else chassis.classList.add("buzz-safe");
}

function setWatchArc(pct, ringGrad = "url(#ringGradSafe)") {
  const arc = document.getElementById("watchArc");
  if (!arc) return;
  const circumference = 2 * Math.PI * 144;
  const clamped = Math.max(4, Math.min(100, pct));
  arc.setAttribute("stroke", ringGrad);
  arc.style.strokeDashoffset = String(circumference * (1 - clamped / 100));
}

function connectWS() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(`${proto}//${location.host}/ws`);
  state.ws = ws;
  ws.onopen = () => {
    document.getElementById("wsDot").className = "dot pulse";
    document.getElementById("wsText").textContent = "双端 WebSocket 实时同步";
  };
  ws.onclose = () => {
    document.getElementById("wsDot").className = "dot warn";
    document.getElementById("wsText").textContent = "重连中…";
    setTimeout(connectWS, 2500);
  };
  ws.onmessage = async (evt) => {
    try {
      const msg = JSON.parse(evt.data);
      if (msg.type === "task.progress") {
        state.liveProgress[msg.event_id] = msg;
        const island = document.getElementById("dynamicIsland");
        island.classList.add("active");
        document.getElementById("islandText").textContent = `${msg.progress}% · ${msg.phase}`;
        if (!state.selectedEventId || state.selectedEventId === msg.event_id) {
          state.selectedEventId = msg.event_id;
          state.watchPage = "sentinel";
          setWatchArc(msg.progress, "url(#ringGradSafe)");
        }
        renderPipeline(msg.phase, msg.status);
        renderWatch();
        renderPhone();
      } else if (msg.type === "task.updated") {
        state.liveProgress[msg.event_id] = msg;
        if (msg.status === "completed" || msg.status === "failed") {
          document.getElementById("dynamicIsland").classList.remove("active");
          triggerWatchBuzz(msg.watch_alert_level || "caution");
          toast(`⌚ 双端同步完成 V${msg.version}：${msg.watch_headline || msg.verdict || msg.status}`);
        }
        await refreshEvents(msg.event_id);
        if (msg.status === "completed") {
          state.watchPage = "sentinel";
          renderWatch();
        }
      } else if (msg.type === "config.updated") {
        state.config = msg.config;
        renderEngineBadge();
      } else if (msg.type === "event.deleted") {
        if (state.selectedEventId === msg.event_id) {
          state.selectedEventId = null;
          state.selectedEvent = null;
        }
        await refreshEvents();
      }
    } catch (e) {
      console.error(e);
    }
  };
}

async function bootstrap() {
  updateClocks();
  setInterval(updateClocks, 15000);
  const auth = await api("POST", "/auth/showcase", {});
  state.token = auth.access_token;
  state.pairingCode = auth.pairing_code;
  state.phoneDeviceId = auth.phone_device_id;
  state.watchDeviceId = auth.watch_device_id;
  document.getElementById("pairingCodeBadge").textContent = `demo / ${state.pairingCode}`;

  const [presetsData, cfgData] = await Promise.all([
    api("GET", "/presets"),
    api("GET", "/config/mar"),
  ]);
  state.presets = presetsData.presets || [];
  state.config = cfgData;
  renderEngineBadge();
  renderScenarioStrip();
  connectWS();
  await refreshEvents();
  bindGlobalHandlers();
}

function renderEngineBadge() {
  const el = document.getElementById("engineModeText");
  if (!state.config) return;
  if (state.config.has_live_llm) {
    el.innerHTML = `<strong style="color:#34d399;">DeepSeek 实时 MAR</strong> · ${esc(state.config.model)}`;
  } else {
    el.innerHTML = `MAR 本地混合引擎 <span style="color:#fbbf24;">(可填 DeepSeek Key)</span>`;
  }
}

function renderScenarioStrip() {
  const bar = document.getElementById("scenarioBar");
  const chips = state.presets
    .map((p, idx) => {
      const isW = p.recommended_origin === "watch";
      return `<button class="scenario-chip" data-preset="${esc(p.case_id)}" title="${esc(p.description)}">
        <span class="origin-badge ${isW ? "origin-watch" : "origin-phone"}">${isW ? "⌚ 手表首核" : "📱 手机发起"}</span>
        <span>${idx + 1}. ${esc(p.title.slice(0, 17))}</span>
      </button>`;
    })
    .join("");
  bar.innerHTML = `<span class="scenario-label">🎬 一键演示剧本：</span>${chips}`;
  bar.querySelectorAll("[data-preset]").forEach((btn) => {
    btn.addEventListener("click", () => launchPreset(btn.dataset.preset));
  });
}

async function launchPreset(caseId) {
  const preset = state.presets.find((p) => p.case_id === caseId);
  if (!preset) return;
  const fromWatch = preset.recommended_origin === "watch";
  const devId = fromWatch ? state.watchDeviceId : state.phoneDeviceId;
  toast(fromWatch ? `⌚ 手表端抬腕发起语音核验：${preset.title}` : `📱 手机端提交图文核验：${preset.title}`);
  try {
    const out = await api("POST", `/presets/${caseId}/launch`, {
      device_id: devId,
      client_event_id: uid(),
      mode: "deep",
    });
    state.selectedEventId = out.event_id;
    state.selectedHistoryVer = null;
    state.showElaMode = false;
    state.phoneTab = "detail";
    state.watchPage = "sentinel";
    await refreshEvents(out.event_id);
  } catch (err) {
    toast("启动失败：" + err.message);
  }
}

async function refreshEvents(focusId = null) {
  const data = await api("GET", "/events?limit=30");
  state.events = data.items || [];
  if (focusId) state.selectedEventId = focusId;
  else if (!state.selectedEventId && state.events.length) state.selectedEventId = state.events[0].event_id;

  if (state.selectedEventId) {
    try {
      state.selectedEvent = await api("GET", `/events/${state.selectedEventId}`);
    } catch {
      state.selectedEvent = null;
    }
  }
  renderAll();
}

function renderAll() {
  renderPhone();
  renderWatch();
  renderBrain();
}

/* ==================== PHONE RENDERER ==================== */
function renderPhone() {
  document.querySelectorAll(".p-tab").forEach((t) => {
    t.classList.toggle("active", t.dataset.tab === state.phoneTab);
  });
  const body = document.getElementById("phoneBody");

  if (state.phoneTab === "feed") {
    const total = state.events.length;
    const blocked = state.events.filter((e) => e.verdict === "contradicted").length;
    const pending = state.events.filter((e) => e.verdict === "insufficient_evidence").length;

    let html = `
      <div class="p-hero-bar">
        <div>
          <div style="font-size:13px;font-weight:800;">知域 · 跨端可信守护</div>
          <div style="font-size:10.5px;color:#94a3b8;margin-top:2px;">⌚ 圆屏手表已协同 · 实时双向同步</div>
        </div>
        <span class="badge safe">● 在线</span>
      </div>

      <div class="p-stats-row">
        <div class="p-stat">
          <div class="p-stat-num" style="color:#7dd3fc;">${total}</div>
          <div class="p-stat-lbl">核验事件</div>
        </div>
        <div class="p-stat">
          <div class="p-stat-num" style="color:#fb7185;">${blocked}</div>
          <div class="p-stat-lbl">高危拦截</div>
        </div>
        <div class="p-stat">
          <div class="p-stat-num" style="color:#fbbf24;">${pending}</div>
          <div class="p-stat-lbl">待腕上确认</div>
        </div>
      </div>
    `;

    if (!state.events.length) {
      html += `
        <div class="p-card" style="text-align:center;padding:22px 12px;">
          <div style="font-size:22px;">🛡️</div>
          <div style="font-size:13px;font-weight:700;margin-top:6px;">暂无核验记录</div>
          <div style="font-size:11px;color:var(--text-sub);margin-top:4px;">可从上方剧本一键体验，或点下方「图文采集」/ 右侧手表语音发起</div>
          <button class="btn primary sm" style="margin-top:10px;" onclick="switchPhoneTab('compose')">立即采集图文</button>
        </div>
      `;
    } else {
      for (const ev of state.events) {
        const key = ev.status === "completed" ? (ev.verdict || "insufficient_evidence") : ev.status;
        const meta = VERDICT_META[key] || VERDICT_META.running;
        const selected = ev.event_id === state.selectedEventId;
        const thumb = ev.image_asset_id
          ? `<img class="p-thumb" src="/api/v1/assets/${esc(ev.image_asset_id)}" alt="图卡" />`
          : `<div class="p-thumb-voice">🎙️</div>`;
        const originTag = ev.origin_device === "watch" ? "⌚ 手表首核" : "📱 手机发起";
        html += `
          <div class="p-card clickable ${selected ? "selected" : ""}" data-open-ev="${esc(ev.event_id)}">
            <div class="p-event-row">
              ${thumb}
              <div style="flex:1;min-width:0;">
                <div style="display:flex;align-items:center;justify-content:space-between;gap:4px;">
                  <span class="badge ${meta.cls}">${esc(meta.label)}</span>
                  <span style="font-size:10px;color:var(--text-dim);font-family:var(--font-mono);">V${ev.latest_version}</span>
                </div>
                <div style="font-size:12.5px;font-weight:700;margin-top:4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(ev.title)}</div>
                <div style="font-size:10.5px;color:var(--text-sub);margin-top:3px;display:flex;gap:6px;flex-wrap:wrap;">
                  <span>${originTag}</span>
                  <span>·</span>
                  <span>📱${ev.phone_inputs} / ⌚${ev.watch_inputs}</span>
                </div>
              </div>
            </div>
            ${ev.status !== "completed" ? `
              <div style="margin-top:8px;height:4px;border-radius:99px;background:rgba(148,163,184,0.18);overflow:hidden;">
                <div style="width:${ev.progress || 20}%;height:100%;background:linear-gradient(90deg,#38bdf8,#10b981);transition:width 0.3s;"></div>
              </div>
            ` : ""}
          </div>
        `;
      }
    }
    body.innerHTML = html;
    body.querySelectorAll("[data-open-ev]").forEach((card) => {
      card.addEventListener("click", async () => {
        state.selectedEventId = card.dataset.openEv;
        state.phoneTab = "detail";
        state.showElaMode = false;
        await refreshEvents(card.dataset.openEv);
      });
    });
    return;
  }

  if (state.phoneTab === "compose") {
    body.innerHTML = `
      <div style="font-size:14px;font-weight:800;">新建多模态图文核验</div>
      <div style="font-size:11px;color:var(--text-sub);margin-top:-6px;">提交后手机负责深度证据链，手表同步承接进度环与防谣提醒</div>

      <div class="p-card" style="display:flex;flex-direction:column;gap:8px;">
        <input class="p-input" id="pTitleInput" placeholder="事件简短标题（可选）" value="${esc(state.composeTitle)}" />
        <textarea class="p-textarea" id="pTextInput" placeholder="粘贴可疑新闻、聊天转发文案或活动通知…">${esc(state.composeText)}</textarea>
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
          <label class="btn sm" style="cursor:pointer;">
            🖼️ 上传本地配图
            <input type="file" id="pFileInput" accept="image/png,image/jpeg" style="display:none;" />
          </label>
          <select id="pModeSelect" class="p-input" style="width:auto;padding:5px 8px;font-size:11px;">
            <option value="deep" ${state.composeMode === "deep" ? "selected" : ""}>深度 MAR（多轮辩论）</option>
            <option value="fast" ${state.composeMode === "fast" ? "selected" : ""}>快速 MAR（1 轮）</option>
          </select>
        </div>
        ${state.uploadedPreviewUrl ? `<img class="p-img-preview" src="${esc(state.uploadedPreviewUrl)}" />` : ""}
        <button class="btn primary" id="pSubmitBtn" style="width:100%;">🚀 启动 MAR 跨端核验</button>
      </div>

      <div style="font-size:11.5px;font-weight:700;color:var(--text-sub);margin-top:2px;">日常高频样例库（点击即测）</div>
      ${state.presets.map((p) => `
        <div class="p-card clickable" data-phone-preset="${esc(p.case_id)}">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;">
            <span style="font-size:12px;font-weight:700;">${esc(p.title)}</span>
            <span class="badge ${p.recommended_origin === "watch" ? "safe" : "info"}">${esc(p.badge)}</span>
          </div>
          <div style="font-size:11px;color:var(--text-sub);margin-top:4px;line-height:1.45;">${esc(p.description)}</div>
        </div>
      `).join("")}
    `;

    document.getElementById("pFileInput").addEventListener("change", async (e) => {
      const f = e.target.files?.[0];
      if (!f) return;
      const fd = new FormData();
      fd.append("file", f);
      try {
        const res = await api("POST", "/assets", fd, true);
        state.uploadedAssetId = res.asset_id;
        state.uploadedPreviewUrl = res.url;
        state.composeTitle = document.getElementById("pTitleInput").value;
        state.composeText = document.getElementById("pTextInput").value;
        toast("图像上传成功，将自动执行 OCR + ELA + pHash 取证");
        renderPhone();
      } catch (err) {
        toast("上传失败：" + err.message);
      }
    });

    document.getElementById("pSubmitBtn").addEventListener("click", async () => {
      const title = document.getElementById("pTitleInput").value.trim();
      const text = document.getElementById("pTextInput").value.trim();
      const mode = document.getElementById("pModeSelect").value;
      if (!text && !state.uploadedAssetId) {
        toast("请至少输入一段待核验文字或上传配图");
        return;
      }
      const inputs = [];
      if (text) inputs.push({ type: "text", text, source: "phone_compose" });
      if (state.uploadedAssetId) inputs.push({ type: "image", asset_id: state.uploadedAssetId, source: "phone_upload" });
      try {
        const out = await api("POST", "/events", {
          device_id: state.phoneDeviceId,
          client_event_id: uid(),
          title: title || text.slice(0, 24) || "图文核验",
          mode,
          inputs,
        });
        state.composeTitle = "";
        state.composeText = "";
        state.uploadedAssetId = null;
        state.uploadedPreviewUrl = null;
        state.selectedEventId = out.event_id;
        state.phoneTab = "detail";
        state.watchPage = "sentinel";
        toast("📱 已提交 MAR 核验，手表同步进入实时守护");
        await refreshEvents(out.event_id);
      } catch (err) {
        toast("提交失败：" + err.message);
      }
    });

    body.querySelectorAll("[data-phone-preset]").forEach((el) => {
      el.addEventListener("click", () => launchPreset(el.dataset.phonePreset));
    });
    return;
  }

  // Detail View
  const ev = state.selectedEvent;
  if (!ev) {
    body.innerHTML = `<div class="p-card" style="text-align:center;padding:24px;">请先选择或创建一条核验事件</div>`;
    return;
  }

  const res = ev.result || {};
  const statusKey = ev.status === "completed" ? (res.verdict || "insufficient_evidence") : ev.status;
  const meta = VERDICT_META[statusKey] || VERDICT_META.running;
  const dims = res.dimensions || {};
  const vf = res.visual_forensics || {};
  const elaUrl = vf.ela_preview_asset ? `/api/v1/assets/ela/${vf.ela_preview_asset}` : null;
  const origUrl = ev.image_asset_id ? `/api/v1/assets/${ev.image_asset_id}` : null;

  const dimBadge = (v) => {
    if (v === "supported") return `<span class="badge safe">支持</span>`;
    if (v === "contradicted") return `<span class="badge danger">冲突</span>`;
    if (v === "not_applicable") return `<span class="badge" style="background:rgba(100,116,139,0.2);color:#94a3b8;">不适用</span>`;
    return `<span class="badge caution">待核实</span>`;
  };

  let html = `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;">
      <button class="btn sm" onclick="switchPhoneTab('feed')">← 返回</button>
      <div style="display:flex;gap:4px;align-items:center;">
        ${(ev.history || []).map((h) => `<span class="badge ${h.version === ev.latest_version ? "info" : ""}" style="${h.version === ev.latest_version ? "" : "background:rgba(30,41,59,0.8);color:#94a3b8;"}">V${h.version}</span>`).join("")}
      </div>
    </div>

    <div class="p-card" style="border-color:${meta.color}55;background:linear-gradient(145deg, ${meta.color}1e, rgba(15,23,42,0.95));">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;">
        <span class="badge ${meta.cls}">V${ev.latest_version} · ${esc(meta.label)}</span>
        ${res.distortion_type ? `<span class="badge violet">${esc(DISTORTION_CN[res.distortion_type] || res.distortion_type)}</span>` : ""}
      </div>
      <div style="font-size:14px;font-weight:800;margin-top:6px;">${esc(ev.title)}</div>
      <div style="font-size:11.5px;color:#e2e8f0;margin-top:5px;line-height:1.55;">
        ${esc(res.summary || ev.detail || "MAR 多智能体正在开展元认知辩论…")}
      </div>
      ${res.version_diff?.has_previous ? `
        <div class="diff-banner" style="margin-top:8px;font-size:11px;">
          ✨ ${esc(res.version_diff.change_note)}
        </div>
      ` : ""}
    </div>
  `;

  if (origUrl) {
    html += `
      <div class="p-card">
        <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:6px;">
          <span style="font-size:11.5px;font-weight:700;">🔬 图像与 ELA 篡改取证</span>
          ${elaUrl ? `<button class="btn sm" id="toggleElaBtn">${state.showElaMode ? "查看原图" : "切换 ELA 热力图"}</button>` : ""}
        </div>
        <img class="p-img-preview" src="${esc(state.showElaMode && elaUrl ? elaUrl : origUrl)}" />
        ${vf.ela ? `<div style="font-size:10.5px;color:var(--text-sub);margin-top:6px;">${esc(vf.ela.note)} (异常度 ${vf.ela.anomaly_score})</div>` : ""}
      </div>
    `;
  }

  if (ev.status === "completed" && res.dimensions) {
    html += `
      <div class="dim-grid">
        <div class="dim-box">
          <div style="font-size:10px;color:var(--text-sub);margin-bottom:4px;">文本真实</div>
          ${dimBadge(dims.text)}
        </div>
        <div class="dim-box">
          <div style="font-size:10px;color:var(--text-sub);margin-bottom:4px;">图像真实</div>
          ${dimBadge(dims.image)}
        </div>
        <div class="dim-box">
          <div style="font-size:10px;color:var(--text-sub);margin-bottom:4px;">图文一致</div>
          ${dimBadge(dims.consistency)}
        </div>
      </div>
    `;
  }

  // Evidence sources
  if ((res.evidence || []).length) {
    html += `
      <div class="p-card">
        <div style="font-size:11.5px;font-weight:700;margin-bottom:6px;">📚 权威溯源依据（${res.evidence.length}）</div>
        ${res.evidence.map((e) => `
          <div style="padding:7px 0;border-top:1px solid rgba(148,163,184,0.12);font-size:11px;">
            <div style="display:flex;justify-content:space-between;gap:6px;align-items:center;">
              <strong style="color:#7dd3fc;">${esc(e.title)}</strong>
              <span class="badge ${e.relation === "refutes" ? "danger" : e.relation === "supports" ? "safe" : "info"}">${e.relation === "refutes" ? "反驳" : e.relation === "supports" ? "支持" : "参考"}</span>
            </div>
            <div style="color:var(--text-sub);margin-top:3px;line-height:1.45;">${esc(e.excerpt)}</div>
            ${e.source_url ? `<a href="${esc(e.source_url)}" target="_blank" rel="noopener" style="color:#38bdf8;font-size:10.5px;text-decoration:none;">🔗 打开权威原链 ↗</a>` : ""}
          </div>
        `).join("")}
      </div>
    `;
  }

  // Cross-device timeline
  html += `
    <div class="p-card">
      <div style="font-size:11.5px;font-weight:700;margin-bottom:6px;">🔄 跨端证据汇聚时间线</div>
      ${(ev.inputs || []).map((inp) => `
        <div style="display:flex;gap:7px;align-items:flex-start;padding:5px 0;border-top:1px solid rgba(148,163,184,0.10);font-size:11px;">
          <span>${inp.device_type === "watch" ? "⌚" : "📱"}</span>
          <div style="flex:1;">
            <span style="color:${inp.device_type === "watch" ? "#6ee7b7" : "#7dd3fc"};font-weight:700;">V${inp.version || 1} · ${inp.device_type === "watch" ? "手表端" : "手机端"}</span>
            <div style="color:#cbd5e1;margin-top:1px;">${inp.type === "image" ? "上传图文附件（已视觉取证）" : esc(inp.text)}</div>
          </div>
        </div>
      `).join("")}
    </div>

    <div style="display:flex;gap:8px;">
      <button class="btn sm" style="flex:1;" id="phoneRecheckBtn">🔁 手机深度复核</button>
      <button class="btn sm" style="color:#fb7185;" id="phoneDeleteBtn">🗑 删除</button>
    </div>
  `;

  body.innerHTML = html;
  const toggleEla = document.getElementById("toggleElaBtn");
  if (toggleEla) {
    toggleEla.addEventListener("click", () => {
      state.showElaMode = !state.showElaMode;
      renderPhone();
    });
  }
  const recheckBtn = document.getElementById("phoneRecheckBtn");
  if (recheckBtn) {
    recheckBtn.addEventListener("click", async () => {
      await api("POST", `/events/${ev.event_id}/recheck`, {
        device_id: state.phoneDeviceId,
        client_event_id: uid(),
        mode: "deep",
      });
      toast("已触发新一轮深度复核");
    });
  }
  const delBtn = document.getElementById("phoneDeleteBtn");
  if (delBtn) {
    delBtn.addEventListener("click", async () => {
      await api("DELETE", `/events/${ev.event_id}`);
      state.selectedEventId = null;
      state.selectedEvent = null;
      state.phoneTab = "feed";
      toast("已按隐私规范删除该事件");
      await refreshEvents();
    });
  }
}

window.switchPhoneTab = function (tab) {
  state.phoneTab = tab;
  renderPhone();
};

/* ==================== CIRCULAR SMARTWATCH RENDERER ==================== */
function renderWatch() {
  document.querySelectorAll(".w-nav-pill").forEach((b) => {
    b.classList.toggle("active", b.dataset.wpage === state.watchPage);
  });
  const connTag = document.getElementById("watchConnTag");
  connTag.textContent = state.watchOffline ? "离线缓存" : "知域守护";
  connTag.style.color = state.watchOffline ? "#fbbf24" : "#6ee7b7";

  const main = document.getElementById("watchMain");
  const ev = state.selectedEvent;

  // Pending offline bar below watch
  const pBox = document.getElementById("watchPendingBox");
  if (state.watchPendingQueue.length) {
    pBox.style.display = "block";
    pBox.innerHTML = `
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
        <span>离线待确认队列：${state.watchPendingQueue.length} 条（幂等键已持久化）</span>
        ${!state.watchOffline ? `<button class="btn primary sm" id="retryPendingWatchBtn">立即重发</button>` : `<span>请关闭飞行模式</span>`}
      </div>
    `;
    const rb = document.getElementById("retryPendingWatchBtn");
    if (rb) rb.addEventListener("click", flushWatchPendingQueue);
  } else {
    pBox.style.display = "none";
  }

  // PAGE 1: WATCH-FIRST HOME (Independent Voice Quick-Check!)
  if (state.watchPage === "home") {
    setWatchArc(100, "url(#ringGradSafe)");
    const blocked = state.events.filter((e) => e.verdict === "contradicted").length;
    main.innerHTML = `
      <div style="font-size:10.5px;color:#94a3b8;">今日守护 ${state.events.length} · 拦截 ${blocked}</div>
      <button class="watch-voice-orb ${state.voiceListening ? "listening" : ""}" id="watchVoiceOrb">
        <span style="font-size:26px;">🎙️</span>
        <span style="font-size:11.5px;font-weight:800;">${state.voiceListening ? "聆听中…" : "抬腕快核"}</span>
      </button>
      <div style="font-size:10px;color:#94a3b8;">无手机态独立入口 · 1 秒语音发核</div>
      <button class="watch-chip-btn" id="watchHealthDemoBtn" style="margin-top:2px;">
        <span>🍲 模拟口述：白醋治糖尿病</span>
      </button>
    `;
    document.getElementById("watchVoiceOrb").addEventListener("click", startWatchVoiceCheck);
    document.getElementById("watchHealthDemoBtn").addEventListener("click", () => launchPreset("health_vinegar_watch"));
    return;
  }

  // PAGE 2: REAL-TIME SENTINEL & 1-TAP METACOGNITIVE INTERVENTION!
  if (state.watchPage === "sentinel") {
    if (!ev) {
      setWatchArc(40, "url(#ringGradSafe)");
      main.innerHTML = `
        <div style="font-size:22px;">⌚</div>
        <div style="font-size:13px;font-weight:700;">腕上哨兵待命中</div>
        <div style="font-size:10.5px;color:#94a3b8;">手机发起或抬腕口述后，这里实时同步 MAR 进度与 1 秒介入芯片</div>
      `;
      return;
    }

    const lp = state.liveProgress[ev.event_id];
    const isRunning = ev.status === "queued" || ev.status === "running";
    if (isRunning) {
      const pct = lp?.progress || ev.progress || 35;
      setWatchArc(pct, "url(#ringGradSafe)");
      main.innerHTML = `
        <div class="badge info">V${ev.latest_version} · ${pct}%</div>
        <div style="font-size:14px;font-weight:800;margin-top:2px;">MAR 辩论推理中</div>
        <div style="font-size:11px;color:#94a3b8;line-height:1.45;max-width:210px;">
          ${esc(lp?.detail || ev.detail || "正反智能体交叉核验证据…")}
        </div>
        <div style="font-size:10px;color:#64748b;">可继续使用手机，高危自动震动提醒</div>
      `;
      return;
    }

    const res = ev.result || {};
    const vKey = res.verdict || "insufficient_evidence";
    const meta = VERDICT_META[vKey] || VERDICT_META.insufficient_evidence;
    setWatchArc(100, meta.ring);

    const prompts = (res.watch_prompts || []).slice(0, 2);
    const headline = res.watch_headline || meta.label;
    const brief = res.watch_brief || (res.summary || "").slice(0, 24);

    main.innerHTML = `
      <span class="badge ${meta.cls}">V${ev.latest_version} · ${esc(meta.label)}</span>
      <div style="font-size:16px;font-weight:900;color:${meta.color};line-height:1.2;">${esc(headline)}</div>
      <div style="font-size:11px;color:#e2e8f0;line-height:1.38;max-width:218px;">${esc(brief)}</div>
      <div style="width:100%;display:flex;flex-direction:column;align-items:center;gap:5px;margin-top:3px;">
        ${prompts.map((chip, idx) => `
          <button class="watch-chip-btn ${idx === 0 ? (vKey === "contradicted" ? "danger" : "primary") : ""}"
                  data-watch-chip="${esc(chip.chip_id)}" title="${esc(chip.hint || "")}">
            <span>⚡ ${esc(chip.label)}</span>
          </button>
        `).join("")}
      </div>
    `;

    main.querySelectorAll("[data-watch-chip]").forEach((btn) => {
      const chip = prompts.find((c) => c.chip_id === btn.dataset.watchChip);
      if (chip) btn.addEventListener("click", () => sendWatchIntervention(ev.event_id, chip));
    });
    return;
  }

  // PAGE 3: WATCH RECENT EVENTS
  setWatchArc(100, "url(#ringGradSafe)");
  if (!state.events.length) {
    main.innerHTML = `<div style="font-size:12px;color:#94a3b8;">暂无腕上事件记录</div>`;
    return;
  }
  main.innerHTML = `
    <div style="width:100%;display:flex;flex-direction:column;align-items:center;gap:6px;max-height:190px;overflow-y:auto;">
      ${state.events.slice(0, 5).map((e) => {
        const vk = e.status === "completed" ? (e.verdict || "insufficient_evidence") : e.status;
        const m = VERDICT_META[vk] || VERDICT_META.running;
        return `
          <button class="watch-chip-btn" data-watch-select="${esc(e.event_id)}" style="justify-content:space-between;padding:6px 12px;">
            <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:135px;">${esc(e.title)}</span>
            <span style="color:${m.color};font-size:10px;">V${e.latest_version}</span>
          </button>
        `;
      }).join("")}
    </div>
  `;
  main.querySelectorAll("[data-watch-select]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      state.selectedEventId = btn.dataset.watchSelect;
      state.watchPage = "sentinel";
      state.phoneTab = "detail";
      await refreshEvents(btn.dataset.watchSelect);
    });
  });
}

async function sendWatchIntervention(eventId, chip) {
  const isRecheck = chip.action_type === "deep_recheck";
  const route = isRecheck ? `/events/${eventId}/recheck` : `/events/${eventId}/evidence`;
  const payload = isRecheck
    ? { device_id: state.watchDeviceId, client_event_id: uid(), mode: "deep" }
    : {
        device_id: state.watchDeviceId,
        client_event_id: uid(),
        mode: "deep",
        inputs: [
          {
            type: "watch_chip",
            text: chip.payload,
            chip_label: chip.label,
            source: "watch_metacognitive_chip",
          },
        ],
      };

  if (state.watchOffline) {
    state.watchPendingQueue.push({ route, payload, label: chip.label });
    toast(`✈️ 手表离线：已持久化「${chip.label}」（幂等键已保存）`);
    renderWatch();
    return;
  }

  try {
    toast(`⌚ 手表 1 秒介入：「${chip.label}」→ 触发 MAR 增量辩论`);
    await api("POST", route, payload);
    state.phoneTab = "detail";
    await refreshEvents(eventId);
  } catch (err) {
    toast("提交失败：" + err.message);
  }
}

async function flushWatchPendingQueue() {
  if (state.watchOffline || !state.watchPendingQueue.length) return;
  const items = [...state.watchPendingQueue];
  state.watchPendingQueue = [];
  for (const item of items) {
    try {
      await api("POST", item.route, item.payload);
      toast(`✅ 离线队列已自动重发（复用幂等键）：${item.label}`);
    } catch (err) {
      state.watchPendingQueue.push(item);
      toast("重发失败：" + err.message);
    }
  }
  await refreshEvents();
}

function startWatchVoiceCheck() {
  const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (SpeechRec) {
    const rec = new SpeechRec();
    rec.lang = "zh-CN";
    state.voiceListening = true;
    renderWatch();
    rec.onresult = (e) => {
      state.voiceListening = false;
      const transcript = e.results?.[0]?.[0]?.transcript || "";
      if (transcript) submitWatchVoiceText(transcript);
      renderWatch();
    };
    rec.onerror = () => {
      state.voiceListening = false;
      renderWatch();
      toast("浏览器未开启麦克风权限，可直接点击下方口述快捷按钮或输入框");
    };
    rec.onend = () => {
      state.voiceListening = false;
      renderWatch();
    };
    try {
      rec.start();
    } catch {
      state.voiceListening = false;
      renderWatch();
    }
  } else {
    toast("当前浏览器不支持 Web Speech，请直接点击「模拟口述」或在手表下方输入口述内容");
  }
}

async function submitWatchVoiceText(text) {
  const clean = text.trim();
  if (!clean) return;
  const payload = {
    device_id: state.watchDeviceId,
    client_event_id: uid(),
    title: clean.slice(0, 22),
    mode: "deep",
    inputs: [{ type: "voice_text", text: clean, source: "watch_voice_primary" }],
  };
  if (state.watchOffline) {
    state.watchPendingQueue.push({ route: "/events", payload, label: clean.slice(0, 12) });
    toast("✈️ 手表离线：语音核验任务已缓存待发送");
    renderWatch();
    return;
  }
  toast("⌚ 手表独立发起语音核验…");
  const out = await api("POST", "/events", payload);
  state.selectedEventId = out.event_id;
  state.watchPage = "sentinel";
  state.phoneTab = "detail";
  await refreshEvents(out.event_id);
}

/* ==================== MAR BRAIN CONSOLE RENDERER ==================== */
function renderPipeline(activePhase, status) {
  const nodes = document.querySelectorAll("#marPipeline .pipe-node");
  const phaseRank = { prepare: 1, retrieve: 3, debate: 4, finalize: 5 };
  const rank = status === "completed" ? 6 : (phaseRank[activePhase] ?? -1);
  nodes.forEach((n, idx) => {
    n.classList.remove("active", "done");
    if (rank >= 6) n.classList.add("done");
    else if (idx < rank) n.classList.add("done");
    else if (idx === rank) n.classList.add("active");
  });
}

function renderRadarSvg(scores) {
  const dims = [
    { key: "precision", label: "精准度" },
    { key: "neutrality", label: "中立性" },
    { key: "consistency", label: "一致性" },
    { key: "readability", label: "可读性" },
    { key: "synergy", label: "跨模态协同" },
  ];
  const cx = 105, cy = 96, r = 64;
  const pts = (scaleFn) =>
    dims
      .map((d, i) => {
        const ang = -Math.PI / 2 + (i * 2 * Math.PI) / dims.length;
        const rad = r * scaleFn(d);
        return `${(cx + rad * Math.cos(ang)).toFixed(1)},${(cy + rad * Math.sin(ang)).toFixed(1)}`;
      })
      .join(" ");

  const rings = [0.33, 0.66, 1].map((s) => `<polygon points="${pts(() => s)}" fill="none" stroke="rgba(148,163,184,0.22)" stroke-width="1"/>`).join("");
  const dataPoly = `<polygon points="${pts((d) => Math.min(1, (scores[d.key] || 4.2) / 5))}" fill="rgba(56,189,248,0.26)" stroke="#38bdf8" stroke-width="2"/>`;
  const labels = dims
    .map((d, i) => {
      const ang = -Math.PI / 2 + (i * 2 * Math.PI) / dims.length;
      const lx = cx + (r + 22) * Math.cos(ang);
      const ly = cy + (r + 16) * Math.sin(ang);
      return `<text x="${lx.toFixed(1)}" y="${ly.toFixed(1)}" fill="#cbd5e1" font-size="10" text-anchor="middle">${d.label}</text>`;
    })
    .join("");

  return `<svg viewBox="0 0 210 192" style="width:100%;max-width:210px;display:block;margin:0 auto;">${rings}${dataPoly}${labels}</svg>`;
}

function renderBrain() {
  const ev = state.selectedEvent;
  const badge = document.getElementById("brainVersionBadge");
  const container = document.getElementById("brainDetailContainer");

  if (!ev) {
    badge.textContent = "等待事件";
    renderPipeline("", "");
    return;
  }

  renderPipeline(ev.phase, ev.status);
  const res = ev.result || {};
  const trace = res.mar_trace || {};
  const metrics = res.metrics || {};
  badge.textContent = `V${ev.latest_version} · ${metrics.model || ev.status}`;

  if (ev.status !== "completed" || !trace.debate_rounds) {
    container.innerHTML = `
      <div class="panel" style="text-align:center;padding:34px 20px;">
        <div style="font-size:26px;">⚙️</div>
        <div style="font-size:14.5px;font-weight:700;margin-top:8px;">MAR 元认知辩论执行中（V${ev.latest_version}）</div>
        <div style="font-size:12.5px;color:#7dd3fc;margin-top:6px;">${esc(ev.detail || "正在检索外部事实并开展正反自省辩论…")}</div>
      </div>
    `;
    return;
  }

  const vf = res.visual_forensics || {};
  const rounds = trace.debate_rounds || [];
  const radar = trace.interpretability_dimensions || {};
  const dimReasons = res.dimension_reasons || {};

  let html = `
    <!-- Domain Persona + Telemetry + Version Diff -->
    <div class="panel">
      <div class="panel-head">
        <div class="panel-title">🎭 领域专家画像（Domain-Specific Role）与跨端协同遥测</div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;">
          ${(trace.domain_tags || []).map((d) => `<span class="badge violet">${esc(d)}</span>`).join("")}
          <span class="badge info">${metrics.total_latency_ms || 0} ms</span>
          <span class="badge safe">${esc(metrics.engine_mode || res.engine)}</span>
        </div>
      </div>
      <div style="font-size:13px;font-weight:700;color:#7dd3fc;">${esc(trace.role_title || "多模态核查专家")}</div>
      <div style="font-size:12px;color:#cbd5e1;margin-top:4px;line-height:1.6;">${esc(trace.role_profile || "")}</div>
      ${res.version_diff?.has_previous ? `
        <div class="diff-banner" style="margin-top:10px;">
          <strong>🔄 跨端增量演进（V${res.version_diff.from_version} → V${res.version_diff.to_version}）：</strong>
          ${esc(res.version_diff.change_note)}
        </div>
      ` : ""}
    </div>

    <!-- Metacognitive Debate Rounds -->
    <div class="panel">
      <div class="panel-head">
        <div class="panel-title">⚔️ Believer vs Skeptic 元认知辩论剧场（Draft → Self-Critique → Refine）</div>
        <span class="badge info">共 ${rounds.length} 轮辩论</span>
      </div>
      ${rounds.map((r) => `
        <div style="margin-top:${r.round > 1 ? "14px" : "0"};padding-top:${r.round > 1 ? "12px" : "0"};border-top:${r.round > 1 ? "1px solid rgba(148,163,184,0.16)" : "none"};">
          <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:6px;margin-bottom:8px;">
            <strong style="font-size:12.5px;">Round ${r.round}</strong>
            <div style="display:flex;gap:6px;align-items:center;font-size:11px;">
              <span class="badge ${r.routing?.decision === "SEARCH" ? "info" : "violet"}">
                Routing: ${esc(r.routing?.decision || "SEARCH")} (D=${r.routing?.confidence_score ?? 0.8} / τ=${r.routing?.threshold ?? 0.55})
              </span>
              ${r.routing?.evidence_hits ? `<span class="badge safe">命中 ${r.routing.evidence_hits} 条高信度证据</span>` : ""}
            </div>
          </div>

          <div class="debate-grid">
            <div class="agent-col believer">
              <div style="font-size:12px;font-weight:800;color:#34d399;">🛡️ Believer 正方（倾向真实）</div>
              <div class="stage-step">
                <div class="stage-tag">1. Draft 初判</div>
                <div class="stage-text">${esc(r.believer?.draft)}</div>
              </div>
              <div class="stage-step">
                <div class="stage-tag" style="color:#fbbf24;">2. Self-Critique 元认知自省</div>
                <div class="stage-text">${esc(r.believer?.self_critique)}</div>
              </div>
              <div class="stage-step">
                <div class="stage-tag" style="color:#34d399;">3. Refine 证据修正</div>
                <div class="stage-text">${esc(r.believer?.refine)}</div>
              </div>
            </div>

            <div class="agent-col skeptic">
              <div style="font-size:12px;font-weight:800;color:#fb7185;">🔍 Skeptic 反方（敏锐质疑）</div>
              <div class="stage-step">
                <div class="stage-tag">1. Draft 初判</div>
                <div class="stage-text">${esc(r.skeptic?.draft)}</div>
              </div>
              <div class="stage-step">
                <div class="stage-tag" style="color:#fbbf24;">2. Self-Critique 元认知自省</div>
                <div class="stage-text">${esc(r.skeptic?.self_critique)}</div>
              </div>
              <div class="stage-step">
                <div class="stage-tag" style="color:#fb7185;">3. Refine 证据修正</div>
                <div class="stage-text">${esc(r.skeptic?.refine)}</div>
              </div>
            </div>
          </div>

          <div class="memory-box">
            <div class="mem-card"><strong style="color:#7dd3fc;">STM 短期记忆：</strong>${esc(r.stm)}</div>
            <div class="mem-card"><strong style="color:#c4b5fd;">LTM 长期记忆演化：</strong>${esc(r.ltm_snapshot)}</div>
          </div>
        </div>
      `).join("")}
    </div>

    <!-- 3-Agent Decision + Visual Forensics + Paper Fig.4 Radar -->
    <div class="panel">
      <div class="panel-head">
        <div class="panel-title">⚖️ 三维裁决归因、视觉取证与论文五维可解释性评估</div>
        <span class="badge ${VERDICT_META[res.verdict]?.cls || "caution"}">${esc(VERDICT_META[res.verdict]?.label || res.verdict)}</span>
      </div>

      <div class="forensic-grid">
        <div style="display:flex;flex-direction:column;gap:8px;font-size:12px;">
          <div class="mem-card"><strong style="color:#7dd3fc;">📝 文本真实性智能体：</strong>${esc(dimReasons.text || "—")}</div>
          <div class="mem-card"><strong style="color:#6ee7b7;">🖼️ 图像真实性智能体：</strong>${esc(dimReasons.image || "—")}</div>
          <div class="mem-card"><strong style="color:#c4b5fd;">🔗 跨模态一致性智能体：</strong>${esc(dimReasons.consistency || "—")}</div>
          ${vf.has_image ? `
            <div class="mem-card">
              <strong style="color:#fbbf24;">🔬 物理取证特征：</strong>
              pHash=<code>${esc(vf.phash)}</code> · ELA 异常度 <strong>${vf.ela?.anomaly_score}</strong>
              ${(vf.visual_flags || []).length ? `<br/>标记：${vf.visual_flags.map((f) => `<span class="badge caution" style="margin-top:4px;">${esc(f)}</span>`).join(" ")}` : ""}
            </div>
          ` : ""}
        </div>

        <div style="background:rgba(9,14,24,0.72);border:1px solid var(--border);border-radius:14px;padding:10px;text-align:center;">
          <div style="font-size:11px;font-weight:700;color:var(--text-sub);margin-bottom:2px;">解释质量五维雷达（呼应论文 Fig.4）</div>
          ${renderRadarSvg(radar)}
          <div style="font-size:10.5px;color:var(--text-dim);">
            LLM 调用 ${metrics.llm_calls || 0} 次 · Token ${metrics.total_tokens || 0} · 证据充分度 ${esc(res.evidence_sufficiency)}
          </div>
        </div>
      </div>
    </div>
  `;

  container.innerHTML = html;
}

/* ==================== GLOBAL UI EVENT BINDINGS ==================== */
function bindGlobalHandlers() {
  document.querySelectorAll(".p-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.phoneTab = btn.dataset.tab;
      renderPhone();
    });
  });

  document.querySelectorAll(".w-nav-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.watchPage = btn.dataset.wpage;
      renderWatch();
    });
  });

  document.getElementById("watchCrown").addEventListener("click", () => {
    state.watchPage = "home";
    renderWatch();
  });
  document.getElementById("watchSideBtn").addEventListener("click", () => {
    state.watchPage = "sentinel";
    renderWatch();
  });

  document.getElementById("watchOfflineToggle").addEventListener("change", (e) => {
    state.watchOffline = e.target.checked;
    toast(state.watchOffline ? "✈️ 手表已开启飞行模式：后续补证将安全缓存在本地队列" : "📶 手表网络已恢复，可一键重发待确认提交");
    renderWatch();
  });

  const voiceBtn = document.getElementById("watchQuickVoiceBtn");
  const voiceInp = document.getElementById("watchQuickVoiceInput");
  voiceBtn.addEventListener("click", () => {
    if (!voiceInp.value.trim()) return;
    submitWatchVoiceText(voiceInp.value);
    voiceInp.value = "";
  });
  voiceInp.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && voiceInp.value.trim()) {
      submitWatchVoiceText(voiceInp.value);
      voiceInp.value = "";
    }
  });

  // Config modal
  const modal = document.getElementById("configModal");
  document.getElementById("openConfigBtn").addEventListener("click", () => {
    if (state.config) {
      document.getElementById("cfgBaseUrl").value = state.config.base_url || "https://api.deepseek.com/v1";
      document.getElementById("cfgModel").value = state.config.model || "deepseek-chat";
      document.getElementById("cfgWebSearch").checked = state.config.enable_web_search !== false;
      document.getElementById("cfgApiKey").value = "";
      document.getElementById("cfgApiKey").placeholder = state.config.has_live_llm
        ? `已配置（${state.config.api_key_masked}），留空保持不变`
        : "输入 sk-... 启用 DeepSeek 实时 MAR 辩论";
    }
    document.getElementById("cfgStatusMsg").textContent = "";
    modal.classList.add("open");
  });
  document.getElementById("closeConfigBtn").addEventListener("click", () => modal.classList.remove("open"));
  modal.addEventListener("click", (e) => { if (e.target === modal) modal.classList.remove("open"); });

  async function saveCfg() {
    const rawKey = document.getElementById("cfgApiKey").value.trim();
    const patch = {
      api_key: rawKey || "__KEEP__",
      base_url: document.getElementById("cfgBaseUrl").value.trim(),
      model: document.getElementById("cfgModel").value.trim(),
      enable_web_search: document.getElementById("cfgWebSearch").checked,
      persist: document.getElementById("cfgPersist").checked,
    };
    state.config = await api("POST", "/config/mar", patch);
    renderEngineBadge();
    return state.config;
  }

  document.getElementById("saveConfigBtn").addEventListener("click", async () => {
    try {
      const cfg = await saveCfg();
      document.getElementById("cfgStatusMsg").textContent = cfg.has_live_llm
        ? `✅ 已保存并切换至实时引擎：${cfg.model}`
        : "✅ 已保存（当前为本地混合 MAR 引擎）";
      toast("MAR 引擎配置已生效，手机/手表端同步使用");
      setTimeout(() => modal.classList.remove("open"), 900);
    } catch (err) {
      document.getElementById("cfgStatusMsg").textContent = "❌ " + err.message;
    }
  });

  document.getElementById("testConfigBtn").addEventListener("click", async () => {
    document.getElementById("cfgStatusMsg").textContent = "⏳ 正在测试 DeepSeek API 连通性…";
    try {
      await saveCfg();
      const res = await api("POST", "/config/mar/test", {});
      document.getElementById("cfgStatusMsg").textContent = (res.ok ? "✅ " : "⚠️ ") + res.message;
    } catch (err) {
      document.getElementById("cfgStatusMsg").textContent = "❌ 测试失败：" + err.message;
    }
  });
}

bootstrap().catch((err) => {
  console.error(err);
  toast("初始化连接后端失败：" + err.message);
});
