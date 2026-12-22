import { CheckCircle2, CloudUpload, Globe, Mic, Moon, RefreshCw, Wifi, WifiOff, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api/client";
import type { AwayInfo, DayEndInfo, FirmwareInfo, NetworkInfo, WakeInfo, WifiScan } from "../api/types";
import { useLive } from "../api/live";
import { Button } from "./ui/button";
import { Badge, Card, CardTitle, Input, Label, Select } from "./ui/primitives";
import { Checkbox, TimeInput } from "./ui/controls";
import { PC } from "../lib/platform";

const VIA_LABEL: Record<string, string> = { WIFI: "Home Wi-Fi", WIFI_AWAY: "Away link (internet)", USB_HARDWARE: "USB cable" };

/** PIP's Wi-Fi: PIP remembers up to 5 networks (home, office, a phone hotspot) and joins the strongest one in range.
 *  Passwords go straight to PIP and are never stored on the PC. A network that is not in range now is still saved. */
export function ConnectionCard() {
  const { run, health } = useLive();
  const [n, setN] = useState<NetworkInfo | null>(null);
  const [ssid, setSsid] = useState("");
  const [pw, setPw] = useState("");
  const [hotspot, setHotspot] = useState(false);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState("");
  useEffect(() => { void api.network().then(setN).catch(() => undefined); }, [health?.link_state, health?.device_transport]);
  const w = n?.wifi ?? {};
  const onUsb = n?.via === "USB_HARDWARE";
  const paired = !!(n?.paired_on_pc && w.paired);
  const state = w.state ?? (n?.linked ? "unknown" : "—");
  return (
    <Card aria-label="PIP's Wi-Fi">
      <CardTitle aside={<Badge tone={n?.linked ? "ok" : "neutral"}>{n?.linked ? `Linked by ${VIA_LABEL[n.via] ?? n.via}` : "Not linked"}</Badge>}>
        PIP's Wi-Fi</CardTitle>
      <dl className="mb-3 grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5 text-sm">
        <dt className="text-muted">PIP is on</dt>
        <dd className="flex items-center gap-1.5 font-semibold">
          {n?.linked && state === "UP" ? <Wifi size={16} aria-hidden /> : <WifiOff size={16} aria-hidden />}
          {!n?.linked ? (w.ssid ? `Unknown right now (last seen on ${w.ssid})` : "Unknown right now")
            : state === "UP" ? w.ssid : state === "CONNECTING" ? `Joining ${w.ssid}…` : state === "FAILED"
            ? `Can't join ${w.ssid} (check the password)` : w.configured === false ? "No Wi-Fi yet" : String(state)}</dd>
        {n?.linked && w.ip && <><dt className="text-muted">Address</dt><dd className="tabular">{w.ip} · {w.host}</dd></>}
        <dt className="text-muted">Paired with this {PC}</dt><dd>{paired ? "Yes" : "Not yet: plug PIP in with the USB cable once"}</dd>
        {(w.networks?.length ?? 0) > 0 && <><dt className="text-muted">{n?.linked ? "Saved networks" : "Saved (last report)"}</dt>
          <dd><ul aria-label="Saved networks" className="flex flex-wrap gap-1.5">{w.networks!.map((x) => (
            <li key={x} className="inline-flex items-center gap-1 rounded-full border border-line px-2 py-0.5 text-xs">
              {x}{x === w.ssid && state === "UP" ? " · in use" : ""}
              <button type="button" aria-label={`Forget ${x}`} title={`Forget ${x}`} disabled={busy || !n?.linked}
                className="text-muted hover:text-ink disabled:opacity-40"
                onClick={async () => { setBusy(true); const r = await run(() => api.forgetWifi(x)); setBusy(false); if (r) setN(r); }}>
                <X size={14} aria-hidden /></button></li>))}</ul></dd></>}
      </dl>

      <form className="space-y-2 border-t border-line pt-3" onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true); setSaved("");
        const name = ssid.trim();
        const r = await run(() => api.setWifi(name, pw));
        setBusy(false);
        setPw("");
        if (r) { setN(r); setSsid(""); setSaved(`Saved "${name}" on PIP. PIP joins it whenever it is in range.`); }
      }}>
        <h3 className="text-sm font-bold">Add a network</h3>
        <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label="Kind of network">
          {([[false, "Wi-Fi (home, office)"], [true, "My phone's hotspot"]] as const).map(([v, label]) => (
            <button key={label} type="button" role="radio" aria-checked={hotspot === v} onClick={() => setHotspot(v)}
              className={`rounded-full border px-3 py-1 text-xs font-semibold ${hotspot === v ? "border-accent bg-accent-soft text-accent-ink" : "border-line text-ink-2"}`}>
              {label}</button>))}
        </div>
        {hotspot && <ul className="list-disc space-y-1 pl-5 text-xs text-ink-2" aria-label="Phone hotspot tips">
          <li><b>iPhone:</b> the name is the phone's name (Settings → General → About → Name). The password is under
            Settings → Personal Hotspot. Turn on <b>Maximize Compatibility</b> there: PIP only uses 2.4 GHz.</li>
          <li><b>Android:</b> Settings → Network → Hotspot shows the name and password. Set the band to <b>2.4 GHz</b>.</li>
          <li>The hotspot does not have to be on now. Type the name exactly as the phone shows it, capitals included.</li>
          <li>iPhone names often contain a curly apostrophe (<b>’</b>, as in “Alex’s iPhone”) that a keyboard's <b>'</b> does
            not match. Easiest: rename the phone to a plain name such as <b>AlexPhone</b> and type that.</li>
        </ul>}
        <NearbyNetworks selected={ssid} hotspot={hotspot} onPick={(name) => { setSsid(name); setSaved(""); document.getElementById("wifi-pw")?.focus(); }} />
        <div className="grid gap-2 sm:grid-cols-2">
          <div><Label htmlFor="wifi-ssid">{hotspot ? "Hotspot name" : "Wi-Fi name"}</Label><Input id="wifi-ssid" value={ssid} autoComplete="off" onChange={(e) => setSsid(e.target.value)} /></div>
          <div><Label htmlFor="wifi-pw">Password</Label><Input id="wifi-pw" type="password" value={pw} autoComplete="new-password"
            onChange={(e) => setPw(e.target.value)} /></div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" variant="secondary" disabled={!ssid.trim() || busy || !n?.linked}>{busy ? "Saving on PIP…" : "Save on PIP"}</Button>
          {w.configured && <Button disabled={busy || !n?.linked} onClick={async () => { const r = await run(() => api.forgetWifi()); if (r) setN(r); }}>Forget all networks</Button>}
        </div>
        {hotspot && ssid.includes("'") && <p className="text-xs text-danger">This name has a straight apostrophe ('). If your phone shows a
          curly one (’), PIP will never find the hotspot: rename the phone or type ’ instead.</p>}
        {saved && <p role="status" className="text-sm text-ok">{saved}</p>}
        <p className="text-xs text-muted">{!n?.linked ? "PIP must be linked to save a network: plug it in with the USB cable."
          : onUsb ? `Saving over the cable also pairs PIP with this ${PC}.` : "Up to 5 networks, 2.4 GHz only."} Passwords go to PIP and are never stored on this {PC}.</p>
      </form>

      <details className="mt-3 border-t border-line pt-3 text-sm" open={!paired}>
        <summary className="cursor-pointer font-bold">No cable? Other ways to set up Wi-Fi</summary>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-xs text-ink-2">
          <li><b>With your phone:</b> on PIP hold <b>BOOT</b> on the home screen and pick <b>Wi-Fi with my phone</b>. Join the
            Wi-Fi PIP shows (<code>PIP-…</code>) and pick a network on the page that opens. This gives PIP a Wi-Fi network:
            it does not use the phone's own internet. For your phone's hotspot, use <b>My phone's hotspot</b> above instead.</li>
          <li><b>Router WPS button:</b> on PIP hold <b>BOOT</b>, pick <b>WPS button</b>, then press WPS on the router.</li>
        </ul>
        {!paired && <PairOverWifi onDone={() => void api.network().then(setN).catch(() => undefined)} />}
      </details>
    </Card>
  );
}

/** Networks this PC's Wi-Fi sees: click one to fill in the name (exact characters, so a curly apostrophe matches).
 *  PIP only uses 2.4 GHz, so 5 GHz-only networks are shown greyed out. */
function NearbyNetworks({ selected, hotspot, onPick }: { selected: string; hotspot: boolean; onPick: (ssid: string) => void }) {
  const [scan, setScan] = useState<WifiScan | null>(null);
  const [busy, setBusy] = useState(false);
  const look = async () => {
    setBusy(true);
    try { setScan(await api.wifiScan()); } catch { setScan({ available: false, networks: [], error: "Could not look for networks." }); }
    setBusy(false);
  };
  useEffect(() => {  // first look on open; state is only set when the answer arrives
    let live = true;
    api.wifiScan().then((r) => { if (live) setScan(r); })
      .catch(() => { if (live) setScan({ available: false, networks: [], error: "Could not look for networks." }); });
    return () => { live = false; };
  }, []);
  const bars = (sig: number) => (sig >= 70 ? "strong" : sig >= 40 ? "good" : "weak");
  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between gap-2">
        <Label>Nearby networks</Label>
        <Button size="sm" variant="ghost" disabled={busy} onClick={() => void look()}>
          <RefreshCw size={15} aria-hidden className={busy ? "animate-spin" : ""} /> {busy ? "Looking…" : "Look again"}</Button>
      </div>
      {hotspot && <p className="text-xs text-muted">An iPhone hotspot only shows up while its <b>Personal Hotspot</b> screen is open:
        open it, then press <b>Look again</b>.</p>}
      {scan && !scan.available ? <p className="text-xs text-muted">{scan.error} Type the name below instead.</p>
        : scan && scan.networks.length === 0 ? <p className="text-xs text-muted">No networks found. Type the name below instead.</p>
        : scan ? <ul aria-label="Nearby networks" className="max-h-52 space-y-1 overflow-auto pr-1">
          {scan.networks.map((x) => (
            <li key={x.ssid}><button type="button" disabled={!x.pip_ok} onClick={() => onPick(x.ssid)}
              title={x.pip_ok ? `Use ${x.ssid}` : "5 GHz only: PIP's Wi-Fi works on 2.4 GHz"}
              aria-pressed={selected === x.ssid}
              className={`flex w-full items-center justify-between gap-2 rounded-xl border px-3 py-1.5 text-left text-sm disabled:opacity-45 ${selected === x.ssid ? "border-accent bg-accent-soft text-accent-ink" : "border-line hover:bg-paper-2"}`}>
              <span className="flex min-w-0 items-center gap-1.5"><Wifi size={16} aria-hidden className="shrink-0" />
                <span className="truncate font-semibold">{x.ssid}</span></span>
              <span className="shrink-0 text-xs text-muted">{x.pip_ok ? "" : "5 GHz only · "}{bars(x.signal)}{x.secured ? "" : " · open"}</span>
            </button></li>))}
        </ul> : <p className="text-xs text-muted">Looking for networks…</p>}
      <p className="text-xs text-muted">Seen by this {PC}'s Wi-Fi. Pick one, or type a name that isn't listed.</p>
    </div>
  );
}

/** Device page: how PIP is linked right now, in one glance; the settings live in Settings -> PIP device. */
export function LinkSummaryCard() {
  const { health } = useLive();
  const nav = useNavigate();
  const [n, setN] = useState<NetworkInfo | null>(null);
  useEffect(() => { void api.network().then(setN).catch(() => undefined); }, [health?.link_state, health?.device_transport]);
  const w = n?.wifi ?? {};
  const a = n?.away;
  const away = !a?.enabled ? "Off" : a.mode === "relay"
    ? (a.listener.relay_connected ? `On (relay) · this ${PC} is ready` : `On (relay) · this ${PC} can't reach the relay`)
    : (a.listener.listening ? `On · this ${PC} is ready` : `On · this ${PC} is not listening`);
  return (
    <Card aria-label="Connection">
      <CardTitle aside={<Badge tone={n?.linked ? "ok" : "neutral"}>{n?.linked ? "Linked" : "Not linked"}</Badge>}>Connection</CardTitle>
      <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5 text-sm">
        <dt className="text-muted">Linked by</dt><dd className="font-semibold">{n?.linked ? (VIA_LABEL[n.via] ?? n.via) : "Nothing right now"}</dd>
        <dt className="text-muted">PIP's Wi-Fi</dt><dd>{!n?.linked ? (w.ssid ? `Last seen on ${w.ssid}` : "—") : w.state === "UP" ? w.ssid : w.configured === false ? "Not set up" : (w.state ?? "—")}
          {(w.networks?.length ?? 0) > 0 && <span className="text-muted"> · {w.networks!.length} saved</span>}</dd>
        <dt className="text-muted">Away from home</dt><dd>{a ? away : "—"}</dd>
      </dl>
      <Button className="mt-3" size="sm" onClick={() => nav("/settings?section=pip")}>Connection settings</Button>
    </Card>
  );
}

/** Pair this PC with a PIP that is already on Wi-Fi, without the cable (ADR-045): PIP shows a 12-character code. */
export function PairOverWifi({ onDone }: { onDone: () => void }) {
  const { run } = useLive();
  const [code, setCode] = useState("");
  const [host, setHost] = useState("");
  const [busy, setBusy] = useState(false);
  const [ok, setOk] = useState("");
  return (
    <form className="mt-4 space-y-2 border-t border-line pt-3" onSubmit={async (e) => {
      e.preventDefault();
      setBusy(true);
      const r = await run(() => api.pairDevice(code.trim(), host.trim()));
      setBusy(false);
      if (r) { setOk(`Paired with PIP at ${r.host}.`); setCode(""); onDone(); }
    }}>
      <h3 className="text-sm font-bold">Pair over Wi-Fi (no cable)</h3>
      <p className="text-xs text-muted">On PIP: hold <b>BOOT</b> on the home screen, pick <b>Pair a PC</b>. Type the code and the address it shows.</p>
      <div className="grid gap-2 sm:grid-cols-2">
        <div><Label htmlFor="pair-code">Code on PIP</Label><Input id="pair-code" value={code} placeholder="ABCD-EFGH-JK23" autoComplete="off"
          className="font-mono uppercase" onChange={(e) => setCode(e.target.value)} /></div>
        <div><Label htmlFor="pair-host">PIP's address</Label><Input id="pair-host" value={host} placeholder="pip-ab12.local" autoComplete="off"
          onChange={(e) => setHost(e.target.value)} /></div>
      </div>
      <Button type="submit" disabled={busy || code.replace(/[^A-Za-z0-9]/g, "").length !== 12}>{busy ? "Pairing…" : "Pair"}</Button>
      {ok && <p role="status" className="text-sm text-ok">{ok}</p>}
    </form>
  );
}

const AWAY_STATE: Record<string, string> = {
  OFF: "Off", WAITING: "Standing by (on the cable or home Wi-Fi)", DIALING: `Calling this ${PC}…`, UP: "Connected over the internet",
  FAILED: `Can't reach this ${PC} — retrying`,
};

/** Away link (ADR-035): when PIP is on another network it dials this PC's public address, encrypted end to end.
    Relay mode (ADR-065): PIP and this PC both dial a relay on an always-on server, which joins them. */
type AwayVia = "funnel" | "forward" | "relay";
export function AwayCard({ onGuide }: { onGuide?: () => void } = {}) {
  const { run, health } = useLive();
  const [a, setA] = useState<AwayInfo | null>(null);
  const [host, setHost] = useState("");
  const [port, setPort] = useState("");
  const [listen, setListen] = useState("18423");
  const [via, setVia] = useState<AwayVia>("funnel");
  const [relayHosts, setRelayHosts] = useState("");
  const [relayKey, setRelayKey] = useState("");
  const [busy, setBusy] = useState(false);
  const load = (r: AwayInfo) => {
    setA(r); setHost(r.host); setPort(r.port ? String(r.port) : ""); setListen(String(r.listen_port));
    setVia(r.mode === "relay" ? "relay" : r.tls ? "funnel" : "forward");
    setRelayHosts((r.relay_hosts ?? []).join(", ")); setRelayKey("");
  };
  useEffect(() => { void api.away().then(load).catch(() => undefined); }, [health?.link_state, health?.device_transport]);
  if (!a || !a.available) return null;
  const relay = via === "relay";
  const save = async (enabled: boolean) => {
    setBusy(true);
    const hosts = relayHosts.split(/[,\s]+/).map((h) => h.trim()).filter(Boolean);
    const r = await run(() => api.setAway({
      enabled, host: host.trim(), port: Number(port) || 0, listen_port: Number(listen) || 18423, tls: via === "funnel",
      mode: relay ? "relay" : "listen", relay_hosts: hosts, relay_port: Number(port) || 0,
      ...(relayKey.trim() ? { relay_key: relayKey.trim() } : {}),
    }));
    setBusy(false);
    if (r) load(r);
  };
  const dev = a.device.state ?? "";
  const tone = health?.device_transport === "WIFI_AWAY" ? "ok" : "neutral";
  const l = a.listener;
  const pcState = a.mode === "relay"
    ? (l.relay_connected ? `Waiting at the relay (${l.relay_host})` : l.error || "Connecting to the relay")
    : (l.listening ? `Listening on port ${l.port}` : l.error || "Not listening");
  return (
    <Card aria-label="Away from home">
      <CardTitle aside={<Badge tone={tone}>{health?.device_transport === "WIFI_AWAY" ? "Linked" : a.enabled ? "On" : "Off"}</Badge>}>
        <span className="inline-flex items-center gap-1.5"><Globe size={18} aria-hidden /> Away from home</span></CardTitle>
      {a.enabled && <dl className="mb-3 grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5 text-sm">
        <dt className="text-muted">This {PC}</dt>
        <dd className="font-semibold">{pcState}</dd>
        {dev && <><dt className="text-muted">PIP</dt><dd className="font-semibold">{health?.link_state === "TETHERED" ? (AWAY_STATE[dev] ?? dev)
          : `Not linked (last report: ${(AWAY_STATE[dev] ?? dev).toLowerCase()})`}</dd></>}
        {!!l.links && <><dt className="text-muted">Last call</dt>
          <dd className="tabular">{l.last_link_at ? new Date(l.last_link_at * 1000).toLocaleString() : "—"}</dd></>}
        {!!l.rejected && <><dt className="text-muted">Refused</dt><dd className="tabular">{l.rejected} unauthenticated connection(s)</dd></>}
      </dl>}
      {!a.enabled && <p className="mb-3 text-sm text-muted">For PIP on another Wi-Fi or your phone's hotspot: PIP calls this {PC} over
        the internet. First save that network under <b>PIP's Wi-Fi</b>.</p>}
      <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); void save(true); }}>
        <div><Label htmlFor="away-via">How PIP reaches this {PC}</Label>
          <Select id="away-via" value={via} onChange={(e) => setVia(e.target.value as AwayVia)}>
            <option value="funnel">Tailscale Funnel (or another TLS tunnel)</option>
            <option value="forward">Port forward on my router</option>
            <option value="relay">A PIP relay on my home server</option></Select></div>
        <div className={relay ? "grid gap-2 sm:grid-cols-[1fr_6rem]" : "grid gap-2 sm:grid-cols-[1fr_6rem_6rem]"}>
          <div><Label htmlFor="away-host">{relay ? "Public address of the relay" : `Public address of this ${PC}`}</Label>
            <Input id="away-host" value={host} placeholder={relay ? "pip.example.org" : "my-pc.tail1234.ts.net"} autoComplete="off" onChange={(e) => setHost(e.target.value)} /></div>
          <div><Label htmlFor="away-port">Public port</Label>
            <Input id="away-port" inputMode="numeric" value={port} placeholder={relay ? "18423" : "10000"} onChange={(e) => setPort(e.target.value)} /></div>
          {!relay && <div><Label htmlFor="away-listen">Local port</Label>
            <Input id="away-listen" inputMode="numeric" value={listen} onChange={(e) => setListen(e.target.value)} /></div>}
        </div>
        {relay && <div className="grid gap-2 sm:grid-cols-2">
          <div><Label htmlFor="away-relay-hosts">This {PC} reaches the relay at</Label>
            <Input id="away-relay-hosts" value={relayHosts} placeholder="192.168.1.10, pip.example.org" autoComplete="off" onChange={(e) => setRelayHosts(e.target.value)} /></div>
          <div><Label htmlFor="away-relay-key">Relay key</Label>
            <Input id="away-relay-key" type="password" value={relayKey} autoComplete="off"
              placeholder={a.relay_key_set ? "Saved - type to replace" : "From the relay's key file"} onChange={(e) => setRelayKey(e.target.value)} /></div>
        </div>}
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" variant="secondary" disabled={busy || !host.trim()}>{a.enabled ? "Save" : "Turn on"}</Button>
          {a.enabled && <Button disabled={busy} onClick={() => void save(false)}>Turn off</Button>}
          {onGuide && <Button variant="ghost" onClick={onGuide}>Guided setup</Button>}
        </div>
        <p className="text-xs text-muted">When PIP is on another Wi-Fi (office, phone hotspot) it calls {relay ? "the relay" : `this ${PC}`} over the internet.{" "}
          {via === "funnel" ? <>Make the local port reachable first:{" "}
            <code>tailscale funnel --bg --tls-terminated-tcp={port || "10000"} tcp://localhost:{listen || "18423"}</code>{" "}
            (Funnel allows public ports 443, 8443 and 10000), then enter this {PC}'s <code>*.ts.net</code> name.</>
            : via === "forward" ? <>Forward the public port on your router to this {PC}'s local port (TCP), and enter your public IP or
              dynamic-DNS name.</>
            : <>Run <code>tools/pip_relay.py</code> on an always-on server, forward the public port on your router to it, and enter
              its public name. This {PC} dials the relay too: list its home address first, then the public name, so it also
              works when this {PC} is away from home.</>}{" "}
          The link is encrypted with the key PIP shares only with this {PC}{relay ? "; the relay only passes the bytes along" : ""}.
          This {PC} must be on with PIP running.</p>
      </form>
    </Card>
  );
}

/** Firmware updates without the command line: pick the latest build (or upload a .bin) and press Update. */
export function FirmwareCard() {
  const { run, health } = useLive();
  const [f, setF] = useState<FirmwareInfo | null>(null);
  const file = useRef<HTMLInputElement>(null);
  const running = f?.status.state === "SENDING" || f?.status.state === "REBOOTING";
  useEffect(() => { void api.firmware().then(setF).catch(() => undefined); }, [health?.link_state]);
  useEffect(() => {
    if (!running) return;
    const t = window.setInterval(() => void api.firmware().then(setF).catch(() => undefined), 1000);
    return () => window.clearInterval(t);
  }, [running]);
  const cur = f?.device.version;
  const options = (["build", "upload"] as const).filter((k) => f?.available[k] && !f.available[k]?.error);
  return (
    <Card aria-label="Firmware">
      <CardTitle aside={<Badge>{cur ? `v${cur}` : "unknown"}</Badge>}>Firmware</CardTitle>
      {f?.device.ota?.slot && <p className="mb-2 text-xs text-muted">Running from {f.device.ota.slot} · built {f.device.ota.built} · last update: {f.device.ota.last}</p>}
      <ul className="mb-3 space-y-1.5">
        {options.map((k) => {
          const a = f!.available[k]!;
          const newer = a.version !== cur;
          return (
            <li key={k} className="flex flex-wrap items-center gap-2 rounded-xl bg-paper-2 px-3 py-2 text-sm">
              <span className="font-semibold">v{a.version}</span>
              <span className="text-xs text-muted">{k === "build" ? `latest build on this ${PC}` : "uploaded file"} · {a.date} {a.time} · {Math.round((a.size ?? 0) / 1024)} KB</span>
              {!newer && <Badge tone="ok">installed</Badge>}
              <Button size="sm" variant={newer ? "primary" : "outline"} className="ml-auto" disabled={running || !f?.linked}
                onClick={async () => { const r = await run(() => api.updateFirmware(k)); if (r) setF(r); }}>
                <RefreshCw size={16} aria-hidden /> {newer ? "Update PIP" : "Reinstall"}</Button>
            </li>);
        })}
        {options.length === 0 && <li className="text-sm text-muted">No firmware image found. Upload a pip_firmware.bin below.</li>}
      </ul>
      {f && f.status.state !== "IDLE" && (
        <div className="mb-3" role="status">
          <div className="h-2.5 overflow-hidden rounded-full bg-paper-2"><div className="h-full rounded-full bg-accent" style={{ width: `${f.status.progress}%` }} /></div>
          <p className="mt-1 flex items-center gap-1 text-xs">{f.status.state === "DONE" && <CheckCircle2 size={15} className="text-ok" aria-hidden />}
            {f.status.message}</p>
        </div>
      )}
      <input ref={file} type="file" accept=".bin" className="hidden" aria-label="Firmware image file (.bin)" onChange={async (e) => {
        const fl = e.target.files?.[0];
        if (!fl) return;
        const r = await run(() => api.uploadFirmware(fl));
        if (r) setF(r);
        e.target.value = "";
      }} />
      <Button size="sm" disabled={running} onClick={() => file.current?.click()}><CloudUpload size={16} aria-hidden /> Upload .bin</Button>
      <p className="mt-2 text-xs text-muted">Works over USB or Wi-Fi (about 10-20 s). PIP checks the image, restarts into it, and goes back to the
        previous version by itself if the new one doesn't start properly.</p>
    </Card>
  );
}

/** End of day: from this time until the next day starts, PIP's screens show only what's coming up. */
export function DayEndCard() {
  const { run } = useLive();
  const [d, setD] = useState<DayEndInfo | null>(null);
  const [end, setEnd] = useState("21:00");
  const [start, setStart] = useState("06:00");
  const load = (r: DayEndInfo) => { setD(r); setEnd(r.end); setStart(r.start); };
  useEffect(() => { void api.dayEnd().then(load).catch(() => undefined); }, []);
  if (!d) return null;
  const save = async (enabled: boolean) => { const r = await run(() => api.setDayEnd(enabled, end, start)); if (r) load(r); };
  const same = end === start;
  const changed = end !== d.end || start !== d.start;
  return (
    <Card aria-label="End of day">
      <CardTitle aside={<Badge tone={d.enabled ? "ok" : "neutral"}>{d.enabled ? `Ends ${d.end}` : "Off"}</Badge>}>
        <span className="inline-flex items-center gap-1.5"><Moon size={18} aria-hidden /> End of day</span></CardTitle>
      <div className="mb-3 flex items-center gap-2 text-sm">
        <Checkbox id="day-end-on" checked={d.enabled} disabled={same}
          onChange={(checked: boolean) => void save(checked)} />
        <label htmlFor="day-end-on">After my day ends, show only what's coming up on PIP</label>
      </div>
      <div className="grid gap-2 sm:grid-cols-[9rem_9rem_auto] sm:items-end">
        <div><Label htmlFor="day-end">My day ends at</Label>
          <TimeInput id="day-end" value={end} onChange={(e) => setEnd(e.target.value)} /></div>
        <div><Label htmlFor="day-start">Next day starts at</Label>
          <TimeInput id="day-start" value={start} onChange={(e) => setStart(e.target.value)} /></div>
        {d.enabled && <Button variant="secondary" className="sm:justify-self-start" disabled={!changed || same || !end || !start} onClick={() => void save(true)}>Save</Button>}
      </div>
      {same && <p className="mt-2 text-xs text-danger" role="alert">The day can't end at the same time it starts.</p>}
      <p className="mt-2 text-xs text-muted">From {end || "--:--"} until {start || "--:--"} PIP hides today's list: the board and the
        calendar page show only what's coming up. When your next day starts, today and coming up are back. PIP switches by its
        own clock, so it works without this {PC} too.</p>
    </Card>
  );
}

/** Hands-free: say the wake word, PIP starts listening and stops when you go quiet. */
export function WakeWordCard() {
  const { run, health } = useLive();
  const [w, setW] = useState<WakeInfo | null>(null);
  const [test, setTest] = useState<string | null>(null);
  useEffect(() => { void api.wake().then(setW).catch(() => undefined); }, [health?.link_state]);
  if (!w) return null;
  const save = async (enabled: boolean, word: string) => { const r = await run(() => api.setWake(enabled, word)); if (r) setW(r); };
  return (
    <Card aria-label="Wake word">
      <CardTitle aside={<Badge tone={w.device.ready ? "ok" : "neutral"}>{w.device.ready ? "Listening on PIP" : health?.link_state === "TETHERED" ? "Not ready" : "PIP offline"}</Badge>}>
        Wake word</CardTitle>
      <div className="mb-3 flex items-center gap-2 text-sm">
        <Checkbox id="wake-on" checked={w.enabled}
          onChange={(checked: boolean) => void save(checked, w.word)} />
        <label htmlFor="wake-on">Say a wake word instead of holding KEY</label>
      </div>
      <Label htmlFor="wake-word">Word</Label>
      <div className="flex gap-2">
        <Select id="wake-word" value={w.word} disabled={!w.enabled} onChange={(e) => void save(w.enabled, e.target.value)}>
          {Object.entries(w.words).map(([k, label]) => <option key={k} value={k}>{label}</option>)}</Select>
        <Button disabled={!w.enabled || health?.link_state !== "TETHERED"} onClick={async () => {
          setTest("Testing…");
          const r = await run(() => api.testWake());
          setTest(r ? (r.detected ? `PIP recognised "${r.phrase}"` : `PIP did not react to "${r.phrase}"`) : null);
        }}><Mic size={16} aria-hidden /> Test</Button>
      </div>
      {test && <p className="mt-2 text-xs" role="status">{test}</p>}
      <p className="mt-2 text-xs text-muted">Runs entirely on PIP: the microphone audio never leaves the device until it hears the word.
        After the word PIP listens until you stop talking (about a second of quiet), then plans it like a brain dump.
        The words are Espressif's stock models — a custom "Hey PIP" would need a separately trained model.</p>
    </Card>
  );
}
