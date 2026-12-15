import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { CalendarAccount } from "../api/types";
import { Button } from "./ui/button";
import { Input, Label } from "./ui/primitives";
import { Wizard } from "./ui/wizard";
import { Checkbox } from "./ui/controls";

/** Walks through connecting Google, iCloud, or both, then the first sync. */
export function CalendarWizard({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const [step, setStep] = useState(0);
  const [provider, setProvider] = useState<"google" | "icloud">("google");
  const [clientId, setClientId] = useState("");
  const [secret, setSecret] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [account, setAccount] = useState<CalendarAccount | null>(null);
  const [picked, setPicked] = useState<string[]>([]);
  const [exportOn, setExportOn] = useState(true);
  const [result, setResult] = useState("");
  const [err, setErr] = useState("");

  useEffect(() => {
    let live = true;
    void api.calendarSync().then((s) => {
      if (live && s.google_client_id) setClientId(s.google_client_id);
    }).catch(() => undefined);
    return () => { live = false; };
  }, []);

  const connect = async () => {
    setErr("");
    try {
      if (provider === "google") {
        const { auth_url: url } = await api.startGoogle(clientId.trim(), secret.trim());
        window.open(url, "_blank", "noopener");
        for (let i = 0; i < 40; i++) {
          await new Promise((r) => setTimeout(r, 1500));
          const p = await api.googlePending();
          if (p.status === "ok") break;
          if (p.status === "error") throw new Error(p.error || "Google sign-in did not finish.");
        }
      } else {
        await api.connectIcloud(email.trim(), password);
      }
      const status = await api.calendarSync();
      const latest = status.accounts[status.accounts.length - 1];
      if (!latest) throw new Error("The account did not save.");
      setAccount(latest);
      setPicked(latest.calendars.filter((c) => c.selected).map((c) => c.remote_id));
      return true;
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Couldn't connect.");
      return false;
    }
  };

  const savePicks = async () => {
    if (!account) return false;
    await api.chooseCalendars(account.id, picked, exportOn);
    return true;
  };

  const run = async () => {
    const r = await api.syncCalendars();
    setResult(`${r.imported} event${r.imported === 1 ? "" : "s"} imported, ${r.exported} sent to your PIP calendar.`
      + (r.errors.length ? ` ${r.errors.join(", ")} needs another look.` : ""));
    return true;
  };

  return (
    <Wizard open={open} onOpenChange={onOpenChange} title="Connect a calendar" step={step} onStep={setStep} steps={[
      { title: "Your phone and this desk", why: "Events on your phone show up in PIP. Timed tasks go back on a calendar named PIP.",
        body: <p>PIP keeps planning on this PC. Google works on Android and iPhone. iCloud works on iPhone. You can connect both, one after the other.</p> },
      { title: "Which calendar?", body: <div className="flex gap-2">
        {(["google", "icloud"] as const).map((p) => (
          <Button key={p} variant={provider === p ? "primary" : "outline"} onClick={() => setProvider(p)}>
            {p === "google" ? "Google" : "iCloud"}</Button>))}
      </div> },
      { title: provider === "google" ? "Sign in with Google" : "Sign in with iCloud",
        why: provider === "google"
          ? "Create a Desktop OAuth client in Google Cloud and paste its client id. PIP never stores this in the repository."
          : "Use an app-specific password from appleid.apple.com. Not your normal Apple password.",
        canNext: provider === "google" ? clientId.trim().length > 8 : email.includes("@") && password.length >= 8,
        next: connect,
        nextLabel: "Connect",
        body: <div className="space-y-3">
          {provider === "google" ? <>
            <div><Label htmlFor="g-id">Client id</Label>
              <Input id="g-id" value={clientId} onChange={(e) => setClientId(e.target.value)} autoComplete="off" /></div>
            <div><Label htmlFor="g-secret">Client secret, if the client has one</Label>
              <Input id="g-secret" type="password" value={secret} onChange={(e) => setSecret(e.target.value)} autoComplete="off" /></div>
            <p className="text-muted">A browser window opens. Come back here when Google says you can close it.</p>
          </> : <>
            <div><Label htmlFor="ic-email">Apple ID email</Label>
              <Input id="ic-email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="off" /></div>
            <div><Label htmlFor="ic-pass">App-specific password</Label>
              <Input id="ic-pass" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="off" /></div>
          </>}
          {err && <p className="text-danger">{err}</p>}
        </div> },
      { title: "Which calendars should PIP read?",
        next: savePicks,
        body: <ul className="space-y-2">
          {(account?.calendars ?? []).map((c) => (
            <li key={c.remote_id}>
              <label className="flex items-center gap-2">
                <Checkbox checked={picked.includes(c.remote_id)} onChange={(checked: boolean) => setPicked((cur) =>
                  checked ? [...cur, c.remote_id] : cur.filter((id) => id !== c.remote_id))} />
                {c.name}</label></li>))}
          {(account?.calendars.length ?? 0) === 0 && <li className="text-muted">No calendars yet. Go back and connect again.</li>}
        </ul> },
      { title: "Write PIP items to your phone?",
        why: "Timed tasks and reminders go to a calendar named PIP. Your other calendars are only read.",
        next: savePicks,
        body: <label className="flex items-center gap-2">
          <Checkbox checked={exportOn} onChange={(checked: boolean) => setExportOn(checked)} />
          Keep a PIP calendar on this account</label> },
      { title: "First sync", next: run, nextLabel: "Sync now",
        body: <p>{result || "PIP will fetch events and send anything with a time."}</p> },
    ]} />
  );
}
