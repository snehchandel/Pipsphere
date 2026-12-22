import { Bot, Code2, Globe, Link2, Smartphone, Trash2, Webhook as WebhookIcon, Wifi } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import { lanUrlLabel } from "../lib/network";
import { useLive } from "../api/live";
import type { AppsInfo } from "../api/types";
import { Button } from "./ui/button";
import { Badge, Card, CardTitle } from "./ui/primitives";
import { AppWizard, AssistantWizard, PhoneWizard, WebhookWizard } from "./wizards";
import { PC } from "../lib/platform";

/* Settings > Connections: what can talk to PIP on this PC, and a wizard for each way to add one (ADR-042/043).
   Builders: docs/API.md. */

function ago(iso: string | null): string {
  if (!iso) return "never used";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  return s < 90 ? "used just now" : s < 5400 ? `used ${Math.round(s / 60)} min ago` : s < 129600 ? `used ${Math.round(s / 3600)} h ago`
    : `used ${new Date(iso).toLocaleDateString()}`;
}

type W = "" | "phone" | "app" | "assistant" | "webhook";

export function ConnectionsPanel() {
  const { run } = useLive();
  const [info, setInfo] = useState<AppsInfo | null>(null);
  const [w, setW] = useState<W>("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => { void api.apps().then(setInfo).catch(() => undefined); }, []);
  useEffect(() => { load(); }, [load]);
  const wiz = (k: W) => ({ open: w === k, onOpenChange: (o: boolean) => { setW(o ? k : ""); if (!o) load(); }, onDone: load });
  const lan = info?.lan;
  const tiles: [W, typeof Smartphone, string, string][] = [
    ["phone", Smartphone, "A phone", "Record meetings or send recordings from an iPhone or Android phone."],
    ["assistant", Bot, "An AI assistant", "Let Claude or another assistant search and summarise your meetings."],
    ["app", Code2, "Your own app", "An app or script you build, with its own key."],
    ["webhook", WebhookIcon, "A webhook", "Tell your own server when a meeting is ready."],
  ];
  return (
    <div className="space-y-5">
      <Card aria-label="Add a connection">
        <CardTitle aside={<a className="text-xs text-muted underline" href="/api/docs" target="_blank" rel="noreferrer">API reference</a>}>
          <span className="inline-flex items-center gap-2"><Link2 size={18} aria-hidden /> Connect something to Pipsphere</span></CardTitle>
        <p className="mb-3 text-sm text-muted">Each one gets its own key and only what you allow. Everything stays on your home network unless you set up Tailscale yourself.</p>
        <div className="grid gap-2 sm:grid-cols-2">
          {tiles.map(([k, Icon, title, hint]) => (
            <button key={k} type="button" onClick={() => setW(k)}
              className="flex items-start gap-3 rounded-xl bg-paper-2 px-4 py-3 text-left hover:bg-accent-soft">
              <Icon size={22} className="mt-0.5 shrink-0" aria-hidden />
              <span><span className="block font-semibold">{title}</span><span className="text-sm text-muted">{hint}</span></span>
            </button>))}
        </div>
      </Card>

      <Card aria-label="Connected">
        <CardTitle>Connected</CardTitle>
        {!info ? null : info.apps.length === 0 ? <p className="text-sm text-muted">Nothing connected yet.</p> : (
          <ul className="space-y-2">{info.apps.map((a) => (
            <li key={a.id} className="flex flex-wrap items-center gap-2 rounded-xl bg-paper-2 px-3 py-2">
              {a.kind === "phone" ? <Smartphone size={18} aria-hidden /> : <Bot size={18} aria-hidden />}
              <span className="font-semibold">{a.name}</span>
              <span className="text-xs text-muted">{ago(a.last_used_at)}</span>
              <span className="flex flex-wrap gap-1">{a.scopes.map((s) => <Badge key={s}>{s}</Badge>)}</span>
              <Button size="sm" variant="danger" className="ml-auto" onClick={async () => { await run(() => api.removeApp(a.id)); load(); }}>
                <Trash2 size={15} aria-hidden /> Remove</Button>
            </li>))}</ul>)}
        {(info?.webhooks.length ?? 0) > 0 && <div className="mt-4 space-y-1 border-t border-line pt-3">
          <p className="text-xs font-semibold text-muted">Webhooks</p>
          {info?.webhooks.map((h) => (
            <div key={h.id} className="flex items-center gap-2 text-xs">
              <span className="min-w-0 flex-1 truncate font-mono" title={h.url}>{h.url}</span>
              <span className="text-muted">{h.last_status ? `last ${h.last_status}` : h.last_error ?? "not sent yet"}</span>
              <button aria-label="Remove webhook" className="rounded p-1 text-muted hover:text-ink" onClick={async () => { await run(() => api.removeWebhook(h.id)); load(); }}>
                <Trash2 size={14} /></button></div>))}
        </div>}
      </Card>

      {lan && <Card aria-label="Home network">
        <CardTitle aside={<Badge tone={lan.enabled ? "ok" : "neutral"}>{lan.enabled ? "On" : "Off"}</Badge>}>
          <span className="inline-flex items-center gap-2"><Wifi size={18} aria-hidden /> Reachable on my home network</span></CardTitle>
        <p className="text-sm text-muted">Needed for phones and apps on other devices (connecting a phone turns it on). Every call needs a key;
          this {PC}'s own app stays private.</p>
        {lan.enabled && lan.urls.map((u) => <p key={u} className="mt-1 text-xs"><span className="text-muted">{lanUrlLabel(u)}: </span>
          <span className="font-mono">{u}</span></p>)}
        {lan.error && <p className="mt-1 text-sm text-danger">{lan.error}</p>}
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Button disabled={busy} onClick={async () => { setBusy(true); await run(() => api.setLan(!lan.enabled)); setBusy(false); load(); }}>
            {lan.enabled ? "Turn off" : "Turn on"}</Button>
          <span className="flex items-center gap-1 text-xs text-muted"><Globe size={15} aria-hidden /> Away from home: put Tailscale on this {PC} and the phone.</span>
        </div>
      </Card>}

      {w === "phone" && <PhoneWizard {...wiz("phone")} />}
      {w === "app" && <AppWizard {...wiz("app")} />}
      {w === "assistant" && <AssistantWizard {...wiz("assistant")} />}
      {w === "webhook" && <WebhookWizard {...wiz("webhook")} />}
    </div>
  );
}
