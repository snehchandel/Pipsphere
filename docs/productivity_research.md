# Productivity research: what would make PIP more useful

December 2026. This doc looks at well-regarded productivity and ADHD-support methods and the research behind them.
It compares them with what PIP already does and recommends what to build next. Only features and principles were
taken: no other product's look, names or branding. ADR-055 records what was built.

**Effort:** S = a day or less, M = a few days, L = a week or more, or a firmware change that needs a hardware check.

## Top picks (built in this round)

| # | Idea | Effort | Status |
|---|---|---|---|
| 1 | End-of-day shutdown ritual on the PC | M | **Built:** Review → *Shut down today* |
| 2 | Weekly review, with the parked inbox emptied | M | **Built:** Review → *Weekly review* |
| 3 | "Stuck?" moves: the next smallest step | S | **Built:** the *Stuck?* card on Focus |
| 4 | Progress without streaks or guilt | S | **Built:** Review → *Progress*, and in the weekly review |

### 1. End-of-day shutdown ritual — built

- **Sources.**
  - Cal Newport's "shutdown complete" routine in *Deep Work* (2016).
  - Masicampo & Baumeister, *Consider it done!*, JPSP 101(4), 2011
    ([PubMed](https://pubmed.ncbi.nlm.nih.gov/21688924/)). Unfinished goals caused intrusive thoughts and hurt
    performance on an unrelated task. Making a specific plan for those goals removed the interference.
  - Gollwitzer & Sheeran 2006, a meta-analysis of 94 tests with over 8,000 participants
    ([DOI 10.1016/S0065-2601(06)38002-1](https://doi.org/10.1016/S0065-2601(06)38002-1)). "When X, then I'll Y" plans
    improve goal attainment by d = 0.65.
- **Why it helps.** ADHD makes it hard both to stop and to start again tomorrow. Closing loops lets the mind rest.
  Writing down where you left off makes restarting cheaper. A when-and-where plan for the first thing tomorrow is the
  best-studied single nudge there is.
- **What PIP had.** The device's end of day (ADR-051) changes what the board shows, and the spoken day summary
  (ADR-050) reads out the day. Neither asked you to decide anything or plan tomorrow.
- **Built.** Review → *Shut down today*, in three steps:
  1. **What you got done:** finished items and steps, with the minutes.
  2. **Give each open item a place:** Tomorrow, Park or Done for each item, overdue ones first. A box (on by default)
     moves whatever is still open to tomorrow.
  3. **Close the loop:** write where you left off, then set the first thing for tomorrow. Pick an open task or type a
     new one, with a time and a place. It becomes tomorrow's task with a start time, so PIP's start nudge fires. Its
     cue reads *"When it's 09:30 at my desk, I'll start: …"*.

  Shutting down pauses a running timer and PIP shows *Shutdown complete*. The next day the page opens with
  *Last time: you stopped at …*.
- **Recommendation.** Done. A follow-up could start the shutdown from the device's end-of-day moment, or by voice
  ("Hi ESP, shut down"), reusing the day summary's LISTEN flow.

### 2. Weekly review, with the parked inbox emptied — built

- **Sources.**
  - David Allen, *Getting Things Done* (2001, rev. 2015): the weekly review, and an inbox you empty, not just collect.
  - The *distractibility delay* in CBT for adult ADHD (Safren et al., *Mastering Your Adult ADHD*,
    [OUP](https://academic.oup.com/book/1239)): write a distraction down instead of acting on it, then come back to
    it at a set time.
- **Why it helps.** PIP parks tangents very well but never asked anyone to come back to them, so the parked list
  only grew. A capture habit works only if the inbox gets emptied. The weekly look-ahead also helps with
  "future blindness": events past the next day feel unreal (Barkley 1997,
  [PubMed](https://pubmed.ncbi.nlm.nih.gov/9276836/)).
- **Built.** Review → *Weekly review*, in five steps. It takes about ten minutes, not an audit.
  1. **Look back:** the week's counts and bars, plus last week's intentions, with no verdict on them.
  2. **Empty the parked inbox:** *Today* (a parked task comes back with its steps, and a parked thought is broken
     into steps by Kimi through the existing promote), *Keep*, or *Let go*.
  3. **Loose ends:** overdue tasks go to Today, Next week or Park. You also see how many of your meeting action items
     are still undecided, with a link to Meetings.
  4. **Look ahead:** the next 7 days.
  5. **Up to three intentions** and a note to yourself, saved for the week.
- **Recommendation.** Done. A follow-up could add a weekly reminder at a time the user picks.

### 3. "Stuck?" moves: the next smallest step — built

- **Sources.**
  - Task initiation is the core ADHD difficulty: "a performance disorder, not a knowledge disorder" (Barkley's model).
  - The 2-minute rule (Allen) and starter steps (BJ Fogg, *Tiny Habits*, 2019).
  - The distractibility delay (Safren, above).
  - Implementation intentions (Gollwitzer & Sheeran, above).
- **What PIP had.** Every plan already starts with a 2-minute starter. *Cut in half* and the Kimi breakdown exist,
  but only for the plan's first step. Nothing helped with a later step that would not start.
- **Built.** A *Stuck?* card on Focus, under the timer:
  - **2-minute start** puts a "Just start: …" step in front of the current one and starts the timer. The real step
    keeps all its time and comes next. Nothing is lost.
  - **Break it down** is the existing Kimi breakdown, so planning stays with Kimi (ADR-013).
  - **Park a thought** sends a distraction to Parked without any AI.
  - **Say when and where** saves an if-then cue on the task, shown on Focus.
- **Recommendation.** Done. A follow-up could offer the 2-minute start on the device: a BOOT gesture, or a "Stuck"
  item in the voice picker.

### 4. Progress without streaks or guilt — built

- **Sources.**
  - Amabile & Kramer, *The Progress Principle* (2011): about 12,000 diary entries showed that progress on meaningful
    work, even small wins, did the most for motivation ([HBS](https://hbswk.hbs.edu/item/6685.html)).
  - Silverman & Barasch, *On or Off Track: How (Broken) Streaks Affect Consumer Decisions*, JCR 49(6), 2023
    ([DOI 10.1093/jcr/ucac029](https://doi.org/10.1093/jcr/ucac029)). Highlighting a broken streak made people
    disengage, more so when they blamed themselves.
  - Wohl, Pychyl & Bennett, *I forgive myself, now I can study*, PAID 48(7), 2010. Self-forgiveness after
    procrastinating predicted less procrastination next time.
- **Why it helps.** Seeing progress motivates. Streaks punish the bad weeks that ADHD guarantees.
- **Built.** Review → *Progress*:
  - finished steps per day for two weeks, drawn as quiet bars;
  - this week's steps, minutes, finished tasks and "days with progress";
  - one kind sentence ("You moved things forward on 4 of the last 7 days."). A quiet week reads "A quiet week so far.
    One 2-minute step is enough to start again."

  There is no streak counter, and no word like *missed*, *broke* or *behind*; a unit test enforces that. The data
  comes from `steps.completed_at`, so nothing new is recorded.
- **Recommendation.** Done.

## Further recommendations (not built)

Ordered by value for effort.

| # | Idea | Source | Why it helps | Effort | Recommendation |
|---|---|---|---|---|---|
| 5 | **Reminders to review:** a weekly-review nudge (e.g. Friday 16:00) and a shutdown nudge at the user's `day_end` | Allen (GTD); Newport | A ritual you forget does nothing. The nudge machinery (ADR-029) and `day_end` already exist. | S | **Next.** A pref per ritual; the nudge opens `/review?tab=week`. |
| 6 | **Quick capture from anywhere on the PC:** a global hotkey or tray item that parks one line with no AI | GTD capture; distractibility delay | Capture must take under 5 seconds or thoughts get lost. Today it needs the app open. | S | **Next.** Reuse `POST /review/unstick/capture`. |
| 7 | **Body-doubling mode on PIP:** "work with me" sets PIP visibly working beside you (laptop act) for 25 or 50 min, with a quiet check-in halfway and a "how did it go?" at the end | ADHD coaching practice ([CHADD](https://chadd.org/attention-article/the-power-of-body-doubling/)); a small 2025 VR study with 12 adults ([arXiv 2509.12153](https://arxiv.org/abs/2509.12153)) | A felt presence helps many people start and stay on a task. The evidence is still thin and mixed, and some people find social presence uncomfortable, so it must be optional and quiet. | M (device acts + host session) | **Recommended**, as a firmware follow-up with a hardware check. The focus acts already do half of this. |
| 8 | **Estimate vs actual:** record when a step really started and ended, and show "steps like this take you about 1.4x your estimate" | Planning fallacy (Buehler, Griffin & Ross, JPSP 1994); time blindness (Barkley 1997) | Gentle feedback makes time visible and plans realistic. Kimi could also size steps from the user's own history. | M (needs step start times) | **Recommended.** Store `started_at` on steps first. |
| 9 | **Scheduled breaks** as an option: a break every N minutes, or "flowtime" (work until a natural stop, then a proportional break) | Biwer et al., BJEP 2023 ([PubMed](https://pubmed.ncbi.nlm.nih.gov/36859717/)): fixed breaks gave less fatigue and better mood than self-chosen ones. Smits et al. 2025 ([PMC](https://pmc.ncbi.nlm.nih.gov/articles/PMC12292963/)) was more mixed. | PIP's steps are short and breaks are offered between them. A long run of steps can still go break-less. | S | **Optional setting.** Default unchanged. |
| 10 | **"Now / next" ribbon** in the app header: time until the next timed item, as a shrinking bar | Barkley: externalise time at the point of performance | Time blindness. PIP's pie covers the current step, but nothing shows the gap to the next meeting. | S | **Recommended**, after the restyle settles (it touches the app shell). |
| 11 | **Pick for me:** one button that chooses the next task (deadline, then importance, then the shortest) when the list feels like too much | Reducing choices for ADHD | Choosing is a task-initiation barrier of its own. Note that "decision fatigue" as ego depletion failed a 23-lab replication (Hagger et al., PPS 2016), so the case rests on initiation, not willpower. | S | **Recommended.** A fixed rule, not AI planning. |
| 12 | **Energy tags:** mark tasks low, medium or high energy, and offer low-energy ones in a slump | ADHD coaching practice | Matching the task to the state you're in beats forcing it. | M | Later. Needs a field and a UI. |
| 13 | **Temptation bundling / reward menu:** pair a dreaded task with something enjoyable (a playlist, a coffee) chosen in advance | Milkman, Minson & Volpp, Management Science 2014 | Makes starting rewarding. Fits PIP's playful side. | S | Later. A note on the task, which PIP can offer when the step starts. |
| 14 | **Ask Kimi for the if-then cue** in every plan (the schema already has `if_then_cue`) | Gollwitzer & Sheeran 2006 | The cue then exists for every task, not just tomorrow's first. | S | **Recommended.** A planner prompt change plus a schema test. |

## What PIP already does well (for comparison)

| Principle | Where PIP has it |
|---|---|
| Task initiation: tiny first step | Every plan starts with a 2-minute starter; Cut in half; Kimi breakdown |
| One thing at a time (less decision load) | One focus task, one step on the device at a time |
| Visible time (time blindness) | The shrinking time pie on PIP and in the app; "5 minutes left" and "Time to wrap up" cues |
| Capture inbox / distractibility delay | Parked tangents from brain dumps, meetings and BOOT double-click |
| Time-blocking | Tasks with start times and lengths on the calendar, dragged in Week and Day |
| Prompts at the point of performance | Nudges at start times and reminders (ADR-029), spoken alarms |
| Reflection | The spoken day summary with questions about meeting action items (ADR-050) |
| Body doubling (partly) | PIP acts out the step's activity beside you while you focus (ADR-024) |

## Left out on purpose

- **Gamification with points, levels or loss** (lives, streak freezes). It works against the no-guilt principle
  (Silverman & Barasch 2023).
- **Strict Pomodoro (25/5) as the default.** PIP's steps are sized by the task, and the research on fixed vs
  self-chosen breaks is mixed (item 9).
- **Copying any product's screens or names.** Only principles were used. The review rituals use PIP's own brand
  (docs/BRAND.md).
- **Out of scope for this round** (other work in progress): the overall visual restyle, the Tasks and Reminders
  views, Notes, the Meetings Ask chat, and auto-update.
