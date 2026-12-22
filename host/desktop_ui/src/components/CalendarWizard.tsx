import { CalendarDays, CalendarRange, Check, ExternalLink } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import type { CalendarAccount } from "../api/types";
import { Input, Label } from "./ui/primitives";
import { Choice, Steps, Wizard } from "./ui/wizard";
import type { WizardStep } from "./ui/wizard";
import { Checkbox } from "./ui/controls";
import { PC } from "../lib/platform";

/* Connecting a calendar (ADR-077). The simple way is the calendar's private link: copy, paste, done, read only. iCloud
   uses an app-specific password and works both ways. A Google sign-in that also writes needs the user's own Google
   Cloud client, so it is a small link for people who want exactly that. */

type Kind = "google" | "outlook" | "icloud" | "other" | "google-both";

const LINK_HELP: Partial<Record<Kind, { open?: string; openLabel?: string; steps: string[] }>> = {
  google: { open: "https://calendar.google.com/calendar/u/0/r/settings", openLabel: "Open Google Calendar settings", steps: [
    "On the left, under \"Settings for my calendars\", click your calendar's name.",
    "Scroll to \"Integrate calendar\", near the bottom.",
    "Copy \"Secret address in iCal format\" and paste it here."] },
  outlook: { open: "https://outlook.live.com/calendar/0/options/calendar/SharedCalendars", openLabel: "Open Outlook calendar settings", steps: [
    "Under \"Publish a calendar\", choose the calendar and \"Can view all details\", then Publish.",
    "Copy the ICS link (not the HTML one) and paste it here."] },
  other: { steps: [
    "In your calendar's sharing settings, look for an iCal, ICS or \"subscribe\" address.",
    "Copy it and paste it here. It starts with https:// or webcal://."] },
};

export function CalendarWizard({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const [step, setStep] = useState(0);
  const [kind, setKind] = useState<Kind>("google");
  const [link, setLink] = useState("");
  const [clientId, setClientId] = useState("");
  const [secret, setSecret] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [account, setAccount] = useState<CalendarAccount | null>(null);
  const [picked, setPicked] = useState<string[]>([]);
  const [exportOn, setExportOn] = useState(true);
  const [err, setErr] = useState("");
  const help = LINK_HELP[kind];
  const choose = (k: Kind) => { setKind(k); setErr(""); };

  const connect = async () => {
    setErr("");
    try {
      const before = new Set((await api.calendarSync()).accounts.map((a) => a.id));
      if (help) {
        await api.connectCalendarLink(link.trim());
        setLink("");
      } else if (kind === "icloud") {
        await api.connectIcloud(email.trim(), password);
        setPassword("");
      } else {
        const { auth_url: url } = await api.startGoogle(clientId.trim(), secret.trim());
        window.open(url, "_blank", "noopener");
        let ok = false;
        for (let i = 0; i < 80 && !ok; i++) {
          await new Promise((r) => setTimeout(r, 1500));
          const p = await api.googlePending();
          if (p.status === "error") throw new Error(p.error || "Google sign-in did not finish.");
          ok = p.status === "ok";
        }
        if (!ok) throw new Error("Google sign-in did not finish. Try again.");
      }
      const accounts = (await api.calendarSync()).accounts;
      const got = accounts.find((a) => !before.has(a.id)) ?? accounts.find((a) => a.label === email.trim()) ?? accounts[accounts.length - 1];
      if (!got) throw new Error("The calendar did not save. Try again.");
      setAccount(got);
      setPicked(got.calendars.filter((c) => c.selected).map((c) => c.remote_id));
      return true;
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Couldn't connect.");
      return false;
    }
  };

  const save = async () => {
    if (!account) return false;
    try {
      await api.chooseCalendars(account.id, picked, exportOn);
      void api.syncCalendars().catch(() => undefined);  // the list in Settings shows how it went
      return true;
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Couldn't save.");
      return false;
    }
  };

  const steps: WizardStep[] = [
    { title: "Which calendar do you use?", why: "Its events appear in Pipsphere next to your tasks.",
      body: <div role="radiogroup" aria-label="Calendar" className="space-y-2">
        <Choice selected={kind === "google" || kind === "google-both"} onClick={() => choose("google")} icon={<CalendarDays size={20} aria-hidden />} title="Google" hint="Copy one link from Google Calendar" />
        <Choice selected={kind === "outlook"} onClick={() => choose("outlook")} icon={<CalendarDays size={20} aria-hidden />} title="Outlook" hint="Copy one link from Outlook on the web" />
        <Choice selected={kind === "icloud"} onClick={() => choose("icloud")} icon={<CalendarDays size={20} aria-hidden />} title="iCloud" hint="Reads your calendars and can add your tasks to them" />
        <Choice selected={kind === "other"} onClick={() => choose("other")} icon={<CalendarRange size={20} aria-hidden />} title="Another calendar" hint="Anything with an iCal (.ics) link" />
      </div> },
    help ? {
      title: "Paste your calendar's private link", nextLabel: "Connect", canNext: link.trim().length > 10, next: connect,
      body: <div className="space-y-4">
        {help.open && <a href={help.open} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 font-semibold text-accent-ink underline">
          {help.openLabel} <ExternalLink size={15} aria-hidden /></a>}
        <Steps items={help.steps} />
        <div><Label htmlFor="cal-link">Private link</Label>
          <Input id="cal-link" type="password" value={link} autoComplete="off" spellCheck={false} placeholder="https://…/basic.ics"
            onChange={(e) => setLink(e.target.value)} /></div>
        {err && <p role="alert" className="text-danger">{err}</p>}
        <p className="text-xs text-muted">Pipsphere only reads this calendar. Anyone with the link can read it too, so it is kept like a password on this {PC}.
          {kind === "outlook" && " A work or school account may not allow publishing."}</p>
        {kind === "google" && <p className="text-xs text-muted">Want Pipsphere to add your tasks to Google too?{" "}
          <button type="button" className="font-semibold text-ink underline" onClick={() => choose("google-both")}>Set up two-way sync</button> (advanced: needs your own Google Cloud client).</p>}
      </div> }
      : {
        title: kind === "icloud" ? "Sign in with iCloud" : "Two-way sync with Google",
        why: kind === "icloud" ? "Use an app-specific password, not your normal Apple password." : "Advanced. Google asks for a client of your own.",
        nextLabel: "Connect", next: connect,
        canNext: kind === "icloud" ? email.includes("@") && password.length >= 8 : clientId.trim().length > 8,
        body: <div className="space-y-3">
          {kind === "icloud" ? <>
            <p>Make one at <a className="underline" href="https://account.apple.com" target="_blank" rel="noreferrer">account.apple.com</a>: Sign-In and Security › App-Specific Passwords.</p>
            <div><Label htmlFor="ic-email">Apple Account email</Label>
              <Input id="ic-email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="off" /></div>
            <div><Label htmlFor="ic-pass">App-specific password</Label>
              <Input id="ic-pass" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="off" /></div>
          </> : <>
            <Steps items={["In Google Cloud, make a project and turn on the Google Calendar API.",
              "Create an OAuth client of the type \"Desktop app\".", "Paste its client id and secret here. A browser window opens to sign in."]} />
            <div><Label htmlFor="g-id">Client id</Label>
              <Input id="g-id" value={clientId} onChange={(e) => setClientId(e.target.value)} autoComplete="off" /></div>
            <div><Label htmlFor="g-secret">Client secret</Label>
              <Input id="g-secret" type="password" value={secret} onChange={(e) => setSecret(e.target.value)} autoComplete="off" /></div>
            <button type="button" className="text-xs font-semibold text-ink underline" onClick={() => choose("google")}>Use the simple link instead</button>
          </>}
          {err && <p role="alert" className="text-danger">{err}</p>}
        </div> },
    help ? {
      title: "Connected", hideBack: true,
      body: <p className="flex items-start gap-2"><Check size={18} className="mt-0.5 shrink-0 text-ok" aria-hidden />
        <span><b>{account?.label}</b> now shows on Today, Upcoming and Calendar. Pipsphere reads it again every 10 minutes while it is open.</span></p> }
      : {
        title: "Which calendars should Pipsphere show?", hideBack: true, next: save, nextLabel: "Done",
        body: <div className="space-y-4">
          <ul className="space-y-2">
            {(account?.calendars ?? []).map((c) => (
              <li key={c.remote_id}><label className="flex items-center gap-2">
                <Checkbox checked={picked.includes(c.remote_id)} onChange={(checked: boolean) => setPicked((cur) =>
                  checked ? [...cur, c.remote_id] : cur.filter((id) => id !== c.remote_id))} />{c.name}</label></li>))}
          </ul>
          <label className="flex items-start gap-2 border-t border-line pt-4">
            <Checkbox checked={exportOn} onChange={(checked: boolean) => setExportOn(checked)} />
            <span>Also put my timed tasks and reminders in a calendar named <b>Pipsphere</b>. Your other calendars are only read.</span></label>
          {err && <p role="alert" className="text-danger">{err}</p>}
        </div> },
  ];
  return (
    <Wizard open={open} onOpenChange={onOpenChange} title="Connect a calendar" step={step} onStep={(n) => { setErr(""); setStep(n); }} steps={steps} />
  );
}
