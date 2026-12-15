import { Bot, Cable, Check, Copy, Globe, KeyRound, Laptop, Loader2, Router, Server, Smartphone, Wifi } from "lucide-react";
import type { ReactNode } from "react";
import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { useLive } from "../api/live";
import type { AppsInfo, McpConfig, PairCode } from "../api/types";
import { copyText } from "../lib/copy";
import { cn } from "../lib/utils";
import { AwayCard, ConnectionCard, PairOverWifi } from "./DeviceCards";
import { Button } from "./ui/button";
import { Input, Label } from "./ui/primitives";
import { Choice, Steps, Wizard } from "./ui/wizard";
import type { WizardStep } from "./ui/wizard";

/* One wizard per way of connecting something to PIP. Each is opened from Settings > Connections (and from the
   Meetings record panel, the PIP device page and the first-run setup). Mount them only while open
   (`{open && <PhoneWizard … />}`): every opening then starts at step 1 with fresh state. */

type Open = { open: boolean; onOpenChange: (o: boolean) => void; onDone?: () => void };

function CopyBox({ label, value, mono = true }: { label: string; value: string; mono?: boolean }) {
  const [ok, setOk] = useState(false);
  return (
    <div className="mt-2">
      <Label>{label}</Label>
      <div className="flex gap-2">
        <Input readOnly value={value} aria-label={label} className={cn("text-xs", mono && "font-mono")} onFocus={(e) => e.target.select()} />
        <Button onClick={async () => { if (await copyText(value)) { setOk(true); window.setTimeout(() => setOk(false), 1500); } }} title="Copy">
          {ok ? <Check size={14} aria-hidden /> : <Copy size={14} aria-hidden />}</Button>
      </div>
    </div>
  );
}

function Tabs({ tabs, value, onChange }: { tabs: [string, string][]; value: string; onChange: (v: string) => void }) {
  return (
    <div role="tablist" className="mb-3 inline-flex rounded-full border border-line bg-surface/70 p-0.5">
      {tabs.map(([k, label]) => <button key={k} role="tab" type="button" aria-selected={value === k} onClick={() => onChange(k)}
        className={cn("rounded-full px-3 py-1 text-sm font-semibold", value === k ? "bg-accent-soft text-accent-ink" : "text-ink-2")}>{label}</button>)}
    </div>
  );
}

function Done({ children }: { children: ReactNode }) {
  return <div className="flex items-start gap-3 rounded-2xl bg-ok-soft px-4 py-3 text-ok"><Check size={20} className="mt-0.5 shrink-0" aria-hidden />
    <div className="text-ink">{children}</div></div>;
}

/* ---- a phone ---------------------------------------------------------------------------------------------------- */
export function PhoneWizard({ open, onOpenChange, onDone }: Open) {
  const { run } = useLive();
  const [i, setI] = useState(0);
  const [name, setName] = useState("My phone");
  const [code, setCode] = useState<PairCode | null>(null);
  const [os, setOs] = useState("iphone");
  const [paired, setPaired] = useState<string | null>(null);
  const before = useRef<Set<string>>(new Set());
  useEffect(() => { // waiting for the phone: a new phone key appears in the list
    if (!open || i < 2 || paired) return;
    const t = window.setInterval(() => void api.apps().then((a) => {
      const fresh = a.apps.find((x) => x.kind === "phone" && !before.current.has(x.id));
      if (fresh) setPaired(fresh.name);
    }).catch(() => undefined), 1500);
    return () => window.clearInterval(t);
  }, [open, i, paired]);
  const link = code?.links[0];
  const steps: WizardStep[] = [
    { title: "Before you start", why: "Your phone records meetings or sends recordings; this PC transcribes and summarises them. Nothing goes to the cloud.",
      body: <div className="space-y-3"><Steps items={["Put your phone on the same Wi-Fi as this PC.", "Have the phone's camera ready - no app to install."]} />
        <div><Label htmlFor="pw-name">Call this phone</Label><Input id="pw-name" value={name} onChange={(e) => setName(e.target.value)} /></div></div>,
      nextLabel: "Show the QR code",
      next: async () => {
        const a = await run(() => api.apps());
        before.current = new Set((a?.apps ?? []).map((x) => x.id));
        const r = await run(() => api.pairCode(name.trim() || "Phone", "phone"));
        if (!r) return false;
        setCode(r);
      } },
    { title: "Scan this with your phone", why: "Open the camera app and point it at the code. Tap the link that appears.",
      body: code && link ? <div className="space-y-3 text-center">
        <img src={api.qrUrl(link)} alt="QR code for your phone" className="mx-auto h-60 w-60 rounded-2xl border border-line bg-surface p-2" />
        <p className="text-muted">Or type this code on the PIP page: <b className="tabular tracking-widest">{code.code}</b> (works for 10 minutes, once)</p>
        {code.lan.error && <p className="text-danger">{code.lan.error}</p>}
      </div> : <Loader2 className="animate-spin" aria-hidden /> },
    { title: "Trust this PC (one time)", why: "The phone's browser asks before it lets a page use the microphone. PIP's certificate only works for your own network.",
      body: <div><Tabs tabs={[["iphone", "iPhone"], ["android", "Android"]]} value={os} onChange={setOs} />
        {os === "iphone" ? <Steps items={["On the PIP page, tap Download the certificate, then Allow.",
          <>Open <b>Settings</b>, tap <b>Profile Downloaded</b>, then <b>Install</b>.</>,
          <>Go to <b>Settings › General › About › Certificate Trust Settings</b> and turn on <b>PIP on …</b>.</>,
          "Go back to the PIP page and reload it."]} />
          : <Steps items={["On the PIP page, tap Download the certificate.",
            <>Open <b>Settings › Security › Encryption & credentials › Install a certificate › CA certificate</b>, pick the file.</>,
            "Go back to the PIP page and reload it."]} />}
        <p className="mt-3 text-xs text-muted">Only sending finished recordings? You can skip this step.</p></div> },
    { title: paired ? "Your phone is connected" : "Waiting for your phone…", hideBack: !!paired,
      body: paired ? <Done><b>{paired}</b> is connected. Tap <b>Start recording</b> on the phone, or <b>Send a recording</b> from Voice Memos / Recorder.
        Remove it any time in Settings › Connections.</Done>
        : <p className="flex items-center gap-2 text-muted"><Loader2 size={16} className="animate-spin" aria-hidden />
          The phone connects by itself when the PIP page opens. Didn't work? Check both are on the same Wi-Fi and scan again.</p>,
      nextLabel: paired ? "Done" : "Close" },
  ];
  return <Wizard open={open} onOpenChange={onOpenChange} title="Connect a phone" steps={steps} step={i} onStep={setI} onFinish={onDone} />;
}

/* ---- someone's own app ------------------------------------------------------------------------------------------- */
export function AppWizard({ open, onOpenChange, onDone }: Open) {
  const { run } = useLive();
  const [i, setI] = useState(0);
  const [where, setWhere] = useState<"device" | "pc">("device");
  const [name, setName] = useState("My app");
  const [info, setInfo] = useState<AppsInfo | null>(null);
  const [scopes, setScopes] = useState<string[]>(["meetings:read"]);
  const [code, setCode] = useState<PairCode | null>(null);
  const [key, setKey] = useState("");
  useEffect(() => { void api.apps().then(setInfo).catch(() => undefined); }, []);
  const toggle = (s: string) => setScopes((x) => (x.includes(s) ? x.filter((y) => y !== s) : [...x, s]));
  const steps: WizardStep[] = [
    { title: "Where does the app run?", why: "Phone and tablet apps pair with a short code; a script on this PC gets a key.",
      body: <div role="radiogroup" className="space-y-2">
        <Choice selected={where === "device"} onClick={() => setWhere("device")} icon={<Smartphone size={20} />} title="On a phone, tablet or another computer"
          hint="Your app asks for a code once and gets its own key." />
        <Choice selected={where === "pc"} onClick={() => setWhere("pc")} icon={<Laptop size={20} />} title="On this PC"
          hint="A script or tool: copy a key into it." />
        <div className="pt-2"><Label htmlFor="aw-name">Name</Label><Input id="aw-name" value={name} onChange={(e) => setName(e.target.value)} /></div>
      </div> },
    { title: "What may it do?", why: "Tick only what the app needs. Settings and the PIP board are never open to apps.",
      body: <div className="space-y-2">{Object.entries(info?.scopes ?? {}).map(([s, what]) => (
        <label key={s} className="flex items-start gap-2"><input type="checkbox" className="mt-1" aria-label={s} checked={scopes.includes(s)} onChange={() => toggle(s)} />
          <span><b>{s}</b> <span className="text-muted">- {what}</span></span></label>))}</div>,
      canNext: scopes.length > 0,
      next: async () => {
        if (where === "pc") {
          const r = await run(() => api.addApp(name.trim() || "App", scopes));
          if (!r) return false;
          setKey(r.key);
        } else {
          const r = await run(() => api.pairCode(name.trim() || "App", "app", scopes));
          if (!r) return false;
          setCode(r);
        }
      } },
    where === "pc"
      ? { title: "Copy the key", why: "PIP shows it only now - it keeps just a fingerprint.", hideBack: true,
        body: <div><CopyBox label="Access key" value={key} />
          <CopyBox label="Try it" value={`curl -H "Authorization: Bearer ${key}" http://127.0.0.1:18421/api/v1/meetings`} />
          <p className="mt-3 text-xs text-muted">The full API: <a className="underline" href="/api/docs" target="_blank" rel="noreferrer">API reference</a> · docs/API.md</p></div> }
      : { title: "Enter this in your app", why: "Your app sends the code to PIP once and gets its own key back.", hideBack: true,
        body: code ? <div className="space-y-2">
          <p className="text-center"><span className="tabular rounded-xl bg-paper-2 px-4 py-2 text-2xl font-extrabold tracking-[0.2em]">{code.code}</span></p>
          <p className="text-center text-xs text-muted">Works once, for 10 minutes.</p>
          {code.lan.urls.map((u) => <CopyBox key={u} label="PIP's address on your network" value={u} />)}
          <p className="text-xs text-muted">The app calls <code>POST /api/v1/pair</code> with the code (docs/API.md). From outside your home: use Tailscale on the PC and the phone.</p>
        </div> : <Loader2 className="animate-spin" aria-hidden /> },
  ];
  return <Wizard open={open} onOpenChange={onOpenChange} title="Connect your own app" steps={steps} step={i} onStep={setI} onFinish={onDone} />;
}

/* ---- an AI assistant (MCP) -------------------------------------------------------------------------------------- */
export function AssistantWizard({ open, onOpenChange, onDone }: Open) {
  const { run } = useLive();
  const [i, setI] = useState(0);
  const [client, setClient] = useState<"desktop" | "code" | "other">("desktop");
  const [limit, setLimit] = useState(false);
  const [cfg, setCfg] = useState<McpConfig | null>(null);
  const [key, setKey] = useState("");
  useEffect(() => { void api.mcpConfig().then(setCfg).catch(() => undefined); }, []);
  const stdio = cfg ? { mcpServers: { pip: { ...cfg.stdio, ...(key ? { env: { PIP_MCP_KEY: key } } : {}) } } } : null;
  const steps: WizardStep[] = [
    { title: "Which assistant?", why: "PIP lets an AI assistant search your meetings, read summaries and start a recording - on this PC.",
      body: <div role="radiogroup" className="space-y-2">
        <Choice selected={client === "desktop"} onClick={() => setClient("desktop")} icon={<Bot size={20} />} title="Claude Desktop" hint="The Claude app on this PC." />
        <Choice selected={client === "code"} onClick={() => setClient("code")} icon={<Bot size={20} />} title="Claude Code" hint="Claude in a terminal or your code editor." />
        <Choice selected={client === "other"} onClick={() => setClient("other")} icon={<Bot size={20} />} title="Another assistant" hint="Anything that speaks MCP over HTTP." />
      </div> },
    { title: "How much may it do?", why: "By default the assistant can do what this app can. You can limit it to reading meetings.",
      body: <div role="radiogroup" className="space-y-2">
        <Choice selected={!limit} onClick={() => setLimit(false)} icon={<Check size={20} />} title="Everything" hint="Meetings, recording, tasks and the calendar." />
        <Choice selected={limit} onClick={() => setLimit(true)} icon={<KeyRound size={20} />} title="Only read my meetings" hint="PIP makes a key that can only read." />
      </div>,
      next: async () => {
        if (limit && !key) {
          const r = await run(() => api.addApp(client === "desktop" ? "Claude Desktop" : client === "code" ? "Claude Code" : "AI assistant", ["meetings:read"]));
          if (!r) return false;
          setKey(r.key);
        }
      } },
    { title: "Add PIP to the assistant", why: "Copy, paste, restart the assistant. That's it.",
      body: !cfg ? <Loader2 className="animate-spin" aria-hidden /> : client === "desktop" ? <div>
        <Steps items={[<>In Claude Desktop: <b>Settings › Developer › Edit Config</b>.</>, "Paste this into the file (keep any servers already there), save.", "Quit Claude Desktop and open it again."]} />
        <CopyBox label="claude_desktop_config.json" value={JSON.stringify(stdio, null, 1)} /></div>
        : client === "code" ? <div><Steps items={["Open a terminal.", "Run this command once."]} />
          <CopyBox label="Command" value={key ? `${cfg.claude_code} --header "Authorization: Bearer ${key}"` : cfg.claude_code} /></div>
          : <div><Steps items={["In your assistant's MCP settings, add a server of type HTTP.", "Use this address" + (key ? " and send the key as a Bearer token." : ".")]} />
            <CopyBox label="MCP address" value={cfg.url} />{key && <CopyBox label="Key" value={key} />}</div> },
    { title: "Try it", hideBack: true, body: <Done>Ask your assistant: <i>"What did we decide in my last meeting?"</i> or <i>"Start recording a meeting on my PC."</i>
      PIP has to be running. Remove access any time in Settings › Connections.</Done> },
  ];
  return <Wizard open={open} onOpenChange={onOpenChange} title="Connect an AI assistant" steps={steps} step={i} onStep={setI} onFinish={onDone} />;
}

/* ---- a webhook ---------------------------------------------------------------------------------------------------- */
export function WebhookWizard({ open, onOpenChange, onDone }: Open) {
  const { run } = useLive();
  const [i, setI] = useState(0);
  const [url, setUrl] = useState("");
  const [info, setInfo] = useState<AppsInfo | null>(null);
  const [events, setEvents] = useState<string[]>([]);
  const [secret, setSecret] = useState("");
  useEffect(() => { void api.apps().then((a) => { setInfo(a); setEvents(Object.keys(a.events)); }).catch(() => undefined); }, []);
  const toggle = (e: string) => setEvents((x) => (x.includes(e) ? x.filter((y) => y !== e) : [...x, e]));
  const steps: WizardStep[] = [
    { title: "Where should PIP send updates?", why: "Your own server gets a short message when something happens to a meeting (no meeting content).",
      body: <div><Label htmlFor="wh-url">Address (https://…)</Label><Input id="wh-url" value={url} placeholder="https://example.com/pip" onChange={(e) => setUrl(e.target.value)} /></div>,
      canNext: /^https?:\/\/./.test(url.trim()) },
    { title: "Which events?", body: <div className="space-y-2">{Object.entries(info?.events ?? {}).map(([e, what]) => (
      <label key={e} className="flex items-start gap-2"><input type="checkbox" className="mt-1" aria-label={e} checked={events.includes(e)} onChange={() => toggle(e)} />
        <span><b>{e}</b> <span className="text-muted">- {what}</span></span></label>))}</div>,
      canNext: events.length > 0,
      next: async () => {
        const r = await run(() => api.addWebhook(url.trim(), events, null));
        if (!r?.secret) return false;
        setSecret(r.secret);
      } },
    { title: "Check the signature", why: "Every message carries X-PIP-Signature: sha256=HMAC(body, secret). Keep the secret on your server.", hideBack: true,
      body: <div><CopyBox label="Signing secret (shown once)" value={secret} /><p className="mt-3 text-xs text-muted">Details and an example: docs/API.md › Live updates.</p></div> },
  ];
  return <Wizard open={open} onOpenChange={onOpenChange} title="Add a webhook" steps={steps} step={i} onStep={setI} onFinish={onDone} />;
}

/* ---- the PIP board ------------------------------------------------------------------------------------------------ */
export function PipWizard({ open, onOpenChange, onDone }: Open) {
  const { health } = useLive();
  const [i, setI] = useState(0);
  const [how, setHow] = useState<"usb" | "phone" | "wps" | "pair">("usb");
  const [paired, setPaired] = useState(false);
  const linked = health?.link_state === "TETHERED";
  const onPip = (lines: ReactNode[]) => <Steps items={lines} />;
  const pairStep: WizardStep = { title: "Pair this PC", why: "PIP is on your Wi-Fi now. Let this PC use it.",
    body: paired ? <Done>Paired. PIP and this app now find each other on your Wi-Fi.</Done> : <div>
      {onPip([<>On PIP: hold <b>BOOT</b> for a second on the home screen.</>, <>Click <b>KEY</b> until <b>Pair a PC</b> is highlighted, then hold <b>KEY</b>.</>,
        "Type the code and the address PIP shows:"])}
      <PairOverWifi onDone={() => setPaired(true)} /></div> };
  const steps: WizardStep[] = [
    { title: "How do you want to connect PIP?", why: "Pick one. You can add another way later.",
      body: <div role="radiogroup" className="space-y-2">
        <Choice selected={how === "usb"} onClick={() => setHow("usb")} icon={<Cable size={20} />} title="USB cable" badge="Easiest"
          hint="Plug PIP into this PC. Then you can give it your Wi-Fi from here." />
        <Choice selected={how === "phone"} onClick={() => setHow("phone")} icon={<Smartphone size={20} />} title="Wi-Fi with my phone"
          hint="No cable: PIP shows a QR code, your phone tells it your home Wi-Fi. (Not for the phone's own hotspot: add that from this app.)" />
        <Choice selected={how === "wps"} onClick={() => setHow("wps")} icon={<Router size={20} />} title="My router's WPS button"
          hint="If your router has a WPS button." />
        <Choice selected={how === "pair"} onClick={() => setHow("pair")} icon={<Wifi size={20} />} title="PIP is already on my Wi-Fi"
          hint="Just pair this PC with the code PIP shows." />
      </div> },
    ...(how === "usb" ? [
      { title: linked ? "PIP is connected" : "Plug PIP in", why: "Use a USB-C cable that carries data (not a charge-only cable).",
        body: linked ? <Done>PIP is connected over USB. Next: give it your Wi-Fi so it works without the cable.</Done>
          : <p className="flex items-center gap-2 text-muted"><Loader2 size={16} className="animate-spin" aria-hidden /> Waiting for PIP…
            It shows up within a few seconds of plugging it in.</p>, canNext: linked },
      { title: "Give PIP your Wi-Fi (optional)", why: "Then PIP can sit anywhere and run from any USB charger. The password goes to PIP only.",
        body: <ConnectionCard /> },
    ] as WizardStep[] : how === "phone" ? [
      { title: "Start Wi-Fi setup on PIP", body: onPip([<>On PIP's home screen, hold <b>BOOT</b> for a second.</>,
        <><b>Wi-Fi with my phone</b> is highlighted - hold <b>KEY</b>.</>, "PIP shows a QR code."]) },
      { title: "Use your phone", why: "PIP's own Wi-Fi (PIP-…) is only for this setup page: it has no internet.",
        body: onPip(["Scan PIP's QR code with the phone's camera and join PIP's Wi-Fi.",
        "A page opens: pick your home Wi-Fi and type its password.", "PIP's screen shows On Wi-Fi when it's online."]) },
      pairStep,
    ] : how === "wps" ? [
      { title: "Start WPS on PIP", body: onPip([<>On PIP's home screen, hold <b>BOOT</b> for a second.</>,
        <>Click <b>KEY</b> to highlight <b>WPS button</b>, then hold <b>KEY</b>.</>, "Within 2 minutes, press the WPS button on your router.",
        "PIP's screen shows On Wi-Fi when it's online."]) },
      pairStep,
    ] : [pairStep]),
  ];
  return <Wizard open={open} onOpenChange={onOpenChange} title="Connect a PIP" steps={steps} step={i} onStep={setI} onFinish={onDone} />;
}

/* ---- PIP away from home ------------------------------------------------------------------------------------------ */
export function AwayWizard({ open, onOpenChange, onDone }: Open) {
  const [i, setI] = useState(0);
  const [how, setHow] = useState<"tailscale" | "router" | "relay">("tailscale");
  const steps: WizardStep[] = [
    { title: "Use PIP on another Wi-Fi", why: "At the office or on your phone's hotspot, PIP calls this PC over the internet - encrypted end to end. This PC has to be on.",
      body: <div role="radiogroup" className="space-y-2">
        <Choice selected={how === "tailscale"} onClick={() => setHow("tailscale")} icon={<Globe size={20} />} title="Tailscale Funnel" badge="Recommended"
          hint="A free app gives this PC a secure public address. No router settings." />
        <Choice selected={how === "router"} onClick={() => setHow("router")} icon={<Router size={20} />} title="A port on my router"
          hint="For people who manage their router." />
        <Choice selected={how === "relay"} onClick={() => setHow("relay")} icon={<Server size={20} />} title="My home server"
          hint="An always-on server runs the PIP relay. This PC can be anywhere too." />
      </div> },
    { title: how === "tailscale" ? "Set up Tailscale" : how === "relay" ? "Set up the relay" : "Open a port on your router",
      body: how === "tailscale" ? <Steps items={[<>Install Tailscale from <a className="underline" href="https://tailscale.com/download" target="_blank" rel="noreferrer">tailscale.com/download</a> and sign in.</>,
        <>Open a terminal and run: <code>tailscale funnel --bg --tcp 443 tcp://localhost:18423</code></>,
        <>Run <code>tailscale funnel status</code> and copy the address (like <code>my-pc.tail1234.ts.net</code>).</>]} />
        : how === "relay" ? <Steps items={[<>On the server, run <code>tools/pip_relay.py</code> as a service (it needs a key file of 64 hex characters).</>,
          "In your router's settings, forward an outside port (e.g. 18423) to the server, port 18423.",
          "Give the server a public name (dynamic DNS), then choose \"A PIP relay on my home server\" in the next step and paste the key."]} />
        : <Steps items={["In your router's settings, forward an outside port (e.g. 18423) to this PC, port 18423.",
          "Find your public address (search 'what is my IP').", "Use port 18423 and turn TLS off in the next step."]} /> },
    { title: "Tell PIP the address", why: "PIP learns it the next time it's linked to this PC.", body: <AwayCard /> },
  ];
  return <Wizard open={open} onOpenChange={onOpenChange} title="Away from home" steps={steps} step={i} onStep={setI} onFinish={onDone} />;
}
