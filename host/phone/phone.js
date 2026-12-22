/* Pipsphere's phone page (ADR-043): pair with a one-time code, record a meeting (Web Audio -> PCM16 16 kHz over the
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
    throw new Error("Can't reach your computer. Is it on, with Pipsphere running, on the same Wi-Fi?");
  }
}

function show(id, on) { $(id).classList.toggle("hidden", !on); }
function say(id, text, cls) { const el = $(id); el.textContent = text; el.className = "status" + (cls ? " " + cls : ""); }
function homeScreen() { return navigator.standalone === true || matchMedia("(display-mode: standalone)").matches; }
function deviceName() {  // the Home Screen app is its own connection: say so, so the list in Pipsphere tells them apart
  const ua = navigator.userAgent, where = homeScreen() ? " (Home Screen)" : " (browser)";
  if (/iPhone/.test(ua)) return "iPhone" + where;
  if (/iPad/.test(ua)) return "iPad" + where;
  const m = ua.match(/Android [\d.]+; ([^;)]+)/);
  return (m ? m[1].trim().slice(0, 28) : "Phone") + where;
}
async function api(path, opts = {}) {
  const r = await call("/api/v1" + path, { ...opts, headers: { ...(opts.headers || {}), Authorization: "Bearer " + key } });
  if (r.status === 401) { forget(); throw new Error("This phone was disconnected in Pipsphere. Connect it again."); }
  const body = r.headers.get("content-type")?.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error(body?.detail || "Pipsphere said " + r.status);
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
      reject(new Error("couldn't reach Pipsphere"));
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
  if (!(await findPcIfNeeded())) { say("recStatus", "Can't reach your computer. Is it on, with Pipsphere running, on the same Wi-Fi?", "err"); return; }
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
  const node = rec.node = new AudioWorkletNode(rec.ctx, "pip-tap");
  plugMic(rec.stream);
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
    try { await connect(false); } catch (e) { cleanup(); say("recStatus", "Couldn't reach Pipsphere: " + e.message, "err"); $("recBtn").disabled = false; return; }
  }
  rec.lostAt = null;
  await keepAwake();
  rec.timer = setInterval(() => { $("timer").textContent = fmt(rec.seconds); }, 250);
  show("recBtn", false); show("recCtl", true);
  say("recStatus", rec.note ? "Recording a voice note. Keep this page open; locking the phone pauses it." : "Recording. Keep this page open with the screen on; locking the phone pauses it.", "ok");
  lockMode(true);
}
// iPhone (and most phones) stop a web page's microphone when the screen locks or the page is left, and drop the
// "keep the screen on" request. Note when that happened, and when the page is back pick the microphone up again.
async function keepAwake() {
  try { rec.wake = await navigator.wakeLock?.request("screen"); } catch { /* not offered: the user keeps the screen on */ }
}
function plugMic(stream) {
  rec.ctx.createMediaStreamSource(stream).connect(rec.node);
  stream.getAudioTracks().forEach((t) => { t.onended = () => micLost(); });
}
function micLost() {
  if (!rec.ctx || rec.stopping || rec.lostAt !== null) return;
  rec.lostAt = rec.seconds;
}
async function micBack() {
  if (!rec.ctx || rec.stopping) return;
  await keepAwake();
  const live = rec.stream?.getAudioTracks().some((t) => t.readyState === "live" && !t.muted);
  if (rec.lostAt === null && live && rec.ctx.state === "running") return;
  const at = fmt(rec.lostAt ?? rec.seconds);
  try {
    if (!live) {
      rec.stream?.getTracks().forEach((t) => t.stop());
      rec.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: true, autoGainControl: true, channelCount: 1 } });
      plugMic(rec.stream);
    }
    if (rec.ctx.state !== "running") await rec.ctx.resume();
    rec.lostAt = null;
    say("recStatus", `The phone locked at ${at}: nothing was recorded while it was locked. Recording again — keep the screen on.`, "err");
  } catch {
    say("recStatus", `The phone locked at ${at} and the microphone didn't come back. Press Stop to keep what was recorded.`, "err");
  }
}
document.addEventListener("visibilitychange", () => { if (document.hidden) micLost(); else micBack(); });
window.addEventListener("pageshow", () => micBack());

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
  rec.ctx = rec.stream = rec.wake = rec.node = rec.lostAt = null;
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
  say("recStatus", "Sent ✓ Pipsphere is transcribing it on your computer.", "ok");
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
    say(statusId, d || "Pipsphere said " + x.status, "err");
    onFail();
  };
  x.onerror = () => {  // connection lost (mobile data, Tailscale off, PC asleep): nothing arrived on the PC
    show("upProg", false); say(statusId, "Couldn't reach Pipsphere. Is the computer on, with Tailscale or the same Wi-Fi?", "err"); onFail();
  };
  x.send(body);
}

/* A voice note recorded here exists only in this page until Pipsphere has it. If sending fails it stays here: send it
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
       "upStatus", () => { say("upStatus", "Sent ✓ Pipsphere is transcribing it.", "ok"); loadRecent(); });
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
    try { st = await api("/notes/record"); } catch { say(statusId, "Sent ✓ Pipsphere is making the note on your computer.", "ok"); return; }
    if (st.state === "saved") { say(statusId, "Saved ✓ in Notes" + (st.title ? ": " + st.title : "") + ".", "ok"); loadNotes(); return; }
    if (st.state === "empty") { say(statusId, "Pipsphere heard no words in that recording.", "err"); return; }
    if (st.state === "failed") { say(statusId, "Pipsphere couldn't make the note: " + (st.error || "unknown error"), "err"); return; }
    const pct = st.progress ? " " + Math.round(st.progress * 100) + "%" : "";
    say(statusId, (st.state === "tidying" ? "Tidying the note…" : "Transcribing on your computer…" + pct));
    await new Promise((r) => setTimeout(r, 2000));
  }
  say(statusId, "Sent ✓ Pipsphere is still making the note; it will appear in Notes.", "ok");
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
  $("recStatus").textContent = m === "note" ? "Speak your thought; Stop sends it to Notes on your computer."
                                            : "Keep this page open with the screen on while you record.";
  $("recStatus").className = "status";
  $("upHint").textContent = m === "note" ? "Recorded with Voice Memos or another app? Send the file to Pipsphere as a note."
                                         : "Recorded with Voice Memos, Recorder or another app? Send the file to Pipsphere.";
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

// ---- recent meetings and notes: the last five of each, tap one to read it -------------------------------------
const STATUS = { RECORDING: "recording", QUEUED: "waiting", TRANSCRIBING: "transcribing", READY: "ready", FAILED: "failed" };
const el = (tag, cls, text) => Object.assign(document.createElement(tag), cls ? { className: cls } : {}, text != null ? { textContent: text } : {});
const when = (iso) => { const d = new Date(iso); return isNaN(d) ? "" : d.toLocaleDateString([], { day: "numeric", month: "short" }) + " " + d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }); };
// one row that opens in place; its text is fetched the first time it is opened (fill(reader) draws it)
function row(title, meta, fill) {
  const d = el("details", "item"), s = el("summary"), r = el("div", "reader");
  s.append(el("b", "", title), el("span", "muted", " · " + meta));
  d.append(s, r);
  d.addEventListener("toggle", async () => {
    if (!d.open || d.dataset.loaded) return;
    r.replaceChildren(el("p", "muted", "Loading…"));
    try { await fill(r); d.dataset.loaded = "1"; } catch (e) { r.replaceChildren(el("p", "status err", e.message)); }
  });
  return d;
}
async function showMeeting(id, r) {
  const m = await api("/meetings/" + encodeURIComponent(id));
  const names = Object.fromEntries((m.speakers || []).map((s) => [s.key, s.name]));
  const out = [];
  const gist = typeof m.summary?.summary === "string" ? m.summary.summary : "";
  if (gist) { const p = el("p"); p.append(el("b", "", "Summary: "), gist); out.push(p); }
  for (const g of m.segments || []) {
    const p = el("p"), who = names[g.speaker_key];
    p.append(el("span", "t", fmt(g.start_s || 0) + " "), who ? el("b", "", who + ": ") : "", g.text);
    out.push(p);
  }
  r.replaceChildren(...(out.length ? out : [el("p", "muted", m.status === "READY" ? "No words were heard in this recording." : "Not transcribed yet: " + (STATUS[m.status] || m.status) + ".")]));
}
async function loadRecent() {
  loadNotes();
  try {
    const data = await api("/meetings");
    const items = data.meetings.filter((m) => !m.archived).slice(0, 5);
    $("recent").replaceChildren(...(items.length ? items.map((m) => row(m.title,
      [when(m.started_at), fmt(m.duration_s || 0), m.summary_status === "READY" ? "summarised" : STATUS[m.status] || m.status].filter(Boolean).join(" · "),
      (r) => showMeeting(m.id, r))) : [el("p", "muted", "No meetings yet.")]));
  } catch (e) { $("recent").textContent = e.message; }
}
async function loadNotes() {
  try {
    const data = await api("/notes");
    const items = data.notes.slice(0, 5);  // newest change first
    $("recentNotes").replaceChildren(...(items.length ? items.map((n) => row(n.title || "Untitled",
      [when(n.updated_at), n.source === "voice" ? "voice note" : n.folder].filter(Boolean).join(" · "),
      async (r) => {
        const note = await api("/notes/" + encodeURIComponent(n.id));
        r.replaceChildren(el("p", "", (note.body_md || "").trim() || "This page is empty."));
      })) : [el("p", "muted", "No notes yet.")]));
  } catch (e) {
    $("recentNotes").replaceChildren(el("p", "muted", /403|allowed|permission/i.test(e.message)
      ? "This phone may not read notes yet. In Pipsphere on your computer: Settings › Apps & phones, remove this phone and connect it again."
      : e.message));
  }
}

// ---- the jump bar: tap a chip to scroll to its section; the chip of the section on screen is lit --------------
function jumpBar() {
  const links = [...document.querySelectorAll("#jump a")];
  const heads = links.map((a) => document.querySelector(a.getAttribute("href")));
  const light = (i) => links.forEach((a, j) => {
    a.setAttribute("aria-current", String(i === j));
    if (i === j) a.scrollIntoView({ block: "nearest", inline: "nearest" });
  });
  links.forEach((a, i) => a.addEventListener("click", (e) => {
    e.preventDefault();
    heads[i].scrollIntoView({ behavior: "smooth", block: "start" });
    history.replaceState(null, "", a.getAttribute("href"));
    light(i);
  }));
  // the lit chip is the last section whose heading has passed the bar
  const pick = () => {
    const bar = $("jump").getBoundingClientRect().bottom + 12;
    let at = 0;
    heads.forEach((h, i) => { if (h.getBoundingClientRect().top <= bar) at = i; });
    if (scrollY > 0 && innerHeight + scrollY >= document.documentElement.scrollHeight - 4) at = heads.length - 1;  // the bottom
    light(at);
  };
  addEventListener("scroll", () => requestAnimationFrame(pick), { passive: true });
  return pick;
}
const pickSection = jumpBar();

// ---- start ----------------------------------------------------------------------------------------------------
function render() {
  const paired = !!key;
  show("pairing", !paired); show("app", paired);
  show("homeNote", !paired && homeScreen());
  if (paired) {
    $("who").textContent = "Connected as " + (localStorage.getItem(APPNAME) || "this phone") + ". Record here; your computer transcribes and summarises.";
    $("scUrl").textContent = location.origin + "/api/v1/meetings/import?filename=memo.m4a";
    $("scNoteUrl").textContent = location.origin + "/api/v1/notes/import?filename=note.m4a";
    setMode(mode);
    $("scKey").textContent = "Bearer " + key;
    $("pcAddr").textContent = "Your computer: " + location.host;
    loadRecent();
    sharedFile();
    pickSection();
  }
}
if ("serviceWorker" in navigator && window.isSecureContext) navigator.serviceWorker.register("sw.js").catch(() => {});
const m = location.hash.match(/pair=([A-Za-z0-9-]+)/);
if (m && !key) { $("code").value = m[1]; render(); pair(m[1]); } else render();
