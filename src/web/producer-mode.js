/**
 * Producer Mode overlay for ACE Music V1 Flash (Apple Silicon Producer Fork).
 *
 * - Keeps the UI focused on Compose -> Style DNA / Blend -> Score -> Stems -> Logic/Cook DAW Pack.
 * - Hides desktop pet, Spin radio, and video-editor clutter when Producer Mode is active.
 * - Persists producer settings via /api/producer and composes prompts via /api/style-dna/compose.
 */

const FAMILY_LABELS = {
  "the-dream": "The-Dream (Full Catalogue)",
  "stevie-wonder": "Stevie Wonder (70s Classic)",
  "rnb-70s-2000s": "70s–2000s R&B",
  "hiphop-90s-2010s": "90s–2010s Hip-Hop / Rap",
  "custom": "Custom Style DNA",
};

const CLUTTER_SELECTORS = [
  "#spin-card",
  ".spin-card",
  "[data-tab='spin']",
  "[data-tab='visuals']",
  "[data-tab='projects']",
  "#pet-widget",
  ".pet-badge",
  "#visuals-tab",
];

function injectStyles() {
  if (document.getElementById("producer-mode-css")) return;
  const style = document.createElement("style");
  style.id = "producer-mode-css";
  style.textContent = `
    body.producer-mode-active ${CLUTTER_SELECTORS.join(", body.producer-mode-active ")} {
      display: none !important;
    }
    #producer-bar {
      position: relative;
      z-index: 10;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 6px 8px;
      padding: 6px 12px;
      background: #12151c;
      border-bottom: 1px solid #262c3a;
      color: #e7ebf3;
      font: 12px/1.3 -apple-system, BlinkMacSystemFont, "SF Pro Text", sans-serif;
    }
    #producer-bar .pb-badge {
      font-weight: 700;
      letter-spacing: 0.04em;
      text-transform: uppercase;
      font-size: 10px;
      padding: 2px 7px;
      border-radius: 999px;
      background: #1f332b;
      color: #79e5b2;
      white-space: nowrap;
    }
    #producer-bar .pb-badge.offline {
      background: #232b3e;
      color: #9dc1ff;
    }
    #producer-bar .pb-badge.warming {
      background: #3a2e14;
      color: #ffd166;
    }
    #producer-bar .pb-badge.failed {
      background: #3d1c22;
      color: #ff8a98;
    }
    #producer-bar select, #producer-bar button, #producer-bar input[type="range"] {
      background: #1b202b;
      color: #e7ebf3;
      border: 1px solid #30384b;
      border-radius: 6px;
      padding: 3px 7px;
      font-size: 11.5px;
      cursor: pointer;
    }
    #producer-bar select {
      max-width: 220px;
      text-overflow: ellipsis;
    }
    #producer-bar button.primary {
      background: #2a5bd7;
      border-color: #3d6ee8;
      color: #fff;
      font-weight: 600;
    }
    #producer-bar label {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      color: #b7c0d1;
      white-space: nowrap;
    }
    #producer-bar .pb-status {
      margin-left: auto;
      color: #8f9bb0;
      font-size: 11.5px;
    }
  `;
  document.head.appendChild(style);
}

function getAuthHeaders() {
  const token = window.localStorage.getItem("acemusic_api_token") || "";
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function apiJson(url, opts = {}) {
  const resp = await fetch(url, {
    ...opts,
    headers: {
      "Content-Type": "application/json",
      ...getAuthHeaders(),
      ...(opts.headers || {}),
    },
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) throw new Error(data.error || `HTTP ${resp.status}`);
  return data;
}

function groupOptions(selectEl, presets, allowEmptyLabel) {
  selectEl.innerHTML = "";
  if (allowEmptyLabel) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = allowEmptyLabel;
    selectEl.appendChild(opt);
  }
  const byFamily = new Map();
  for (const p of presets) {
    const fam = p.family || "custom";
    if (!byFamily.has(fam)) byFamily.set(fam, []);
    byFamily.get(fam).push(p);
  }
  for (const [fam, items] of byFamily.entries()) {
    const group = document.createElement("optgroup");
    group.label = FAMILY_LABELS[fam] || fam;
    for (const item of items) {
      const opt = document.createElement("option");
      opt.value = item.id;
      opt.textContent = `${item.name} (${item.default_bpm} BPM)`;
      group.appendChild(opt);
    }
    selectEl.appendChild(group);
  }
}

function activeSongId() {
  const fromDownload = document.getElementById("download")?.dataset?.session;
  if (fromDownload) return fromDownload;
  const fromQuery = new URLSearchParams(window.location.search).get("session");
  if (fromQuery) return fromQuery;
  const hash = window.location.hash || "";
  const m = hash.match(/([0-9a-f]{8,32})/i);
  if (m) return m[1];
  const selected = document.querySelector("[aria-current='true'][data-session], [data-song-id].active, [data-session-id].active, [data-id].selected");
  return selected?.dataset?.session || selected?.dataset?.songId || selected?.dataset?.sessionId || selected?.dataset?.id || null;
}

async function initProducerMode() {
  injectStyles();
  let config = { producer_mode: true, offline: true, default_mastering: "streaming", default_tag: false };
  let presets = [];
  try {
    const [cfg, dna] = await Promise.all([apiJson("/api/producer"), apiJson("/api/style-dna")]);
    config = { ...config, ...cfg };
    presets = dna.presets || [];
  } catch {
    return;
  }

  document.body.classList.toggle("producer-mode-active", !!config.producer_mode);

  const bar = document.createElement("div");
  bar.id = "producer-bar";
  bar.innerHTML = `
    <span class="pb-badge">Producer Fork</span>
    <span class="pb-badge offline" id="pb-offline-badge">${config.offline ? "Offline · Local" : "Online Allowed"}</span>
    <span class="pb-badge warming" id="pb-model-badge" title="Generate unlocks once startup warmup completes">Model: Checking…</span>
    <label><input type="checkbox" id="pb-mode" ${config.producer_mode ? "checked" : ""}> Producer UI</label>
    <select id="pb-primary" title="Primary Style DNA"></select>
    <select id="pb-blend" title="Optional Secondary Style Blend"></select>
    <label title="Secondary blend weight">Blend <input type="range" id="pb-weight" min="0.15" max="0.85" step="0.05" value="0.35" style="width:56px"></label>
    <label title="Purely instrumental (no vocals; sets [Instrumental] in lyrics)"><input type="checkbox" id="pb-instrumental"> Instrumental</label>
    <button type="button" id="pb-apply" class="primary">Apply Style DNA</button>
    <label title="Mastering profile">Master
      <select id="pb-mastering">
        <option value="raw">Raw -6 dBFS (24-bit)</option>
        <option value="raw32">Raw -6 dBFS (32-bit float)</option>
        <option value="streaming">Streaming (-14 LUFS)</option>
        <option value="default">Default (-16 LUFS)</option>
        <option value="loud">Loud (-9 LUFS)</option>
      </select>
    </label>
    <label title="Opt-in ID3/Vorbis/Cover tagging"><input type="checkbox" id="pb-tag" ${config.default_tag ? "checked" : ""}> Tag</label>
    <button type="button" id="pb-daw-pack" title="Export Logic Pro & Cook DAW Pack for current song">Export DAW Pack</button>
    <button type="button" id="pb-loops" title="Cut 4 & 8-bar loops for current song">Cut 4/8 Loops</button>
    <span class="pb-status" id="pb-status"></span>
  `;
  document.body.prepend(bar);

  const primaryEl = bar.querySelector("#pb-primary");
  const blendEl = bar.querySelector("#pb-blend");
  const weightEl = bar.querySelector("#pb-weight");
  const instrumentalEl = bar.querySelector("#pb-instrumental");
  const masteringEl = bar.querySelector("#pb-mastering");
  const tagEl = bar.querySelector("#pb-tag");
  const modeEl = bar.querySelector("#pb-mode");
  const modelBadgeEl = bar.querySelector("#pb-model-badge");
  const statusEl = bar.querySelector("#pb-status");

  groupOptions(primaryEl, presets, "Style DNA preset…");
  groupOptions(blendEl, presets, "+ Blend (optional)");
  masteringEl.value = config.default_mastering || "streaming";

  const setStatus = (msg) => {
    statusEl.textContent = msg;
  };

  async function pollReadiness() {
    try {
      const info = await apiJson("/api/info");
      const r = info.readiness || "ready";
      modelBadgeEl.classList.remove("warming", "failed");
      if (r === "ready") {
        modelBadgeEl.textContent = "Model: Ready";
        return;
      }
      if (r === "failed") {
        modelBadgeEl.classList.add("failed");
        modelBadgeEl.textContent = "Model: Failed";
        if (info.failure?.cause) setStatus(info.failure.cause);
        return;
      }
      modelBadgeEl.classList.add("warming");
      modelBadgeEl.textContent = `Model: ${r === "warming" ? "Warming up…" : r}`;
    } catch {
      modelBadgeEl.classList.add("warming");
      modelBadgeEl.textContent = "Model: Connecting…";
    }
    setTimeout(pollReadiness, 2500);
  }
  pollReadiness();

  const syncInstrumentalFields = (isInstrumental) => {
    const ideaSwitch = document.getElementById("idea-instrumental");
    if (ideaSwitch && ideaSwitch.checked !== isInstrumental) {
      ideaSwitch.checked = isInstrumental;
      ideaSwitch.dispatchEvent(new Event("change", { bubbles: true }));
    }
    const lyricsInput = document.querySelector("#lyrics, textarea[name='lyrics']");
    if (lyricsInput) {
      if (isInstrumental) {
        lyricsInput.value = "[Instrumental]";
      } else if (lyricsInput.value.trim() === "[Instrumental]") {
        lyricsInput.value = "";
      }
      lyricsInput.dispatchEvent(new Event("input", { bubbles: true }));
    }
  };

  instrumentalEl.addEventListener("change", () => {
    syncInstrumentalFields(instrumentalEl.checked);
    setStatus(instrumentalEl.checked ? "Instrumental mode on ([Instrumental])" : "Vocals allowed");
  });

  modeEl.addEventListener("change", async () => {
    const enabled = modeEl.checked;
    document.body.classList.toggle("producer-mode-active", enabled);
    try {
      await apiJson("/api/producer", { method: "POST", body: JSON.stringify({ producer_mode: enabled }) });
      setStatus(enabled ? "Producer Mode on" : "Full UI restored");
    } catch (e) {
      setStatus(e.message);
    }
  });

  masteringEl.addEventListener("change", () => {
    apiJson("/api/producer", {
      method: "POST",
      body: JSON.stringify({ default_mastering: masteringEl.value }),
    }).catch(() => {});
  });

  tagEl.addEventListener("change", () => {
    apiJson("/api/producer", {
      method: "POST",
      body: JSON.stringify({ default_tag: tagEl.checked }),
    }).catch(() => {});
  });

  bar.querySelector("#pb-apply").addEventListener("click", async () => {
    if (!primaryEl.value) {
      setStatus("Choose a primary Style DNA preset first");
      return;
    }
    const blends = blendEl.value ? [{ id: blendEl.value, weight: parseFloat(weightEl.value) }] : [];
    const instrumental = instrumentalEl.checked;
    try {
      const composed = await apiJson("/api/style-dna/compose", {
        method: "POST",
        body: JSON.stringify({ primary: primaryEl.value, blends, instrumental, raw_caption: true }),
      });
      const captionInput = document.querySelector("#caption, textarea[name='caption'], textarea[data-field='caption']");
      if (captionInput) {
        captionInput.value = composed.caption;
        captionInput.dispatchEvent(new Event("input", { bubbles: true }));
      }
      if (instrumental) syncInstrumentalFields(true);
      setStatus(
        `Loaded ${primaryEl.value}${blendEl.value ? ` + ${blendEl.value}` : ""} (${composed.bpm} BPM · ${instrumental ? "instrumental" : "vocals"} · raw caption)`
      );
    } catch (e) {
      setStatus(e.message);
    }
  });

  bar.querySelector("#pb-daw-pack").addEventListener("click", async () => {
    const id = activeSongId();
    if (!id) {
      setStatus("Open a finished song first to export its Logic/Cook DAW Pack");
      return;
    }
    setStatus("Exporting DAW Pack…");
    try {
      const manifest = await apiJson(`/api/sessions/${id}/daw-pack`, {
        method: "POST",
        body: JSON.stringify({
          mastering: masteringEl.value,
          float32: masteringEl.value === "raw32",
          loop_bars: [4, 8],
          tag: tagEl.checked,
        }),
      });
      setStatus(`Saved DAW Pack: ${manifest.folder}`);
    } catch (e) {
      setStatus(e.message);
    }
  });

  bar.querySelector("#pb-loops").addEventListener("click", async () => {
    const id = activeSongId();
    if (!id) {
      setStatus("Open a finished song first to cut 4/8-bar loops");
      return;
    }
    setStatus("Cutting 4 & 8-bar loops…");
    try {
      const res = await apiJson(`/api/sessions/${id}/loops`, {
        method: "POST",
        body: JSON.stringify({ bars: [4, 8], stems: true, mastering: "raw" }),
      });
      setStatus(`Cut ${(res.loops || []).length} loop sets`);
    } catch (e) {
      setStatus(e.message);
    }
  });
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", initProducerMode);
} else {
  initProducerMode();
}
