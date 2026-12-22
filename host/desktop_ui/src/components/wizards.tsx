import { Bot, Cable, Check, Copy, Globe, KeyRound, Laptop, Lightbulb, Loader2, Router, Server, Smartphone, TriangleAlert, Wifi } from "lucide-react";
import type { ReactNode } from "react";
import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { useLive } from "../api/live";
import type { AppsInfo, McpConfig, PairCode } from "../api/types";
import { copyText } from "../lib/copy";
import { isTailscaleUrl, lanUrlLabel } from "../lib/network";
import { cn } from "../lib/utils";
import { VoiceOffer } from "./VoiceOffer";
import { AwayCard, ConnectionCard, PairOverWifi } from "./DeviceCards";
import { Button } from "./ui/button";
import { Input, Label } from "./ui/primitives";
import { Choice, Steps, Wizard } from "./ui/wizard";
import type { WizardStep } from "./ui/wizard";
import { Checkbox } from "./ui/controls";
import { IS_MAC, PC } from "../lib/platform";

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
          {ok ? <Check size={16} aria-hidden /> : <Copy size={16} aria-hidden />}</Button>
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
  return <div className="flex items-start gap-3 rounded-2xl bg-ok-soft px-4 py-3 text-ok"><Check size={22} className="mt-0.5 shrink-0" aria-hidden />
    <div className="text-ink">{children}</div></div>;
}

/* ---- a phone ---------------------------------------------------------------------------------------------------- */
/* Every warning below is a problem met while connecting a real iPhone over Tailscale (firewall, certificate trust,
   the Home Screen icon's own storage, codes expiring, Shortcuts pasted with stray characters, notes saved as
   meetings, uploads lost with the connection). Keep them when changing the steps. */
function Watch({ title, children }: { title: string; children: ReactNode }) {
  return <div className="flex items-start gap-2 rounded-xl border border-danger-line bg-danger-soft px-3 py-2">
    <TriangleAlert size={18} className="mt-0.5 shrink-0 text-danger" aria-hidden />
    <div><b>{title}</b> <span className="text-ink-2">{children}</span></div></div>;
}
function Tip({ children }: { children: ReactNode }) {
  return <div className="flex items-start gap-2 rounded-xl bg-paper-2 px-3 py-2">
    <Lightbulb size={18} className="mt-0.5 shrink-0 text-muted" aria-hidden /><div className="text-ink-2">{children}</div></div>;
}

const PHONE_PROBLEMS: [string, ReactNode][] = [
  ["Safari: \"can't open the page\" or \"the server stopped responding\"",
    <>{IS_MAC ? "The Mac's firewall" : "Windows Firewall"} is blocking the phone (step 2), Tailscale is off on the phone, or this {PC} is asleep.</>],
  ["\"This connection is not private\"",
    <>Expected until the phone trusts this {PC} (step 4). Install the certificate and turn on full trust.</>],
  ["\"An access key is needed\"",
    <>You opened another page of Pipsphere. The phone's page is the address ending in <code>/phone/</code> (the plain address goes there too).</>],
  ["It asks for the code again",
    <>A Home Screen icon keeps its own connection, apart from Safari: connect once from inside the icon. Or the connection was
      removed in Settings › Apps &amp; phones: remove only the ones you no longer use.</>],
  ["The code doesn't work",
    <>Each code works once, for 10 minutes. Go back to step 2 and press <b>Show the QR code</b> for a new one.</>],
  ["Shortcut: \"the certificate is invalid\"",
    <>Shortcuts needs full trust: Settings › General › About › Certificate Trust Settings › turn on <b>Pipsphere on …</b>.</>],
  ["Shortcut: \"Invalid HTTP request received\"",
    <>A space or line break slipped into the URL or the header. Delete them and paste again with the <b>Copy</b> buttons on the phone page.</>],
  ["Share › a Pipsphere Shortcut does nothing, or \"XPC error received on message\"",
    <>The iPhone's share menu for Shortcuts got stuck: the Shortcut hangs before its first step and nothing reaches this {PC}.
      <b>Restart the iPhone</b>, then share again. If it still hangs, set the Shortcut's <b>If there's no input</b> to
      <b>Ask For › Files</b> and run it from the Home Screen, or use <b>Choose a file</b> on the phone page.</>],
  ["A voice note was saved as a meeting",
    <>On the phone page pick <b>Voice note</b> before recording. A Shortcut's URL must end in <code>/notes/import</code>, not <code>/meetings/import</code>.</>],
  ["The connection dropped while sending",
    <>Nothing half-made is saved on this {PC}, so just send it again. The phone page keeps an unsent note with <b>Send again</b> and
      <b>Save to phone</b>. In a Shortcut, add <b>Save File</b> before sending so a copy stays on the phone. Live meetings
      reconnect by themselves and send what was recorded while offline (up to 10 minutes).</>],
  ["Recording stopped when the phone locked",
    <>A web page and a Shortcut's <b>Record Audio</b> only record while the screen is on: locking the phone stops the
      microphone. The phone page notices, keeps what it had and records again when you unlock, but the locked part is lost.
      To record with the phone locked or in a pocket, use <b>Voice Memos</b> (it keeps recording; the Action Button can start
      it), then <b>Share › Pipsphere voice note</b> or <b>Pipsphere meeting</b> (the phone page shows how to make both).</>],
  ["Works at home, not away",
    <>Use the Tailscale address (100.x), not the home one (192.168.x). Only one VPN runs on an iPhone at a time: another VPN or
      ad-blocker app can switch Tailscale off. Turn on <b>VPN On Demand</b> in the Tailscale app.</>],
];

export function PhoneWizard({ open, onOpenChange, onDone }: Open) {
  const { run } = useLive();
  const [i, setI] = useState(0);
  const [name, setName] = useState("My phone");
  const [where, setWhere] = useState<"home" | "anywhere">("anywhere");
  const [info, setInfo] = useState<AppsInfo | null>(null);
  const [code, setCode] = useState<PairCode | null>(null);
  const [os, setOs] = useState("iphone");
  const [paired, setPaired] = useState<string | null>(null);
  const before = useRef<Set<string>>(new Set());
  useEffect(() => { void api.apps().then(setInfo).catch(() => undefined); }, []);
  useEffect(() => { // waiting for the phone: a new phone key appears in the list
    if (!open || i < 2 || paired) return;
    const t = window.setInterval(() => void api.apps().then((a) => {
      const fresh = a.apps.find((x) => x.kind === "phone" && !before.current.has(x.id));
      if (fresh) setPaired(fresh.name);
    }).catch(() => undefined), 1500);
    return () => window.clearInterval(t);
  }, [open, i, paired]);

  const urls = code?.lan.urls ?? info?.lan.urls ?? [];
  const tsUrl = urls.find(isTailscaleUrl);
  const homeUrl = urls.find((u) => !isTailscaleUrl(u));
  const base = (where === "anywhere" ? tsUrl : homeUrl) ?? urls[0] ?? "";
  const link = code?.links.find((l) => base && l.startsWith(base)) ?? code?.links[0];
  const port = code?.lan.port ?? info?.lan.port ?? 18424;
  const windows = !IS_MAC;
  const rule = `Pipsphere phones (${port})`;
  const firewall = `Remove-NetFirewallRule -DisplayName "${rule}" -ErrorAction SilentlyContinue; New-NetFirewallRule -DisplayName "${rule}" `
    + `-Direction Inbound -Protocol TCP -LocalPort ${port} -RemoteAddress ${where === "anywhere" ? "LocalSubnet,100.64.0.0/10" : "LocalSubnet"} `
    + "-Action Allow -Profile Any";

  const steps: WizardStep[] = [
    { title: "Where will you use your phone?", why: `Your phone records or sends recordings; this ${PC} transcribes and summarises them. Nothing goes to the cloud.`,
      body: <div className="space-y-3">
        <div role="radiogroup" className="space-y-2">
          <Choice selected={where === "anywhere"} onClick={() => setWhere("anywhere")} icon={<Globe size={22} />} title="Anywhere"
            hint={`At home, at work, on mobile data. Needs Tailscale (free) on this ${PC} and on the phone, signed in to the same account.`}
            badge={tsUrl ? "Tailscale is on" : undefined} />
          <Choice selected={where === "home"} onClick={() => setWhere("home")} icon={<Wifi size={22} />} title="Only at home"
            hint={`The phone must be on the same Wi-Fi as this ${PC}.`} />
        </div>
        {where === "anywhere" && !tsUrl && <Watch title={`This ${PC} isn't on Tailscale yet.`}>Install Tailscale from tailscale.com, sign in,
          then sign in to the Tailscale app on the phone with the same account. Open this wizard again afterwards.</Watch>}
        <Tip>This {PC} must be on, awake and running Pipsphere whenever the phone sends something. Check its sleep settings.</Tip>
        <div><Label htmlFor="pw-name">Call this phone</Label><Input id="pw-name" value={name} onChange={(e) => setName(e.target.value)} /></div>
      </div> },
    { title: windows ? "Let the phone through Windows Firewall" : `Let the phone reach this ${PC}`,
      why: windows ? "Windows blocks connections from other devices until a rule allows them. One time only."
        : "Your Mac may ask once before it accepts connections from other devices.",
      body: windows ? <div className="space-y-3">
        <Steps items={[<>Click <b>Start</b>, type <b>PowerShell</b>, right-click it and choose <b>Run as administrator</b>.</>,
          "Copy this command, paste it there and press Enter:"]} />
        <CopyBox label="Firewall rule (only your home network and your Tailscale devices)" value={firewall} />
        <Watch title="Skipped this?">The phone then says "can't open the page" or "the server stopped responding", even though
          everything else is right. Running the command again is harmless: it replaces the rule.</Watch>
      </div> : <Tip>If macOS asks whether Pipsphere may accept incoming connections, choose <b>Allow</b>.</Tip>,
      nextLabel: "Show the QR code",
      next: async () => {
        const a = await run(() => api.apps());
        before.current = new Set((a?.apps ?? []).map((x) => x.id));
        const r = await run(() => api.pairCode(name.trim() || "Phone", "phone"));
        if (!r) return false;
        setCode(r);
      } },
    { title: "Scan this with your phone", why: "Open the camera, point it at the code and tap the link. The page opens in Safari.",
      body: code && link ? <div className="space-y-3">
        <img src={api.qrUrl(link)} alt="QR code for your phone" className="mx-auto h-56 w-56 rounded-2xl border border-line bg-surface p-2" />
        <p className="text-center text-muted">Or open the address below and type <b className="tabular tracking-widest">{code.code}</b>
          {" "}(works once, for 10 minutes).</p>
        {base && <CopyBox label={lanUrlLabel(base)} value={`${base}/phone/`} />}
        {code.lan.error && <p className="text-danger">{code.lan.error}</p>}
        {where === "anywhere" && <Watch title="Tailscale must be on on the phone.">Open the Tailscale app and check it says Connected.
          Turn on VPN On Demand so it stays on; another VPN or ad-blocker app can switch it off.</Watch>}
        <Watch title="Want Pipsphere on the Home Screen?">Add it from Safari after connecting, then open the icon and connect once
          more inside it with a new code. The icon keeps its own connection, apart from Safari.</Watch>
      </div> : <Loader2 className="animate-spin" aria-hidden /> },
    { title: `Trust this ${PC} (one time)`, why: "Live recording and Shortcuts only work over a connection the phone fully trusts. Pipsphere's certificate only covers your own devices.",
      body: <div className="space-y-3"><Tabs tabs={[["iphone", "iPhone"], ["android", "Android"]]} value={os} onChange={setOs} />
        {os === "iphone" ? <Steps items={[
          <>In Safari open <code>{base ? `${base}/phone/pip-ca.crt` : "the Pipsphere page › Download the certificate"}</code> and tap <b>Allow</b>.</>,
          <>Open <b>Settings › General › VPN &amp; Device Management</b>, tap <b>Pipsphere on …</b>, then <b>Install</b>.</>,
          <>Open <b>Settings › General › About › Certificate Trust Settings</b> (at the bottom) and turn on <b>Pipsphere on …</b>.</>,
          "Go back to the Pipsphere page and reload it: no more warning."]} />
          : <Steps items={["On the Pipsphere page, tap Download the certificate.",
            <>Open <b>Settings › Security › Encryption &amp; credentials › Install a certificate › CA certificate</b>, pick the file.</>,
            "Go back to the Pipsphere page and reload it."]} />}
        <Watch title="Don't stop at installing.">Safari's "visit this website anyway" only hides the warning. Without full trust
          (step 3) Shortcuts says "the certificate is invalid" and live recording can't start.</Watch>
        <Tip>The certificate only works for your home network and Tailscale addresses, so it can't be used to impersonate other sites.</Tip>
      </div> },
    { title: paired ? "Your phone is connected" : "Waiting for your phone…",
      why: paired ? undefined : "The phone connects by itself once the code is entered on the Pipsphere page.",
      body: <div className="space-y-3">
        {paired ? <Done><b>{paired}</b> is connected. On the phone page choose <b>Meeting</b> or <b>Voice note</b>, then record or send a file.</Done>
          : <p className="flex items-center gap-2 text-muted"><Loader2 size={18} className="animate-spin" aria-hidden />
            Nothing yet. If the page didn't open, see "If something goes wrong" on the next step.</p>}
        <p className="font-semibold">Send straight from the phone with Shortcuts (no page, no code)</p>
        <Steps items={[
          <>On the phone page open <b>Send from other apps › iPhone</b>.</>,
          <><b>Pipsphere note</b>: Record Audio, then Get Contents of URL to the <code>…/notes/import</code> address. Saved in Notes.</>,
          <><b>Pipsphere meeting</b>: share a Voice Memos recording to the <code>…/meetings/import</code> address. Saved in Meetings.</>,
          <>Paste the URL, the header name <code>Authorization</code> and its value with the page's <b>Copy</b> buttons, never by typing.</>]} />
        <Watch title="Locking the phone stops the recording.">The phone page and a Shortcut's Record Audio only record with the
          screen on. To lock the phone or put it away, record in <b>Voice Memos</b> and share it to Pipsphere afterwards.</Watch>
        <Tip>Recording a meeting? Record it in Voice Memos and share it: it records with the screen locked, and the recording stays on the phone even if sending fails.</Tip>
      </div>,
      nextLabel: "Next" },
    { title: "If something goes wrong", why: "What the phone says, and what fixes it.", hideBack: false,
      body: <dl className="space-y-2">{PHONE_PROBLEMS.map(([what, fix]) => (
        <div key={what} className="rounded-xl border border-line px-3 py-2"><dt className="font-semibold">{what}</dt>
          <dd className="mt-0.5 text-ink-2">{fix}</dd></div>))}</dl>,
      nextLabel: "Done" },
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
    { title: "Where does the app run?", why: `Phone and tablet apps pair with a short code; a script on this ${PC} gets a key.`,
      body: <div role="radiogroup" className="space-y-2">
        <Choice selected={where === "device"} onClick={() => setWhere("device")} icon={<Smartphone size={22} />} title="On a phone, tablet or another computer"
          hint="Your app asks for a code once and gets its own key." />
        <Choice selected={where === "pc"} onClick={() => setWhere("pc")} icon={<Laptop size={22} />} title={`On this ${PC}`}
          hint="A script or tool: copy a key into it." />
        <div className="pt-2"><Label htmlFor="aw-name">Name</Label><Input id="aw-name" value={name} onChange={(e) => setName(e.target.value)} /></div>
      </div> },
    { title: "What may it do?", why: "Tick only what the app needs. Settings and the PIP board are never open to apps.",
      body: <div className="space-y-2">{Object.entries(info?.scopes ?? {}).map(([s, what]) => (
        <label key={s} className="flex items-start gap-2"><Checkbox label={s} checked={scopes.includes(s)} onChange={() => toggle(s)} />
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
      ? { title: "Copy the key", why: "Pipsphere shows it only now - it keeps just a fingerprint.", hideBack: true,
        body: <div><CopyBox label="Access key" value={key} />
          <CopyBox label="Try it" value={`curl -H "Authorization: Bearer ${key}" http://127.0.0.1:18421/api/v1/meetings`} />
          <p className="mt-3 text-xs text-muted">The full API: <a className="underline" href="/api/docs" target="_blank" rel="noreferrer">API reference</a> · docs/API.md</p></div> }
      : { title: "Enter this in your app", why: "Your app sends the code to Pipsphere once and gets its own key back.", hideBack: true,
        body: code ? <div className="space-y-2">
          <p className="text-center"><span className="tabular rounded-xl bg-paper-2 px-4 py-2 text-2xl font-extrabold tracking-[0.2em]">{code.code}</span></p>
          <p className="text-center text-xs text-muted">Works once, for 10 minutes.</p>
          {code.lan.urls.map((u) => <CopyBox key={u} label={lanUrlLabel(u)} value={u} />)}
          <p className="text-xs text-muted">The app calls <code>POST /api/v1/pair</code> with the code (docs/API.md). From outside your home: use Tailscale on the {PC} and the phone.</p>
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
    { title: "Which assistant?", why: `Pipsphere lets an AI assistant search your meetings, read summaries and start a recording - on this ${PC}.`,
      body: <div role="radiogroup" className="space-y-2">
        <Choice selected={client === "desktop"} onClick={() => setClient("desktop")} icon={<Bot size={22} />} title="Claude Desktop" hint={`The Claude app on this ${PC}.`} />
        <Choice selected={client === "code"} onClick={() => setClient("code")} icon={<Bot size={22} />} title="Claude Code" hint="Claude in a terminal or your code editor." />
        <Choice selected={client === "other"} onClick={() => setClient("other")} icon={<Bot size={22} />} title="Another assistant" hint="Anything that speaks MCP over HTTP." />
      </div> },
    { title: "How much may it do?", why: "By default the assistant can do what this app can. You can limit it to reading meetings.",
      body: <div role="radiogroup" className="space-y-2">
        <Choice selected={!limit} onClick={() => setLimit(false)} icon={<Check size={22} />} title="Everything" hint="Meetings, recording, tasks and the calendar." />
        <Choice selected={limit} onClick={() => setLimit(true)} icon={<KeyRound size={22} />} title="Only read my meetings" hint="Pipsphere makes a key that can only read." />
      </div>,
      next: async () => {
        if (limit && !key) {
          const r = await run(() => api.addApp(client === "desktop" ? "Claude Desktop" : client === "code" ? "Claude Code" : "AI assistant", ["meetings:read"]));
          if (!r) return false;
          setKey(r.key);
        }
      } },
    { title: "Add Pipsphere to the assistant", why: "Copy, paste, restart the assistant. That's it.",
      body: !cfg ? <Loader2 className="animate-spin" aria-hidden /> : client === "desktop" ? <div>
        <Steps items={[<>In Claude Desktop: <b>Settings › Developer › Edit Config</b>.</>, "Paste this into the file (keep any servers already there), save.", "Quit Claude Desktop and open it again."]} />
        <CopyBox label="claude_desktop_config.json" value={JSON.stringify(stdio, null, 1)} /></div>
        : client === "code" ? <div><Steps items={["Open a terminal.", "Run this command once."]} />
          <CopyBox label="Command" value={key ? `${cfg.claude_code} --header "Authorization: Bearer ${key}"` : cfg.claude_code} /></div>
          : <div><Steps items={["In your assistant's MCP settings, add a server of type HTTP.", "Use this address" + (key ? " and send the key as a Bearer token." : ".")]} />
            <CopyBox label="MCP address" value={cfg.url} />{key && <CopyBox label="Key" value={key} />}</div> },
    { title: "Try it", hideBack: true, body: <Done>Ask your assistant: <i>"What did we decide in my last meeting?"</i> or <i>"Start recording a meeting on my {PC}."</i>
      Pipsphere has to be running. Remove access any time in Settings › Connections.</Done> },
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
    { title: "Where should Pipsphere send updates?", why: "Your own server gets a short message when something happens to a meeting (no meeting content).",
      body: <div><Label htmlFor="wh-url">Address (https://…)</Label><Input id="wh-url" value={url} placeholder="https://example.com/pip" onChange={(e) => setUrl(e.target.value)} /></div>,
      canNext: /^https?:\/\/./.test(url.trim()) },
    { title: "Which events?", body: <div className="space-y-2">{Object.entries(info?.events ?? {}).map(([e, what]) => (
      <label key={e} className="flex items-start gap-2"><Checkbox label={e} checked={events.includes(e)} onChange={() => toggle(e)} />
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
  const pairStep: WizardStep = { title: `Pair this ${PC}`, why: `PIP is on your Wi-Fi now. Let this ${PC} use it.`,
    body: paired ? <Done>Paired. PIP and this app now find each other on your Wi-Fi.</Done> : <div>
      {onPip([<>On PIP: hold <b>BOOT</b> for a second on the home screen.</>, <>Click <b>KEY</b> until <b>Pair a PC</b> is highlighted, then hold <b>KEY</b>.</>,
        "Type the code and the address PIP shows:"])}
      <PairOverWifi onDone={() => setPaired(true)} /></div> };
  const steps: WizardStep[] = [
    { title: "How do you want to connect PIP?", why: "Pick one. You can add another way later.",
      body: <div role="radiogroup" className="space-y-2">
        <Choice selected={how === "usb"} onClick={() => setHow("usb")} icon={<Cable size={22} />} title="USB cable" badge="Easiest"
          hint={`Plug PIP into this ${PC}. Then you can give it your Wi-Fi from here.`} />
        <Choice selected={how === "phone"} onClick={() => setHow("phone")} icon={<Smartphone size={22} />} title="Wi-Fi with my phone"
          hint="No cable: PIP shows a QR code, your phone tells it your home Wi-Fi. (Not for the phone's own hotspot: add that from this app.)" />
        <Choice selected={how === "wps"} onClick={() => setHow("wps")} icon={<Router size={22} />} title="My router's WPS button"
          hint="If your router has a WPS button." />
        <Choice selected={how === "pair"} onClick={() => setHow("pair")} icon={<Wifi size={22} />} title="PIP is already on my Wi-Fi"
          hint={`Just pair this ${PC} with the code PIP shows.`} />
      </div> },
    ...(how === "usb" ? [
      { title: linked ? "PIP is connected" : "Plug PIP in", why: "Use a USB-C cable that carries data (not a charge-only cable).",
        body: linked ? <Done>PIP is connected over USB. Next: give it your Wi-Fi so it works without the cable.</Done>
          : <p className="flex items-center gap-2 text-muted"><Loader2 size={18} className="animate-spin" aria-hidden /> Waiting for PIP…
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
    { title: "Give PIP a voice (optional)", why: "For spoken wake-up alarms, reminders and answers on PIP's speaker. Without a voice PIP chimes and shows the text.",
      body: <VoiceOffer keep why="PIP speaks through its own speaker; the voice runs on this computer." /> },
  ];
  return <Wizard open={open} onOpenChange={onOpenChange} title="Connect a PIP" steps={steps} step={i} onStep={setI} onFinish={onDone} />;
}

/* ---- PIP away from home ------------------------------------------------------------------------------------------ */
export function AwayWizard({ open, onOpenChange, onDone }: Open) {
  const [i, setI] = useState(0);
  const [how, setHow] = useState<"tailscale" | "router" | "relay">("tailscale");
  const steps: WizardStep[] = [
    { title: "Use PIP on another Wi-Fi", why: `At the office or on your phone's hotspot, PIP calls this ${PC} over the internet - encrypted end to end. This ${PC} has to be on.`,
      body: <div role="radiogroup" className="space-y-2">
        <Choice selected={how === "tailscale"} onClick={() => setHow("tailscale")} icon={<Globe size={22} />} title="Tailscale Funnel" badge="Recommended"
          hint={`A free app gives this ${PC} a secure public address. No router settings.`} />
        <Choice selected={how === "router"} onClick={() => setHow("router")} icon={<Router size={22} />} title="A port on my router"
          hint="For people who manage their router." />
        <Choice selected={how === "relay"} onClick={() => setHow("relay")} icon={<Server size={22} />} title="My home server"
          hint={`An always-on server runs the PIP relay. This ${PC} can be anywhere too.`} />
      </div> },
    { title: how === "tailscale" ? "Set up Tailscale" : how === "relay" ? "Set up the relay" : "Open a port on your router",
      body: how === "tailscale" ? <Steps items={[<>Install Tailscale from <a className="underline" href="https://tailscale.com/download" target="_blank" rel="noreferrer">tailscale.com/download</a> and sign in.</>,
        <>Open a terminal and run: <code>tailscale funnel --bg --tcp 443 tcp://localhost:18423</code></>,
        <>Run <code>tailscale funnel status</code> and copy the address (like <code>my-pc.tail1234.ts.net</code>).</>]} />
        : how === "relay" ? <Steps items={[<>On the server, run <code>tools/pip_relay.py</code> as a service (it needs a key file of 64 hex characters).</>,
          "In your router's settings, forward an outside port (e.g. 18423) to the server, port 18423.",
          "Give the server a public name (dynamic DNS), then choose \"A PIP relay on my home server\" in the next step and paste the key."]} />
        : <Steps items={[`In your router's settings, forward an outside port (e.g. 18423) to this ${PC}, port 18423.`,
          "Find your public address (search 'what is my IP').", "Use port 18423 and turn TLS off in the next step."]} /> },
    { title: "Tell PIP the address", why: `PIP learns it the next time it's linked to this ${PC}.`, body: <AwayCard /> },
  ];
  return <Wizard open={open} onOpenChange={onOpenChange} title="Away from home" steps={steps} step={i} onStep={setI} onFinish={onDone} />;
}
