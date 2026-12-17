import ChatView from "./views/ChatView";
import { useEffect, useState } from "react";
import { Navigate, Route, Routes, useNavigate } from "react-router-dom";
import { api } from "./api/client";
import { useLive, usePip } from "./api/live";
import { AppShell, navFor } from "./components/AppShell";
import { Onboarding } from "./components/Onboarding";
import AlarmsView from "./views/AlarmsView";
import CalendarView from "./views/CalendarView";
import DeviceView from "./views/DeviceView";
import FocusView from "./views/FocusView";
import MeetingChatView from "./views/MeetingChatView";
import MeetingsView from "./views/MeetingsView";
import NotesView from "./views/NotesView";
import SettingsView from "./views/SettingsView";
import TasksView from "./views/TasksView";
import RemindersView from "./views/RemindersView";
import PlanView from "./views/PlanView";
import FolderView from "./views/FolderView";
import TodayView from "./views/TodayView";
import UpcomingView from "./views/UpcomingView";
import VoiceView from "./views/VoiceView";
import { TextMenu } from "./components/TextMenu";

function isTyping(t: EventTarget | null): boolean {
  const el = t as HTMLElement | null;
  return !!el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable);
}

export default function App() {
  const nav = useNavigate();
  const { state, run } = useLive();
  const pip = usePip();
  const [setup, setSetup] = useState<"unknown" | "show" | "done">("unknown");
  useEffect(() => { // first run: the setup wizard (Settings can start it again)
    void api.setup().then((s) => setSetup(s.done ? "done" : "show")).catch(() => setSetup("done"));
    const again = () => setSetup("show");
    window.addEventListener("pip:setup", again);
    return () => window.removeEventListener("pip:setup", again);
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (setup === "show") return;
      const views = navFor(pip.known);
      // Ctrl+1-9 switch views anywhere (DESIGN v3 §7); bare digits too, but never while typing
      if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && /^[1-9]$/.test(e.key)) {
        const v = views[Number(e.key) - 1];
        if (v) { e.preventDefault(); nav(v.to); }
        return;
      }
      if (e.ctrlKey || e.metaKey || e.altKey || isTyping(e.target)) return;
      const idx = /^[1-9]$/.test(e.key) ? Number(e.key) - 1 : -1;
      if (idx >= 0 && idx < views.length) {
        nav(views[idx].to);
      } else if (e.code === "Space") {
        e.preventDefault();
        void run(() => api.timer(state?.timer.state === "RUNNING" ? "pause" : "start"));
      } else if (e.key === "n" || e.key === "N") {
        e.preventDefault();
        nav("/voice");
        window.setTimeout(() => document.getElementById("dump-text")?.focus(), 50);
      } else if ((e.key === "s" || e.key === "S") && state?.active_step_id) {
        e.preventDefault();
        nav("/focus?split=1");
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [nav, run, state?.timer.state, state?.active_step_id, setup, pip.known]);

  return (
    <AppShell>
      <TextMenu />
      {setup === "show" && <Onboarding onFinish={() => setSetup("done")} />}
      <Routes>
        <Route path="/" element={<TodayView />} />
        <Route path="/upcoming" element={<UpcomingView />} />
        <Route path="/calendar" element={<CalendarView />} />
        <Route path="/notes/:id" element={<NotesView />} />
        <Route path="/notes" element={<NotesView />} />
        <Route path="/tasks" element={<TasksView />} />
        <Route path="/reminders" element={<RemindersView />} />
        <Route path="/folders/:id" element={<FolderView />} />
        <Route path="/voice" element={<VoiceView />} />
        <Route path="/focus" element={<FocusView />} />
        <Route path="/plan" element={<PlanView />} />
        <Route path="/review" element={<Navigate to="/plan" replace />} />
        <Route path="/meetings" element={<MeetingsView />} />
        <Route path="/meetings/ask" element={<MeetingChatView />} />
        <Route path="/meetings/ask/:id" element={<MeetingChatView />} />
        <Route path="/chat/:id" element={<ChatView />} />
        <Route path="/alarms" element={<AlarmsView />} />
        <Route path="/device" element={<DeviceView />} />
        <Route path="/settings" element={<SettingsView />} />
        <Route path="*" element={<TodayView />} />
      </Routes>
    </AppShell>
  );
}
