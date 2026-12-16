/* PIP's phone page (ADR-043): pair with a one-time code, record a meeting (Web Audio -> PCM16 16 kHz over the
   /ws/record WebSocket), send a recorded file, see recent meetings. The key lives in this browser only. */
"use strict";

const $ = (id) => document.getElementById(id);
const KEY = "pip_key", APPNAME = "pip_app", BASES = "pip_bases", BASE = "pip_base", MODE = "pip_mode";
let key = localStorage.getItem(KEY) || "";
/* Save as a meeting (streamed live over /ws/record, transcribed with speakers) or a voice note (recorded here, sent
   as one WAV file to /notes/import when it stops: tidied and summarised into a page in Notes). */
let mode = localStorage.getItem(MODE) === "note" ? "note" : "meeting";
const NOTE_MAX_S = 30 * 60;  // a voice note is short; WAV in the phone's memory, ~100 MB at 48 kHz
// Ask the browser not to clear this page's storage (the key) when it tidies up. Safari may still ask again.
navigator.storage?.persist?.().catch(() => {});
/* Where the PC answers. Home routers can hand the PC a new IP after a restart; the page then reaches it by its .local
   name (or another address it had), saved when this phone paired. "" = the address this page was opened from. */
let base = localStorage.getItem(BASE) || "";
function bases() {
  try { return JSON.parse(localStorage.getItem(BASES) || "[]"); } catch { return []; }
}
async function findPc() {
  for (const b of ["", ...bases()]) {
    if (b === base) continue;
    try {
      const r = await fetch(b + "/api/v1/health", { cache: "no-store", signal: AbortSignal.timeout(2500) });
      if (r.ok) { base = b; localStorage.setItem(BASE, b); return true; }
    } catch { /* not there */ }
  }
  return false;
}
async function call(path, opts) {
  try {
    return await fetch(base + path, opts);
  } catch (e) {  // the PC moved: look for it under its other addresses, then try once more
    if (await findPc()) return fetch(base + path, opts);
    throw new Error("Can't reach your PC. Is it on, with PIP running, on the same Wi-Fi?");
  }
}

function show(id, on) { $(id).classList.toggle("hidden", !on); }
function say(id, text, cls) { const el = $(id); el.textContent = text; el.className = "status" + (cls ? " " + cls : ""); }
function homeScreen() { return navigator.standalone === true || matchMedia("(display-mode: standalone)").matches; }
function deviceName() {  // the Home Screen app is its own connection: say so, so the list in PIP tells them apart
  const ua = navigator.userAgent, where = homeScreen() ? " (Home Screen)" : " (browser)";
  if (/iPhone/.test(ua)) return "iPhone" + where;
  if (/iPad/.test(ua)) return "iPad" + where;
  const m = ua.match(/Android [\d.]+; ([^;)]+)/);
  return (m ? m[1].trim().slice(0, 28) : "Phone") + where;
}
async function api(path, opts = {}) {
  const r = await call("/api/v1" + path, { ...opts, headers: { ...(opts.headers || {}), Authorization: "Bearer " + key } });
  if (r.status === 401) { forget(); throw new Error("This phone was disconnected in PIP. Connect it again."); }
  const body = r.headers.get("content-type")?.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error(body?.detail || "PIP said " + r.status);
  return body;
}
function forget() { [KEY, APPNAME, BASES, BASE].forEach((k) => localStorage.removeItem(k)); key = ""; base = ""; render(); }

// ---- pairing ------------------------------------------------------------------------------------------------
async function pair(code) {
  say("pairStatus", "Connecting…");
  try {
    const r = await fetch("/api/v1/pair", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code, name: deviceName() }) });
    const body = await r.json();
    if (!r.ok) throw new Error(body.detail || "That didn't work");
    key = body.key;
    localStorage.setItem(KEY, key);
    localStorage.setItem(BASES, JSON.stringify(body.addresses?.urls ?? []));
    localStorage.setItem(APPNAME, body.app.name);
    history.replaceState(null, "", location.pathname);
    render();
  } catch (e) { say("pairStatus", e.message, "err"); }
}
$("pairBtn").onclick = () => pair($("code").value.trim());
$("forget").onclick = forget;

async function findPcIfNeeded() {
  try {
    const r = await fetch(base + "/api/v1/health", { cache: "no-store", signal: AbortSignal.timeout(2500) });
    if (r.ok) return true;
  } catch { /* moved */ }
  return findPc();
}

// ---- recording ----------------------------------------------------------------------------------------------
const WORKLET = `class Tap extends AudioWorkletProcessor {
  constructor() { super(); this.buf = []; this.n = 0; }
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (ch) { this.buf.push(new Float32Array(ch)); this.n += ch.length; }
    if (this.n >= sampleRate / 10) {           // every ~100 ms
      const out = new Int16Array(this.n); let o = 0, sq = 0;
      for (const b of this.buf) for (let i = 0; i < b.length; i++) { const v = Math.max(-1, Math.min(1, b[i])); sq += v * v; out[o++] = v * 32767; }
      this.port.postMessage({ pcm: out.buffer, rms: Math.sqrt(sq / this.n) }, [out.buffer]);
      this.buf = []; this.n = 0;
    }
    return true;
  }
}
registerProcessor("pip-tap", Tap);`;

const rec = { ctx: null, stream: null, ws: null, mid: null, rate: 16000, paused: false, seconds: 0, queue: [],
              timer: null, wake: null, stopping: false, note: false, pcm: [] };

function wav(chunks, rate) {  // PCM16 mono chunks -> a WAV file
  const n = chunks.reduce((a, c) => a + c.byteLength, 0);
  const h = new DataView(new ArrayBuffer(44));
  const s = (o, t) => { for (let i = 0; i < t.length; i++) h.setUint8(o + i, t.charCodeAt(i)); };
  s(0, "RIFF"); h.setUint32(4, 36 + n, true); s(8, "WAVE"); s(12, "fmt "); h.setUint32(16, 16, true);
  h.setUint16(20, 1, true); h.setUint16(22, 1, true); h.setUint32(24, rate, true); h.setUint32(28, rate * 2, true);
  h.setUint16(32, 2, true); h.setUint16(34, 16, true); s(36, "data"); h.setUint32(40, n, true);
  return new Blob([h.buffer, ...chunks], { type: "audio/wav" });
}

function fmt(s) { s = Math.floor(s); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), x = s % 60;
  return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(x).padStart(2, "0"); }

function connect(resume) {
  return new Promise((resolve, reject) => {
    const host = base ? new URL(base).host : location.host;
    const ws = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + host + "/ws/record?key=" + encodeURIComponent(key));
    ws.binaryType = "arraybuffer";
    ws.onopen = () => ws.send(JSON.stringify(resume
      ? { type: "resume_meeting", meeting_id: rec.mid }
      : { type: "start", title: $("title").value.trim(), format: "pcm16", rate: rec.rate }));
    ws.onmessage = (ev) => {
      const m = JSON.parse(ev.data);
      if (m.type === "started" || m.type === "resumed") { rec.mid = m.meeting_id; rec.ws = ws; flush(); resolve(); }
      else if (m.type === "stopped") { finished(); }
      else if (m.type === "error") { say("recStatus", m.detail, "err"); if (!rec.ws) reject(new Error(m.detail)); }
    };
    ws.onclose = (ev) => {
      if (rec.ws === ws) rec.ws = null;
      if (ev.code === 4401) { forget(); return; }
      if (rec.ctx && !rec.stopping) { say("recStatus", "Connection lost — still recording, reconnecting…", "err"); setTimeout(retry, 2000); }
      reject(new Error("couldn't reach PIP"));
    };
  });
}
async function retry() {
  if (!rec.ctx || rec.ws || rec.stopping) return;
  try { await connect(true); say("recStatus", "Back online — recording.", "ok"); } catch { setTimeout(retry, 3000); }
}
function flush() {
  while (rec.ws && rec.ws.readyState === 1 && rec.queue.length) rec.ws.send(rec.queue.shift());
}

async function start() {
  if (!(await findPcIfNeeded())) { say("recStatus", "Can't reach your PC. Is it on, with PIP running, on the same Wi-Fi?", "err"); return; }
  if (!window.isSecureContext || !navigator.mediaDevices) { show("tls", true); return; }
  $("recBtn").disabled = true;
  try {
    rec.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: true, autoGainControl: true, channelCount: 1 } });
  } catch (e) {
    $("recBtn").disabled = false;
    say("recStatus", "No microphone: " + (e.name === "NotAllowedError" ? "allow it for this page in your browser settings." : e.message), "err");
    if (e.name === "NotAllowedError" || e.name === "SecurityError") show("tls", !window.isSecureContext);
    return;
  }
  try { rec.ctx = new AudioContext({ sampleRate: 16000 }); } catch { rec.ctx = new AudioContext(); }
  rec.rate = rec.ctx.sampleRate;
  await rec.ctx.audioWorklet.addModule(URL.createObjectURL(new Blob([WORKLET], { type: "text/javascript" })));
  const node = new AudioWorkletNode(rec.ctx, "pip-tap");
  rec.ctx.createMediaStreamSource(rec.stream).connect(node);
  node.port.onmessage = (ev) => {
    $("level").style.width = Math.min(100, ev.data.rms * 400) + "%";
    if (rec.paused || rec.stopping) return;
    rec.seconds += ev.data.pcm.byteLength / 2 / rec.rate;
    if (rec.note) {
      rec.pcm.push(ev.data.pcm);
      if (rec.seconds >= NOTE_MAX_S) { say("recStatus", "30 minutes reached: sending the note.", "ok"); stop(); }
      return;
    }
    rec.queue.push(ev.data.pcm);
    if (rec.queue.length > 6000) rec.queue.shift();  // offline > 10 min: keep the newest audio
    flush();
  };
  rec.paused = false; rec.seconds = 0; rec.queue = []; rec.pcm = []; rec.stopping = false; rec.note = mode === "note";
  if (!rec.note) {
    try { await connect(false); } catch (e) { cleanup(); say("recStatus", "Couldn't reach PIP: " + e.message, "err"); $("recBtn").disabled = false; return; }
  }
  try { rec.wake = await navigator.wakeLock?.request("screen"); } catch { /* not offered: the user keeps the screen on */ }
  rec.timer = setInterval(() => { $("timer").textContent = fmt(rec.seconds); }, 250);
  show("recBtn", false); show("recCtl", true);
  say("recStatus", rec.note ? "Recording a voice note. Keep this page open." : "Recording. Keep this page open with the screen on.", "ok");
  lockMode(true);
}
function togglePause() {
  rec.paused = !rec.paused;
  if (!rec.note) rec.ws?.send(JSON.stringify({ type: rec.paused ? "pause" : "resume" }));
  $("pauseBtn").textContent = rec.paused ? "Resume" : "Pause";
  say("recStatus", rec.paused ? "Paused — nothing is recorded." : "Recording.", rec.paused ? "" : "ok");
}
function cleanup() {
  clearInterval(rec.timer);
  rec.stream?.getTracks().forEach((t) => t.stop());
  rec.ctx?.close();
  rec.wake?.release?.();
  rec.ctx = rec.stream = rec.wake = null;
  $("level").style.width = "0";
}
async function stop() {
  if (rec.stopping) return;
  rec.stopping = true;
  $("stopBtn").disabled = true;
  if (rec.note) {
    const blob = wav(rec.pcm, rec.rate), title = $("title").value.trim();
    rec.pcm = [];
    cleanup();
    show("recBtn", true); show("recCtl", false); lockMode(false);
    $("recBtn").disabled = false; $("stopBtn").disabled = false; $("pauseBtn").textContent = "Pause";
    sendNote(blob, (title || "Voice note") + ".wav", "recStatus");
    return;
  }
  say("recStatus", "Sending the last seconds…");
  const t0 = Date.now();
  while (rec.queue.length && Date.now() - t0 < 15000) { if (!rec.ws) await retry(); flush(); await new Promise((r) => setTimeout(r, 200)); }
  cleanup();
  if (rec.ws) rec.ws.send(JSON.stringify({ type: "stop" }));
  else finished();
}
function finished() {
  rec.ws?.close(); rec.ws = null;
  show("recBtn", true); show("recCtl", false);
  $("recBtn").disabled = false; $("stopBtn").disabled = false; $("pauseBtn").textContent = "Pause";
  say("recStatus", "Sent ✓ PIP is transcribing it on your PC.", "ok");
  lockMode(false);
  loadRecent();
}
$("recBtn").onclick = start;
$("pauseBtn").onclick = togglePause;
$("stopBtn").onclick = stop;
window.addEventListener("beforeunload", (e) => { if (rec.ctx || unsent) { e.preventDefault(); e.returnValue = ""; } });

// ---- sending a file -----------------------------------------------------------------------------------------
function post(url, body, statusId, onDone, onFail = () => {}) {  // XHR for upload progress (file card's bar)
  show("upProg", true);
  const x = new XMLHttpRequest();
  x.open("POST", base + url);
  x.setRequestHeader("Authorization", "Bearer " + key);
  x.upload.onprogress = (e) => { if (e.lengthComputable) $("upProg").value = e.loaded / e.total; };
  x.onload = () => {
    show("upProg", false);
    if (x.status === 401) { forget(); return; }
    if (x.status < 300) { onDone(); return; }
    let d = ""; try { d = JSON.parse(x.responseText).detail; } catch { d = x.statusText; }
    say(statusId, d || "PIP said " + x.status, "err");
    onFail();
  };
  x.onerror = () => {  // connection lost (mobile data, Tailscale off, PC asleep): nothing arrived on the PC
    show("upProg", false); say(statusId, "Couldn't reach PIP. Is the PC on, with Tailscale or the same Wi-Fi?", "err"); onFail();
  };
  x.send(body);
}

/* A voice note recorded here exists only in this page until PIP has it. If sending fails it stays here: send it
   again, or save it to the phone (Files) and send it later. */
let unsent = null;  // { blob, name, url }
function keepUnsent(blob, name) {
  if (unsent?.url) URL.revokeObjectURL(unsent.url);
  unsent = { blob, name, url: URL.createObjectURL(blob) };
  $("saveNote").href = unsent.url; $("saveNote").download = name;
  show("noteRetry", true);
}
function clearUnsent() {
  if (unsent?.url) URL.revokeObjectURL(unsent.url);
  unsent = null; show("noteRetry", false);
}
$("retryNote").onclick = () => { if (unsent) sendNote(unsent.blob, unsent.name, "recStatus", true); };
function upload(file) {
  if (mode === "note") { sendNote(file, file.name, "upStatus"); return; }
  say("upStatus", "Sending " + file.name + "…");
  const title = file.name.replace(/\.[^.]+$/, "");
  post("/api/v1/meetings/import?filename=" + encodeURIComponent(file.name) + "&title=" + encodeURIComponent(title), file,
       "upStatus", () => { say("upStatus", "Sent ✓ PIP is transcribing it.", "ok"); loadRecent(); });
}
function sendNote(blob, name, statusId, recorded = statusId === "recStatus") {
  say(statusId, "Sending the voice note…");
  if (recorded) show("noteRetry", false);
  post("/api/v1/notes/import?filename=" + encodeURIComponent(name), blob, statusId,
       () => { if (recorded) clearUnsent(); watchNote(statusId); },
       () => { if (recorded) keepUnsent(blob, name); });
}
async function watchNote(statusId) {  // the PC transcribes, tidies and saves it; follow along for up to 15 minutes
  const t0 = Date.now();
  while (Date.now() - t0 < 15 * 60 * 1000) {
    let st;
    try { st = await api("/notes/record"); } catch { say(statusId, "Sent ✓ PIP is making the note on your PC.", "ok"); return; }
    if (st.state === "saved") { say(statusId, "Saved ✓ in Notes" + (st.title ? ": " + st.title : "") + ".", "ok"); return; }
    if (st.state === "empty") { say(statusId, "PIP heard no words in that recording.", "err"); return; }
    if (st.state === "failed") { say(statusId, "PIP couldn't make the note: " + (st.error || "unknown error"), "err"); return; }
    const pct = st.progress ? " " + Math.round(st.progress * 100) + "%" : "";
    say(statusId, (st.state === "tidying" ? "Tidying the note…" : "Transcribing on your PC…" + pct));
    await new Promise((r) => setTimeout(r, 2000));
  }
  say(statusId, "Sent ✓ PIP is still making the note; it will appear in Notes.", "ok");
}
$("file").onchange = (e) => { const f = e.target.files[0]; e.target.value = ""; if (f) upload(f); };

// ---- meeting or voice note ----------------------------------------------------------------------------------
function lockMode(on) { $("asMeeting").disabled = on; $("asNote").disabled = on; }
function setMode(m) {
  mode = m; localStorage.setItem(MODE, m);
  $("asMeeting").setAttribute("aria-pressed", String(m === "meeting"));
  $("asNote").setAttribute("aria-pressed", String(m === "note"));
  $("recHead").textContent = m === "note" ? "Record a voice note" : "Record a meeting";
  $("title").placeholder = m === "note" ? "Name the note (optional)" : "What is it? (optional)";
  $("recStatus").textContent = m === "note" ? "Speak your thought; Stop sends it to Notes on your PC."
                                            : "Keep this page open with the screen on while you record.";
  $("recStatus").className = "status";
  $("upHint").textContent = m === "note" ? "Recorded with Voice Memos or another app? Send the file to PIP as a note."
                                         : "Recorded with Voice Memos, Recorder or another app? Send the file to PIP.";
}
document.querySelectorAll("button.copy").forEach((b) => {  // exact values for the Shortcut, nothing extra
  b.onclick = async () => {
    const text = (b.dataset.text ?? $(b.dataset.copy).textContent).trim();
    try { await navigator.clipboard.writeText(text); b.textContent = "Copied"; }
    catch { b.textContent = "Copy failed"; }
    setTimeout(() => { b.textContent = "Copy"; }, 1500);
  };
});
$("asMeeting").onclick = () => setMode("meeting");
$("asNote").onclick = () => setMode("note");

async function sharedFile() {  // Android share sheet -> sw.js parked the file in a cache
  if (!new URLSearchParams(location.search).has("shared") || !("caches" in window)) return;
  const cache = await caches.open("pip-share");
  const res = await cache.match("/phone/shared-file");
  if (!res) return;
  const name = res.headers.get("x-name") || "shared.m4a";
  await cache.delete("/phone/shared-file");
  history.replaceState(null, "", location.pathname);
  upload(new File([await res.blob()], name, { type: res.headers.get("content-type") || "" }));
}

// ---- recent meetings ----------------------------------------------------------------------------------------
const STATUS = { RECORDING: "recording", QUEUED: "waiting", TRANSCRIBING: "transcribing", READY: "ready", FAILED: "failed" };
async function loadRecent() {
  try {
    const data = await api("/meetings");
    const items = data.meetings.filter((m) => !m.archived).slice(0, 6);
    $("recent").replaceChildren(...(items.length ? items.map((m) => {
      const p = document.createElement("p");
      const b = document.createElement("b"); b.textContent = m.title;
      const s = document.createElement("span"); s.className = "muted";
      s.textContent = " · " + fmt(m.duration_s || 0) + " · " + (m.summary_status === "READY" ? "summarised" : STATUS[m.status] || m.status);
      p.append(b, s); return p;
    }) : [Object.assign(document.createElement("p"), { className: "muted", textContent: "No meetings yet." })]));
  } catch (e) { $("recent").textContent = e.message; }
}

// ---- start ----------------------------------------------------------------------------------------------------
function render() {
  const paired = !!key;
  show("pairing", !paired); show("app", paired);
  show("homeNote", !paired && homeScreen());
  if (paired) {
    $("who").textContent = "Connected as " + (localStorage.getItem(APPNAME) || "this phone") + ". Record here; your PC transcribes and summarises.";
    $("scUrl").textContent = location.origin + "/api/v1/meetings/import?filename=memo.m4a";
    $("scNoteUrl").textContent = location.origin + "/api/v1/notes/import?filename=note.m4a";
    setMode(mode);
    $("scKey").textContent = "Bearer " + key;
    $("pcAddr").textContent = "Your PC: " + location.host;
    loadRecent();
    sharedFile();
  }
}
if ("serviceWorker" in navigator && window.isSecureContext) navigator.serviceWorker.register("sw.js").catch(() => {});
const m = location.hash.match(/pair=([A-Za-z0-9-]+)/);
if (m && !key) { $("code").value = m[1]; render(); pair(m[1]); } else render();
