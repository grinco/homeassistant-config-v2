# Lara and Vornik: household memory, scheduled work and results by voice

Status: design, 2026-12-13, rev 23 (rev 1 to rev 14: companion review RED; rev 15: YELLOW; rev 16: no blocker or major; rev 18 starts with today's Vornik, see its note; rev 19 and 20 after its reviews; see the change notes at
the end). Nothing here is built. This document replaces phase P5 of
`docs/voice-assistant-design.md` ("Vornik integration") and amends, for this house, Vornik's own
design for the same epic ("Home Assistant agent: Vornik as tools behind Assist", vornik-enterprise
`docs/low-level-design/2026-10-24-home-assistant-agent-design.md`, GitHub #520). The rest of the
voice design (wake word, satellites, speech rules) is unchanged.

## Summary

Lara is the household's conversation agent: Home Assistant's Ollama integration, with the model
served through Vornik's Ollama-compatible endpoint. The operator wants three more things from her:

1. **Memory.** Lara remembers what the household tells her and recalls it later, from Vornik's
   memory (RAG).
2. **Scheduled work.** "Every weekday at seven, tell me the news." "At six tonight, find out
   whether the pool is open tomorrow."
3. **Results by voice.** "What did this morning's digest say?" "Read me the result of that
   research."

The design has two layers:

- **Layer 1, no code: Home Assistant's own MCP client talks to Vornik's companion MCP endpoint.**
  HA already ships an MCP client integration, and it is installed on this instance. Each MCP
  server it connects to appears as a set of AI tools that a conversation agent can select next to
  "Device control". Vornik's companion endpoint now speaks OAuth, which is how HA's MCP client
  signs in. Lara gets `recall` and `remember` on a **household memory project**, plus, through a
  second key, the read side of Vornik's work: `catalog`, `delegate`, `status`, `result`, `list`
  and the artifact tools. Asks 1 and 3 are met here, inside the turn.
- **Layer 2, a thin integration: the clock and the voice back.** The integration keeps the
  schedule as its own calendar entity. When a job is due, HA asks Vornik to run it. When Vornik finishes, it pushes to
  HA, and HA speaks the result in the right room, or sends it to a phone. This needs a small
  custom integration, `vornik`. It is a reduced form of Vornik's planned slice H2 (#523). It
  owns the job store, starts the runs, keeps the task map, and receives Vornik's completion
  pushes on a webhook. Ask 2 is met here.

**Start with what Vornik has today.** Nothing in this design waits for a Vornik change. Three
changes would make it better and are filed: a per-key default expiry for notes (#1109), `list`
returning and filtering by `task_type` (#1110), and a Home Assistant redirect preset (#1111).
Until they ship, the design uses the interim stated at each point (§4.2, §7, §9), and each
becomes an upgrade when its change is released.

**HA owns the clock, Vornik does the work.** Vornik's own broker schedules stay for Vornik-native
jobs, but the house does not use them for voice. They need a phone approval for each schedule,
fire at most hourly, cannot run once at a given time, and know nothing about rooms, presence or
night mode. Home Assistant knows all four.

## 1. As built (read 2026-12-13)

### 1.1 Home Assistant

| piece | today | source |
|---|---|---|
| version | 2026.12.2, Supervised, aarch64 | system health |
| pipeline | one, "Lara", preferred: STT on the NPU Whisper turbo; local intents first; conversation agent `conversation.ollama_conversation`; Piper, southern English female | `ha_manage_pipeline list` |
| Lara's agent | Ollama integration titled "Vornik" (Vornik's Ollama-compatible endpoint); model `nemotron-3-super`; persona prompt; AI tools `assist` only; 20 turns of history; context 32 000 | the conversation subentry's options flow |
| AI tool sets offered to that agent | Device control (`assist`), Home Assistant, and **two MCP servers already connected**: ESPHome Device Builder and ha-mcp. The selector is multi-select | same form, `llm_hass_api` |
| MCP client | integration `mcp`, two entries, both discovered from apps | `ha_get_integration query=mcp` |
| satellites | one VACA satellite, in a bedroom | `assist_satellite.*` |
| tiers | **none**: one Lara pipeline in every room (operator, 2026-11-30). This supersedes the voice design's family tier. A separate, gentler assistant is planned for the youngest child later | operator |

**HA's MCP client, from its documentation (read 2026-12-13):**

- Authentication is **OAuth**, with the client id and secret held as HA Application Credentials.
  A static bearer header is not offered. Dynamic client registration is not mentioned.
- Transport: streamable HTTP first, falling back to SSE.
- **Tools only.** Prompts, resources, sampling and notifications are not supported.
- The tool list is refreshed every 30 minutes.
- A conversation agent may select several AI tool sets. HA merges them into one tool list for
  the model.

**Assist satellite actions:** `announce` (message, `preannounce`), `start_conversation`
(`start_message`, `extra_system_prompt`; the built-in agent does not support it, an LLM agent
does), `ask_question` (fixed answers, needs `response_variable`).

**LLM tool context:** an HA LLM API tool receives `device_id`, the HA user, language and assistant
in its `LLMContext`. **An MCP tool does not, as far as the protocol goes:** MCP's `tools/call`
carries the tool name and the model's arguments, and nothing in HA's MCP client documentation
says it adds the device (inferred, not read in its code). So a tool reached over MCP cannot know
which satellite asked. This is the reason layer
2 exists for anything that answers later.

### 1.2 Vornik (vornik-enterprise at `9bea40d0e`, the daemon at `2026.12.2-210`)

| surface | as built | source |
|---|---|---|
| companion MCP endpoint | streamable HTTP, bearer key | `internal/api/companion_mcp.go` |
| **OAuth for it** (#673) | **live on the reference daemon**: protected-resource and authorization-server metadata served; dynamic client registration; authorization code with PKCE S256; refresh tokens; device grant; `token_endpoint_auth_methods_supported: ["none"]` (public clients only); redirect URIs limited to `companion.oauth.allowed_redirect_uris` (default: Claude's and ChatGPT's callbacks only). **2026.12.3** (release notes, 2026-12-14): every sign-in re-checks its redirect against the allowlist; the endpoint negotiates protocol versions up to 2025-11-25; `redirect_presets` adds a named app's callbacks on top of the list (only `cursor` ships); `member_projects` lets the consent page offer more projects than `member_default`, each with its own workflows, budget and memory rights | `curl` of both metadata documents, 2026-12-13; `internal/api/companion_oauth_673.go`, `internal/config/companion_oauth_673.go` |
| what a token reaches | the consent step binds the token to a **companion key** (Community: the person signs in with a key minted for them). The key's grant then applies to every call | LLD 25 §F1 |
| tools a key is offered | **filtered by the key**: `tools/list` offers exactly what the gate allows (`companionToolsFor`). A memory-only key (`DelegateDisabled`) has no task tools; a broker-project key has only the broker tools and **no memory tools**; memory tools need `memory_read` / `memory_write` | `internal/api/companion_admin.go:87`, `companion_broker.go:119` |
| task tools | `catalog`, `delegate` (with optional `notify: {url, token}` push), `status`, `result` (`wait_seconds` up to 25), `cancel`, `list` | `companion_mcp.go` |
| artifact tools | `list_artifacts`, `read_artifact`: completed runs only, text up to 64 KiB, binaries as a short-lived download link; only where the workflow allows artifact outputs | `internal/api/companion_artifacts.go` |
| memory tools | `recall`, `remember`, `recent_memory`, `memory_list`, `memory_correct` (forget), `list_scopes` | `companion_mcp.go` |
| scheduling | a broker workflow may carry a `schedule` (cron, timezone, inputs), set by an admin tool (`define_workflow`) and **approved on the phone**; at most hourly. No one-shot "at 18:00 today" | `internal/agentadmin/admin_guidance.md` §7 |
| push for scheduled runs | **not built**: `notify` exists only on `delegate` (the planned `schedule.notify`, H1 #522) | #520 design §1.4, §3.3 |
| recall query retention | fixed since the October design: `memory_retrieval_audit` now has a retention horizon (#549 closed) | `internal/retention/retention.go:1308` |
| the HA epic | #520 open, P3; slices H0 to H9 not started | GitHub |

### 1.3 What changed since the October designs

| October assumption | now |
|---|---|
| HA's MCP client probably cannot authenticate to Vornik (option M "unverified") | HA's client does OAuth; Vornik serves OAuth. Two compatibility questions remain (§12, S1) |
| room tiers; the family tier has no Vornik tools | one Lara everywhere. No tier split in this design |
| scheduled briefings need a Vornik change (`schedule.notify`) | not for this house: HA owns the schedule (§5) and passes `notify` on each `delegate` (§7) |
| results by voice: not in scope beyond pushes | the artifact tools exist and are gated per key |
| recall queries kept forever | retention horizon added |
| no Vornik change needed for memory or results | none is needed to start; three would improve it and are filed (§9 items 6 to 8: #1110 `list` with `task_type`, #1109 a per-key default expiry, since a voice note otherwise expires after 30 days, #1111 an HA redirect preset) |

## 2. Goals and non-goals

Goals:

1. **G1 Memory.** Lara answers "when did we last descale the coffee machine?" from what the
   household told her, and stores "remember that the plumber is coming on Friday" when asked.
2. **G2 Schedules by voice.** One-off ("at six tonight") and recurring ("every weekday at
   seven") jobs, created, listed and cancelled by voice. A job runs a Vornik workflow.
3. **G3 Results by voice.** A finished job is spoken in the room that asked or on the
   schedule's room, or sent to a phone. Any recent result can be asked for later.
4. **G4 Nothing slower.** Device control and local answers do not wait for Vornik.
5. **G5 Bounded.** A wrong voice command, a misheard word or a confused model can start only
   read-only Vornik work, and only inside a budget. The **enforcement** is Vornik's: the broker
   key's workflow list and budget are checked on every call. HA's checks (§5.3, §5.4) catch
   mistakes early and say why. They are not the security boundary. Nothing spoken approves
   anything.

Non-goals: Vornik controlling devices (HA's Assist does that); approval by voice (never, see §8);
per-person memory or permissions (no speaker identity); Vornik's dev and work memory reaching the
household (§4.1).

## 3. Architecture

In the turn (layer 1, no code):

```
 satellite ─► Lara pipeline: STT ─► local intents (instant) ─► no match ─► Lara agent (LLM)
                                                                             │ AI tool sets
   Device control (Assist API; includes the scripts exposed to Assist) ◄────┤
   MCP "Vornik memory" ── key ha-memory ──► Vornik project household     ◄───┤
   MCP "Vornik work"   ── key ha-work   ──► Vornik project household-broker ◄┘
```

Later (layer 2, the integration `vornik`):

```
 script lara_schedule_job / lara_cancel_job ─► action vornik.schedule_job / cancel_job
                                                 (the only writer of the job store)
 the integration's own timer: a job is due ─► checks ─► Vornik delegate(notify = webhook)
 Vornik push {task_id, state} ─► webhook ─► result ─► speech ─► satellite or phone
 calendar.vornik_jobs: a read-only view of the job store
```

Lara speaks to Vornik in the turn only through the two MCP tool sets. Everything that happens
later is the integration's: its job store, its timer, its webhook. Vornik never holds a Home
Assistant token.

## 4. Memory (G1), layer 1

### 4.1 A household memory project, sealed

Lara's memory is a new Vornik project, `household`. It is **not** the operator's companion
project. That project holds about 239 000 chunks of code, design records and private documents
(for example the building-permit file). Recalling from it by voice would return engineering text
to a question about the bins, and would read private documents aloud to whoever is in the room.

- Project `household`: memory sealed (no `shared_memory`). It is a memory project only: no
  workflows, no connections.
- Key `ha-memory` on it: `memory_read`, `memory_write`, delegate disabled. `tools/list` then
  offers only the memory tools (§1.2). No skill scopes.
- What goes in: what people tell Lara ("remember..."), and documents the operator chooses to
  ingest on purpose (appliance manuals, warranty dates, the bin calendar) through
  `companion-rag-ingest` into this project. Nothing is copied in from other projects.

### 4.2 How Lara uses it

The persona prompt gains a memory section:

- **Recall** when the question is about the household's past, its facts or its arrangements
  ("when did...", "what did the plumber say", "whose turn"). Do not recall for device
  control, the weather or general knowledge.
- **Remember** only when asked ("remember that...", "note that..."), with one sentence in the
  household's words plus the date. Lara never files a conversation on her own.
- **Notes expire unless told otherwise.** A `remember` lands as class `companion_note`, which
  Vornik keeps for **30 days** by default (the tool's own description, `companion_mcp.go`). For a
  household memory that is wrong: "the boiler was serviced in March" must outlive April. The
  tool takes `ttl_days` and `event_time`, but leaving them to the model would make the lifetime of
  every memory depend on the model remembering an argument. The proper fix is a default expiry
  per key (§9 item 7, #1109). **Until it ships, V1 runs without it:** the prompt tells Lara to
  pass `ttl_days: 3650` (Vornik's maximum) on every `remember`, and a weekly check lists any
  `household` note expiring within 60 days. **Owner:** the operator's Vornik admin agent, which
  can read every project; an HA automation reminds the operator's phone every Monday, and the
  persona prompt is not involved. A missed week still leaves a month of margin, so a note filed without it is caught and refiled. The residual risk is stated in §8.
  The prompt also asks Lara to pass `event_time` when a note is about a date
  ("on Friday" becomes that Friday), so recall by date works.
- A remembered note is **unverified**, and Lara says so: "Noted. It's marked unverified." No
  confirm step exists in Vornik (#520 §16 A3). Lara must not say "confirm it in Vornik".
- **Forget** (`memory_correct`) only on an explicit "forget that..." naming the note, after
  reading the note back. Forgetting refutes a note; the record stays until retention removes it.
- Answers from memory name their age ("you told me in March").

### 4.3 What it costs in time

A `recall` took 0.5 to 2.2 s when measured (#520 §1.4), and the model needs a second pass to
answer from the hits. The voice design's 3 s target therefore covers answers **without** a Vornik
tool. Memory answers get their own target: speech starts within 5 s at p90.

Every tool set added to the agent lengthens every prompt that reaches the model, because HA merges
the sets into one list. Device control is not affected: local intents answer before the model is
called. What can get slower is every other turn. **Budget:** with the Vornik tool sets added, the
time from the end of speech to the start of speech synthesis, read from the pipeline run's own
event timestamps (`stt-end` to `tts-start`, which HA records for every run), on a turn that calls
no tool, may rise by at most 300 ms at p90 (n ≥ 20, the same 20 sentences before and after, S6).
The baseline is recorded in this document at V0 and is the fixed reference for every later
re-measurement. **A rise above 300 ms fails V1 or V2**, and the rollback is part of that phase:
remove the work tool set first, then the memory tool set, re-measuring after each step.

## 5. Schedules by voice (G2), layer 2

### 5.1 Why HA keeps the clock

| | HA: the integration's job store and timer (chosen) | Vornik broker `schedule` |
|---|---|---|
| one-off "at six tonight" | yes | no (cron only) |
| "every weekday at seven" | yes | yes, at most hourly |
| created by voice | yes: a script exposed to Assist | only with an admin key, then approved on a phone |
| knows the room, presence, night mode | yes | no |
| visible | a read-only calendar on the dashboard and in the HA app; changed only by voice or the integration's actions | Vornik's console |
| push of the result | `notify` on each `delegate` | needs `schedule.notify` (H1, not built) |
| bounded by | the broker key's workflow list and budget | the same, plus the per-schedule approval |

### 5.2 The job store has one writer

HA's Local Calendar was the first choice and is not used. It has no delete action that a script
can call, so a job could not be cancelled by voice, and a calendar anyone can edit in the UI
cannot hold the caps. Instead the integration keeps the jobs in its own persisted store, and
**only two actions write it**: `vornik.schedule_job` and `vornik.cancel_job`. The integration also
shows the store as `calendar.vornik_jobs`. That entity does **not** declare HA's create, update or
delete calendar features, so HA's calendar UI shows it read-only and HA's calendar actions cannot
write it. Assist's calendar tool only reads events. The single writer is therefore a property of
the code, and test 1 checks it.

A job is one entry:

```
job_id   random id
label    what Lara reads back ("News digest")
workflow one of the broker key's workflows
inputs   the workflow's typed inputs
first    the first run, local time (Europe/Prague)
repeat   none | daily | weekdays | weekly
until    first + 90 days for a recurring job; first for a one-off
area     the asking satellite's area, or none
deliver  room | phone
created  when, and by whom: voice | action
fired    the occurrences already started: their instants, in UTC
```

**Occurrences.** `first` and `repeat` are wall-clock times in Europe/Prague, resolved afresh for
each occurrence, so "every day at seven" stays at seven across the clock changes. An occurrence is
identified by `{job_id, instant}`, the instant in UTC. Each occurrence's local time is turned into
**one UTC instant first**, and every comparison after that ("is it due", "how late is it",
"which day does it count for") is done on instants. On the spring night a local time that does not
exist (02:00 to 02:59) becomes the instant of 03:00 local that day; on the autumn night a local
time that occurs twice becomes its first instant only, and the second is never considered.

**The rule, stated once:** the integration adds an occurrence to `fired`, and persists it, before
it calls `delegate`, so no occurrence is ever started twice, whatever restarts or late ticks
happen. Instants strictly older than 7 days are dropped from `fired`, and the due-scan of §5.4 lists only
instants no older than 7 days, using the same boundary, so a dropped instant can never be listed
again.

**Active** means: a one-off whose run has not resolved yet, or a recurring job with an occurrence
whose instant is at or before `until` (inclusive) that has not resolved yet. A job's active flag lives in the job store and nowhere else; the task map of §7 is the
delivery record of each run and never decides whether a job is active. A one-off holds one of the
10 active places until its run resolves, by a row of the "How a run ends" table below, and
leaves the store at that moment. A failed run is not
retried: the household is told, and the job can be asked for again.

**How a run ends.** A run **resolves** in exactly one of these ten ways, and the household is told
every time (for the mode-P `unconfirmed` entry, once, at 6 h; §7). Rows 3 and 4 are decided at the first tick after an outage; row 6 and the `unconfirmed` row
at the first tick at or after `started` + 6 h, however late that tick is: nothing runs while HA is down, and every other row is bounded once it
is running. Rows 1 to 4 write no task-map entry and so do not count toward the per-day bound:

| the run ends | when it resolves | what the household is told |
|---|---|---|
| refused, stale cache (§5.4 step 2) | at once | phone: "The <label> was not run: I can't see the job list" |
| refused, 13th run of the day (§5.4 step 3) | at once | phone: "The <label> was not run: today's limit is reached" |
| refused, missed by more than 15 minutes (§5.4) | at once | phone: "The <label> was missed" (batched per tick, §5.4) |
| refused, fell due more than 7 days ago (§5.4) | at the first tick after the outage | phone: one message naming the period jobs did not run |
| started, then `delivered` (§7) | when the announce or notify returns (§7's hold and ladder bound it) | the result, or "The <label> didn't finish" |
| started, then given up at 6 h (§7) | the give-up starts at the first tick at or after `started` + 6 h; it then ends `delivered` or `undelivered` through the ladder | "The <label> didn't finish in time" |
| started, then `undelivered` (§7) | when the ladder's last attempt fails | only the HA repair issue naming the label: the last attempts were to the phone and failed |
| started, then `ambiguous` (§7, mode L) | at the look that finds two tasks | phone: "The <label> may have run twice; check Vornik" |
| started, then `unconfirmed` (§7, mode P) | two instants: at the first tick at or after `started` + 6 h the household is told and **the run resolves, so a one-off leaves the store then**; the task-map entry stays open until 24 h only to catch a late push (it moves to `running` and is delivered as late, §7's table), and at 24 h it becomes final with no second message | phone, at 6 h: "I couldn't confirm the <label> ran. Ask me what I found later" (the only notice; nothing more is said at 24 h) |
| started, then `not_started` (§7, mode L) | the phones are told at the third look that answered; the entry is still looked at until 24 h after `started`, and a look that finds the task delivers it as late (the household hears twice); at 24 h it is final | phone: "The <label> didn't start"; if no look ever answered, at 24 h: "I couldn't check whether the <label> started" |

The one-off leaves the store when its run resolves: for the 6 h give-up, when the ladder ends,
not when the give-up starts. If a look before the 24 h mark
then finds the task, its result is still delivered from the task map, which holds the label and
the room. **"That was the last one."** is added only for a recurring job, and only to the
message of its **last occurrence**: the last occurrence whose UTC instant is at or before
`until` (inclusive), whichever row ends it. It is added whether that message is spoken, sent
to the phone or written into the repair issue (in a batched message, to that job's line); then
the job leaves the store. A one-off never gets it, and an earlier occurrence of a recurring job
never gets it, whatever row it ends by. Past jobs therefore never fill the store.

The calendar is exposed to Assist, so Lara answers "what's scheduled tomorrow?" with HA's own
calendar tool. It is not a household calendar: the family's real calendars stay out of it.

### 5.3 What the integration checks, on every write

`vornik.schedule_job(label, workflow, inputs, when, repeat, area, deliver)` refuses, with a
sentence Lara can speak, when any of these fails:

- **Workflow.** It must be in the integration's cached `catalog`. The cache is refreshed hourly
  and at start. A failed refresh keeps the old list **and its old refresh time**, so the cache
  ages. Its age is measured from the last **successful** refresh. The check fails closed when the
  cache is empty or older than **3 h** (three missed refreshes): "I can't see the list of jobs right now." The second failed refresh in a row raises
  one HA repair issue; further failures do not raise another, and the first successful refresh
  clears it. The cache is a pre-filter that lets Lara refuse with a reason. **Vornik's gate is the
  enforcement:** a workflow removed from the key is refused at `delegate` even if the cache is
  stale, and the run fails as in §7.
- **When.** The literal `now`, or a local time from now to 30 days ahead. `now` becomes a one-off
  one minute ahead, so the same timer runs it.
- **Repeat.** Only the four values, so the model never writes a recurrence rule. A recurring job
  ends 90 days after its **first run** (`until`); Lara says so when she reads it back, and it can
  be created again.
- **Caps.** At most 10 active jobs, of which at most 3 recurring. A recurring job counts once,
  however many times it runs.
- **Area.** The asking satellite's area, passed in by the script (it depends on S3, §12). No
  area (a phone, the dashboard): `deliver` becomes `phone`.

The answer carries the job's label, first time and repetition, which Lara reads back, so a
misheard request is heard back at once. `vornik.cancel_job(label, when)` removes one job; if
several match, it removes none and lists them. A run already started is not cancelled in
Vornik; its result is still delivered.

The house side has three scripts exposed to Assist: `lara_schedule_job` and `lara_cancel_job`,
which pass the conversation's area, call those actions and return their answer, and
`lara_send_to_phone(text)`, which sends text to the adults' phones through their existing
`notify` group (for long results, §6).

### 5.4 Running a job

The integration runs due jobs itself, from its own timer. No automation is involved, so a job
cannot fire into an integration that is not loaded. When an occurrence is due:

1. The job is still in the store and active.
2. The workflow is in a fresh cache (3 h, as in §5.3). If not, the run is not started and the
   phones are told. No task-map entry is written, so it does not count toward step 3; the
   occurrence goes into `fired`, a one-off leaves the store, and a recurring job carries on with
   its next occurrence.
3. **A per-day bound:** at most 12 `delegate` calls attempted **by the integration** per local
   calendar day (Europe/Prague). The count is derived from the task-map entries whose `started`
   instant falls on today's Europe/Prague calendar date, whatever became of them, `pending` and
   `unconfirmed` entries included: in mode P such an entry may be a task that is running. A bad
   push path can therefore use up the day's places sooner; that is accepted, as the bound exists
   to stop runaway work, and it resets at local midnight. A run whose
   `delegate` answer was lost, or that crashed between writing its entry and calling
   `delegate`, counts too, on purpose (an entry is dropped only at 30 days, never on
   reaching a final state, so every entry of the day is still there to be counted): it may have started a task, and a bound
   that a flaky connection could push past would not be a bound. The local date
   of each instant is computed from the instant, so the autumn day's repeated hour counts once. It is not a counter, so it survives a
   restart. Work started over MCP in the turn is not counted: the
   broker key's budget is its only bound (§6). The 13th and every later run that day is not
   started, and the phones are told for each, naming its label; the occurrence goes into
   `fired` before the message, so a restart does not repeat it. A recurring job's skipped
   occurrence is not made up.
4. **Away** (the house's Away mode entity, named in the integration's options): `deliver` becomes
   `phone` for this run.
5. The delegation of §7.

**Missed occurrences.** The timer does not decide what is due from its own ticks. On every tick,
and at start-up, it lists the occurrences that are in the past, within §5.2's 7-day boundary, and
not in `fired`:

- at most 15 minutes past: start it now (a late tick or a short restart);
- more than 15 minutes past: do not run it; add it to `fired`, tell the phones "The <label> was
  missed", and a recurring job carries on with its next occurrence.

A started occurrence is never started again (the rule in §5.2). A tick that comes late for any
reason (a busy host, a suspended process, a restart) is handled the same way: what matters is how
far past the instant it is, not why. If more than one occurrence is reported missed at once (a
long outage), the phones get one message listing them, not one each. Anything that fell due more
than 7 days ago is not listed; after an outage that long, the phones are told once that jobs did
not run for that period.

### 5.5 Who can create a job

Anyone who can speak to Lara, in any room. That is the accepted limit of a house with no speaker
identity, as in the voice design. What bounds it is listed once, in §8. A job cannot do anything
a person could not already ask Lara to do right now.

## 6. Results by voice (G3), layer 1 and layer 2

**In the turn (layer 1, broker key):**

- "What did this morning's digest say?" → `list` (recent tasks of the broker project) → `result`
  of the newest matching one. Broker results are their declared egress document. A workflow made
  for voice has a `speech` field (≤ 400 characters, plain text: #520 §3.2), and Lara reads that.
- "Read me the research" → `list_artifacts` / `read_artifact` for a text artifact. More than
  three spoken sentences: Lara summarises and offers to send the full text with
  `lara_send_to_phone`. A binary artifact (PDF, image) is never spoken. Its download link goes
  to the phone, and the link expires.
- Lara can see only the broker project's own tasks. Work that runs in other Vornik projects is
  reached by adding it to that project's workflows, not by widening the key.
- **"Look this up and tell me" has one path once layer 2 exists:** `lara_schedule_job` with
  `when: now`. It knows the room and is announced. The prompt says to use it for any request
  whose answer comes later.
- **The MCP `delegate` tool cannot be hidden.** Work it starts is bounded by the broker key's
  workflow list and budget only, not by the integration's per-day bound (§5.4). It comes with the broker key's task tools, and
  `tools/list` offers all of them together (§1.2). Until the integration exists (phase V3), it is the only way
  to start work by voice: Lara says "ask me later what I found", never "I'll get back to you",
  because nothing will announce it. After layer 2, the prompt forbids it. If the model uses it
  anyway, the cost is a task that is never spoken, and its result is still found by "what did you
  find?". From V3 on, the integration's runs carry a `run_ref` and the model's do not, so the
  operator can tell them apart in Vornik's task list. Before V3 every task is the model's, so
  there is nothing to tell apart.

**Later (layer 2):** the push path of §7.

## 7. Delivery (layer 2)

This is #520 §5, kept, with the house's own rules for when to speak.

**Two modes, one switch.** The integration runs in one of two modes:

- **Mode P (push only)**, today: a lost `delegate` answer is resolved only by the run's own push.
- **Mode L (looks)**, once #1110 ships: the reconciliation looks below also find a task that
  never pushes.

The switch is the presence of a `task_type` property in the **input schema** of the `list` tool
in `tools/list`. Today's schema has `limit`, `status` and `project` only (read in
`companion_mcp.go`, 2026-12-13 and again 2026-12-14), so today the integration is in mode P. Mode L is entered only
after S8 is confirmed on the live daemon (§12); a schema that names the parameter on a daemon
where S8 has not been confirmed stays in mode P. The switch is read from the last successful
`tools/list`, at start-up and on each successful catalog refresh; a failed refresh keeps the
previous reading. **An entry keeps the mode it was created in until it is final**, so a mode
change (an upgrade, or a Vornik rollback) never moves an open entry onto rows it was not
created under. The state table below marks the rows that are live in one mode only; every other
row is live in both.

**The task map and the hold queue are persisted** in the integration's HA store, written to disk
before an action returns, so both survive a restart. The task map is a **delivery record**, keyed
by `run_ref`; the job's own state lives in the job store (§5.2). Entries are kept for 30 days,
which covers the per-day bound, the 24 hours of reconciliation and any late push; dropping an old
entry changes nothing about any job. Starting a run:

1. Add the occurrence to the job's `fired`, and write a **pending** entry `{run_ref, job_id,
   occurrence, label, workflow, area, deliver, started, task_id, state, push_token}` with no task
   id yet and `state` = `pending`. `run_ref` is 128 random bits and `push_token` 256 random
   bits, both set only by the integration, per run.
2. Call Vornik's `delegate` **once**, with `notify` set to the webhook URL and the run's own
   `push_token`, and `task_type` set to `run_ref`. Vornik sends that token back with the push,
   so a push names its run even when the answer to step 2 was lost. The integration never calls `delegate` again for the same `run_ref`, so it cannot
   start the same run twice.
3. On success, write the task id into the entry and set `state` to `running`, in one store
   write. A `pending` entry therefore never holds a task id: writing one always moves the entry
   to `running`, where the 6 h give-up reaches it.

**The entry's `state`, with every transition and who makes it:**

| from | to | when, and by what |
|---|---|---|
| (new) | `pending` | step 1 |
| `pending` | `running` | both modes: step 3, or a push carrying the entry's `push_token` |
| `pending` | `running` | mode L only: a reconciliation look that adopts the task |
| `pending` | `unconfirmed` | mode P only: the first tick at or after `started` + 6 h with no task id and no push; the phones are told |
| `unconfirmed` | `running` | mode P only: a push carrying the entry's `push_token` before 24 h after `started`; delivered, marked late |
| `pending` | `not_started` | mode L only: the third reconciliation look that answered and found nothing, or the first tick at or after `started` + 24 h whether or not any look answered; the phones are told |
| `pending` | `ambiguous` | mode L only: a look found more than one task; the phones are told |
| `not_started` | `running` | mode L only: a look within 24 h of `started` adopts the task; the phones are told it started late |
| `running` | `held` | the task has ended (completed, failed, cancelled, or given up at 6 h) and night-hold step 3 or 5 says "keep holding"; the hold queue is exactly the entries in `held` |
| `running` or `held` | `delivered` | the announce or notify call has returned, for a result or for a "didn't finish" notice alike; `retry_at` is cleared |
| `running` or `held` | (same state, `attempts` + 1, `retry_at` set) | an attempt of the delivery ladder failed, with attempts left; see "When a delivery fails" |
| `running` or `held` | `undelivered` | the last attempt of the ladder failed; one HA repair issue is raised |
| any | (dropped) | the entry is 30 days old |

**A task that does not end.** An entry still `running` when `now − started` exceeds 6 h, with no
end seen by push or by `status`, is given up at the first tick at or after `started` + 6 h,
however late that tick is: the integration calls `cancel` for the task and delivers "The
<label> didn't finish in time" through the ladder below, like any cancelled task. The `cancel` call is best effort: if it fails, the notice is delivered
anyway, and a late push for the task is dropped because the entry is no longer `running`. The 6 h check
runs on the same timer as the looks and at start-up, so a hung workflow cannot hold an entry, or
a one-off's active place, until the 30-day drop.

The table is exhaustive within each mode: no other transition exists. `unconfirmed` is final at
24 h after `started`; a push after that is dropped. At 24 h an `unconfirmed` entry becomes final silently: the
household's notice was the 6 h message, and it is not repeated. **Accepted limit of mode P:** a task that did
start, never pushes and is still running at 24 h is not tracked further and is not cancelled,
because the integration never learnt its id. The household was told at 6 h that the run could
not be confirmed, and its result, if one comes, is still reachable in the turn through layer 1.
Mode L removes this case. **Final** means no further transition and no further look. The final states are `delivered`,
`undelivered`, `ambiguous`, and `not_started` once 24 h have passed since `started`. Looks run until 24 h after `started` and no further: a
`not_started` entry younger than that is still looked at, and a look that finds the task moves it
to `running`; at 24 h it becomes final and is never looked at again. An `ambiguous` entry records only that the phones were told; the possible
second task is deliberately not tracked further.

**When a delivery fails.** A result is never lost silently. Each delivery is one **attempt**: it
reads the result with `result` and then announces or notifies, and the attempt fails if either
call raises or times out. The attempts form one ladder:

| attempt | goes to | after it fails |
|---|---|---|
| 1, 2, 3 | the room, when the run's route is the room; else the phone | after 1 and 2: retry 5, then 15 minutes later, same target; after 3: attempt 4, to the phone, 45 minutes later (a phone route ends `undelivered` instead) |
| 4, 5, 6 | the phone (only when attempts 1 to 3 went to the room) | after 4: attempt 5, 5 minutes later; after 5: attempt 6, 15 minutes later; after 6: `undelivered` |

A run whose route is the phone from the start has three attempts, and `undelivered` follows the
third. The entry keeps its state and its `task_id`, `label`, `area` and `deliver` throughout, and
the persisted `retry_at` survives a restart; `retry_at` falling due is a trigger like the others.
`undelivered` raises one HA repair issue per `run_ref`, naming the label. That issue is the
household's only notice, because every route's last attempts went to the phone and failed; it is never cleared
automatically, so a broken satellite shows up as several issues, one per lost result.

**Delivery is at-least-once.** A delivery is recorded only after its call returns, so a call that
fails, or a crash just after it succeeded, repeats the announcement at the next attempt. A
repeated announcement is preferred to a lost one (#520 §5). A task that failed
or was cancelled is delivered like a result, as a "didn't finish" notice, so it ends `delivered`
and a repeated push for it is dropped.
Because the hold queue is the set of `held` entries, it is persisted with the task map and needs
no store of its own.

**When step 2 fails or its answer is lost** (timeout, reset, Vornik restarting), the run may or may
not exist. **In mode P (today)** the push is the only way to find out: if the task exists,
its push arrives with the entry's `push_token` when it ends, and the entry is adopted then. If no
push has come 6 h after `started` (the same mark as the give-up), the entry becomes `unconfirmed`
and the phones are told "I couldn't confirm the <label> ran. Ask me what I found later". Its
result, if there is one, is still reachable in the turn through layer 1. A push that arrives
later within 24 h is adopted and delivered as late. The reconciliation below replaces this in
mode L.

**In mode L:** A `run_ref` is unguessable and only the integration sets it, so a task carrying it can
only be this run's. The integration reconciles rather than guessing, with one rule: call `list`
**filtered by `task_type` equal to the entry's `run_ref`** (the filter is part of the Vornik
change, §9 item 6). The answer is then complete by construction, so an empty answer means the
task does not exist, not that it fell off a page. A failed `list` call concludes nothing and
counts as no look.
An entry that already holds a task id is never reconciled again, so a run is adopted at most once.

- Exactly one: adopt it (write its id into the entry). Delivery proceeds as normal.
- None: look again 1, 5 and 30 minutes after the failed call, then hourly until 24 h after
  `started`. The schedule belongs to the entry, whatever the outcome of each look: a look whose
  `list` call fails is retried at the next slot and is not counted. A task row is created
  inside the `delegate` call, before any queueing, so a task that exists shows up at once; the
  later looks cover a Vornik that was unreachable. After three looks that answered, or at 24 h
  whichever comes first, the entry is marked `not_started` and the phones are told "The <label> didn't
  start" (or, if no look answered, "couldn't check whether the <label> started"). If a later look finds
  the task after all, it is adopted and delivered as normal, and the delivery says "late": the
  phones hear about this run twice, once that it did not start and once with its result, which
  is the honest order of events.
- More than one: impossible without a second `delegate`, which step 2 rules out. If it happens,
  the entry is marked `ambiguous`, nothing is adopted, and the phones are told "The <label> may
  have run twice; check Vornik".

**The looks need a Vornik change** (§9, item 6, #1110): today `list` returns each task's id,
status, workflow and creation time, but not its `task_type` (read in `companion_mcp.go`,
2026-12-13). A
`run_ref` is unguessable and only the integration sets it, so a match on it cannot adopt another
run's task, including a task the model started over MCP.

On start-up, every pending entry without a task id is reconciled the same way (mode L) or
left to wait for its push (mode P), every open entry
is checked with `status`, and every held result is re-armed (below).

**Pushes.** The webhook accepts a push only if its bearer token is the `push_token` of an entry
that is not final; that token names the entry. Every other push, a push for a `delivered`
entry included, is dropped and logged. A push for a `pending` or `unconfirmed` entry writes
the push's `task_id` into it and moves it to `running` in the same store write (adoption, which
also covers a push that beats step 3). A push whose
`task_id` differs from the one the entry already holds is dropped and logged.
This catches a push that reaches the webhook for a task the entry did not start. Tasks
started over MCP in the turn pass no `notify` and never push at all. A restart during that wait loses nothing: the push is only a prompt, and the
start-up check reads every open entry with `status` anyway.

The dedup key is the `task_id`, and the record is the entry's `state`, which lives in the task map
and so outlives the job. A delivery is attempted only from `running` or `held`, whichever path
triggers it (a push, a late adoption, the start-up check, a hold release), and the entry is set to
`delivered` after the announce or notify call returns. A push for an entry already `delivered` is
dropped. A crash between the two repeats that one announcement at the next start-up, which
is preferred to losing it (#520 §5); later pushes for the task are then dropped. The integration
acts on the state it reads with `result`, not on the state in the push.

- Push `completed` → `vornik.result` → `speech` field. No `speech` field: "Your <label> is
  ready", and the content goes to the phone.
- `failed`, `canceled`: "The <label> didn't finish." The detail goes to the phone notification
  only.
- **Where:** the job's `area` satellite, if the area has one and its state is not
  `unavailable`. Otherwise, and always for `deliver: phone`, the phone.
- **When:** never while the house is in night mode: the alarm panel in `armed_night` (the house's
  night mode, see `docs/climate-control-design.md`, "Night"; the entity is named in the
  integration's options). A result that arrives at night joins the persisted hold queue. Each
  held result is decided by the list below, evaluated whenever **a result joins the queue**,
  night mode ends, the area's Magic Areas presence sensor changes state, the area's satellite
  changes state, the integration starts, or the daily 09:00 timer fires. The steps are taken in
  order and the first that applies decides, so exactly one action is taken. "Satellite up" means
  the area's satellite is not `unavailable`.

  1. Night mode off, presence `on` and satellite up: **announce now**.
  2. Otherwise, at 09:00 or later: **send to the phone now**.
  3. Otherwise (before 09:00), night mode on: **keep holding**.
  4. Otherwise (before 09:00, night mode off), satellite down, or presence `unavailable` or
     `unknown`: **send to the phone now**.
  5. Otherwise (before 09:00, night mode off, satellite up, presence `off`): **keep holding**.

  Every evaluation therefore ends in one of three actions, and only steps 3 and 5 hold, both
  before 09:00. **After any evaluation at 09:00 or later, the queue is empty**: a result is either
  announced (step 1) or sent to the phone (step 2). That includes a result that joins the queue
  after 09:00 while night mode is still on: its arrival is an evaluation, and step 2 sends it to
  the phone at once. So nothing is held across two nights. A phone message from a held result
  says it was held. With today's single satellite, in a bedroom, a held result is announced when
  night mode ends if someone is in the room and the satellite is up; otherwise at the first
  movement there while the satellite is up, before 09:00; otherwise it goes to the phone. (Away
  never reaches this list: §5.4 has already set such a run to `deliver: phone`.)

  Holds are kept **one per result**. When several are released in one evaluation they are
  delivered in the order they arrived, each announcement waiting for the one before it to finish.
- `expects_reply: true` in the workflow's egress → `start_conversation`, so the satellite
  listens without the wake word. Otherwise `announce`.
- One delivery per task. The integration records `delivered` after the announce or notify call
  returns, and drops duplicate pushes (Vornik may push twice).

## 8. Permissions and safety

| control | what it bounds |
|---|---|
| two keys, each narrow | `ha-memory`: memory of `household` only. `ha-work`: listed workflows of `household-broker` only, with a budget (proposed: 20 USD a month). Either can be revoked alone with `vornikctl key revoke` |
| bound on voice-started work | the broker key's workflow list and budget (Vornik, on every call); in HA, the job caps, the 90-day end of a recurring job, the per-day run bound and the read-back, all held by the integration's two writing actions; the job calendar has no write path (§5.2 to §5.4). Work started over MCP in the turn is bounded by the key alone (§6) |
| read-only workflows only, to start | the broker key lists no workflow that `proposes` a write. A later write workflow (for example "add to the shopping list") is still approved on the phone, per Vornik's broker write actions. **Never by voice** |
| no HA token in Vornik | Vornik reaches HA only through the integration's webhook. A push only prompts the integration to read a task it started itself; a push for any other task is dropped (§7) |
| webhook secrets | the webhook id is 256 random bits per config entry, and each run has its own 256-bit push token. The webhook is `local_only` while Vornik is on the LAN; Vornik's project lists only the HA host's address in `companion_push.allowed_cidrs` |
| the model's arguments | validated by the integration (§5.3) and by Vornik's typed broker inputs. Spoken results come from workflows that may have read the web or mail: they are spoken, never executed |
| memory poisoning | anyone can tell Lara something false. Notes are labelled unverified, Lara names their age, and listing and forgetting exist (Vornik's memory page, the phone export) |
| notes expiring early (until #1109) | **residual risk:** a `remember` the model files without `ttl_days` expires after 30 days. The prompt rule makes that rare, and the weekly check of §4.2 lists any `household` note expiring within 60 days, so it is caught with a month to spare and refiled. It goes away when #1109 ships |
| a run that never pushes (until #1110) | a task whose `delegate` answer was lost and whose push never comes is reported `unconfirmed` at 6 h; its result can still be asked for in the turn. It goes away when #1110 ships |
| forgetting by voice | **residual risk, stated plainly:** `memory_correct` comes with `memory_write`, so the memory tool set offers it, and **nothing enforces which notes it may refute**. Anyone in any room can stop any note being recalled, an ingested document included. The prompt asks Lara to read a note back first and to forget only notes that came from voice (§4.2); that is an instruction, not a control. Recovery: tell Lara again, or re-ingest the document (re-ingesting the same path supersedes the refuted copy). Decision 6 in §14 can remove forgetting by voice altogether |
| revocation | a revoked key fails on its next call, at once. HA re-reads a server's tool list only every 30 minutes, so for up to that long Lara may still try a tool that now fails; she says it failed |

## 9. Changes outside this repository

Vornik (operator's own work; these amend #520 for this house):

1. **Config:** add HA's OAuth redirect URI (`https://my.home-assistant.io/redirect/oauth`) to
   `companion.oauth.allowed_redirect_uris`. That setting **replaces** the defaults, so Claude's
   and ChatGPT's callbacks must be listed again too. When #1111 ships, `redirect_presets:
   [home-assistant]` replaces this and the list can go back to the defaults.
2. **Compatibility, if S1 finds a gap:** HA registers no client by itself and sends a client
   secret, while Vornik accepts public clients only (`token_endpoint_auth_methods: none`). The
   expected path: register a public client once by hand (`POST /oauth/register`) and enter its
   `client_id` in HA's Application Credentials with a placeholder secret. If Vornik rejects a
   token request that carries a secret, that is a small Vornik change (ignore a secret sent by a
   public client). S1 records which way it goes; the issue is filed then, before V1.
3. **Projects and keys:** `household` (memory) and `household-broker` (broker workflows).
   HA signs in through OAuth, so its keys are minted at sign-in, not by hand: both projects are
   entries in `companion.oauth.member_projects` (2026.12.3), `household` with memory read and
   write and no workflows (`ha-memory`), `household-broker` with the three recipes, a budget and
   no memory (`ha-work`). Each of HA's two MCP entries picks its project on the consent page.
   `household-broker`'s `companion_push.allowed_cidrs` lists the HA host. `member_projects` is part of
   the released 2026.12.3, not one of the filed changes; on 2026.12.2 V1 runs with
   `member_default` pointing at `household`, and V2 waits only for that routine upgrade.
4. **The integration `vornik`** (#523, reduced): config flow holding the broker key; the job
   store, its timer and missed-occurrence handling, and the read-only `calendar.vornik_jobs`
   (§5.2, §5.4); actions `vornik.schedule_job`, `vornik.cancel_job` and `vornik.result` (with
   response data); options naming the Away entity, the night-mode alarm panel, each area's
   presence sensor and satellite, and the phones' notify target; the `catalog` cache with its
   refresh time and repair issue; the persisted task map, reconciliation and hold queue; the
   push webhook with the delivery of §7. **Not needed here:** its LLM API (layer 1 replaces it),
   the guarded-action endpoint (#525), and `schedule.notify` (#522). It installs through HACS
   only, never by hand.
5. **Recipes with a `speech` field** (#526): to start, `morning-brief`, `news-digest` and
   `quick-research` (web research with a short spoken answer).
6. **`list` returns each task's `task_type` and can be filtered by it** (#1110; today `list`
   returns id, status, workflow and creation time, up to 100 rows over 14 days). **Optional.**
   Without it, §7 adopts a run whose `delegate` answer was lost through its own push, and
   reports a run that never pushes as `unconfirmed`. With it, §7's looks also find a task that
   never pushes.
7. **A default TTL per companion key** for `remember` (§4.2, #1109), set on `ha-memory` to 10
   years. **Optional.** Until it ships, the prompt passes `ttl_days: 3650` and the weekly
   expiry check of §4.2 catches a note filed without it.
8. **A `home-assistant` redirect preset** (#1111). **Optional**; item 1 is the interim.

This repository: the persona prompt's memory section; three scripts; exposure of the scripts and
the job calendar to Assist; the integration's options; the tests in §10; this document.

## 10. Testing (write the test first)

Following the repository's rule: each case goes in first, is run and seen to fail, then the change
ships. Most of the logic lives in the integration, so most of the cases do too.

**In the integration's repository** (HA's test harness, a fake Vornik client, a frozen clock).
Every numeric bound is tested on both sides. Tests 1 to 5 are **mutation-proven**: for each check,
reintroducing the bug must turn a case red.

1. **Writes (§5.2, §5.3):** the calendar entity declares no create, update or delete feature, and
   HA's `calendar.create_event` on it fails; workflow listed / not listed; cache empty; cache
   refreshed 2 h 59 min ago (accepted) and 3 h 1 min ago (refused); after two failed refreshes the
   cache's refresh time is unchanged and a write at 3 h 1 min is refused; the second failure
   raises exactly one repair issue, a third raises no second one, and a successful refresh clears
   it; `when` one minute in the past (refused), `now` (one-off a minute ahead), 30 days ahead
   (accepted), 30 days and one minute (refused); a fifth `repeat` value (refused); `until` is the
   first run + 90 days; 9 active → a tenth accepted, 10 → refused; 2 recurring → a third
   accepted, 3 → refused; a recurring job counts once; no area → phone; cancel with two matches
   removes none.
2. **Store lifecycle:** a one-off stays active while its run is unresolved and leaves when it
   resolves (each final state of §7, and each of §5.4's three refusals: stale cache, missed by
   more than 15 minutes, 13th run of the day); a recurring job leaves after its last run, and that
   announcement ends "That was the last one"; an expired job is not active.
3. **Runs (§5.4):** a job cancelled before its occurrence is not run; a stale cache at run time
   stops the run and tells the phones; the 12th integration run of a local day starts and the
   13th does not; a restart between them still refuses the 13th; a not-started run counts; a run
   started over MCP (present in Vornik's `list`, absent from the map) does not count; the day turns
   over at local midnight, not UTC midnight; the 13th and 14th refusals each send one message
   naming their label, and a restart between them neither suppresses nor repeats either; Away → phone; an occurrence 14 min past runs and one 16 min past is reported,
   not run; a restart after `fired` is written and before the run resolves does not start the
   occurrence again; a daily 07:00 job fires once at 07:00 local on both clock-change days; a daily
   02:30 job fires at 03:00 on the spring day and once on the autumn day; on the autumn day a tick
   16 minutes after the first 02:30 instant reports it missed and does not start the second
   02:30; a tick 20 minutes late with no restart reports the occurrence as missed; a run started
   at 23:30 local on the autumn day counts for that date, not the next; after an 8-day outage no
   occurrence is started and the phones get one message; an occurrence 6 days 23 h past is
   listed (and reported missed), one exactly 7 days past is listed, one 7 days 1 minute past is
   not; a one-off refused by the outage leaves the store with the outage message and no
   "last one"; a recurring job's non-last occurrence refused by any of rows 1 to 4 carries no
   "last one", and its last occurrence refused by row 4 does; three occurrences missed in one outage
   give one message.
4. **Delegation and pushes (§7):** `delegate` succeeds; `delegate` times out and one task with
   that `run_ref` exists (adopted); one exists but its id is already in the map (not adopted); none
   exists at the first three looks (`not_started`, the one-off leaves the store, phones told) and
   appears at an hourly look (adopted, delivered from the task map, phones told it started late);
   a failed `list` call is not counted as a look; without #1110: a lost `delegate` answer whose
   task pushes is adopted by the push's token and delivered once, one that never pushes is
   `unconfirmed` at 6 h 1 min and not at 5 h 59 min, and a push at 7 h is adopted and delivered
   late; a push with an unknown token, or with a token of a final entry, is dropped; the
   mode: today's `list` schema gives mode P; a schema with a `task_type` input gives mode L
   only after S8 is recorded as confirmed; an entry opened in mode P keeps mode P's rows after
   the switch flips to L, and one opened in L keeps L's after a rollback; in mode P an
   `unconfirmed` entry is final at 24 h 1 min and a push then is dropped, and a task still
   running at 24 h without a push leaves the entry `unconfirmed` and final, with no second
   message and no `cancel`, and a one-off leaves the store at 6 h when the household is told, while its entry stays open
   to 24 h and a push at 7 h is still delivered (late) from the task map;
   in mode L three answering looks find nothing (`not_started`, phones told), a task appears at
   an hourly look before 24 h and is adopted and delivered "late"; 12 runs started today, three of them `unconfirmed`, refuse the 13th;
   a failed catalog refresh keeps the previous mode; in mode L a `pending` entry with no
   answering look reaches `not_started` at 24 h 1 min and not at 23 h 59 min; an entry that
   reached a final state yesterday is still counted for yesterday and not for today; no
   `pending` entry ever holds a task id; every
   transition marked for a mode is reachable in that mode and refused in the other; a `not_started` entry adopted by a later hourly
   look is delivered once and ends `delivered`; a push arriving after that late adoption is
   dropped; every transition in the state table is reachable, and an attempt at any other (for
   example `delivered` to `running`) is refused, and every state named anywhere in §7 appears in
   the table; a `failed` push gives one "didn't finish" notice, ends `delivered`, and a repeat
   push is dropped; a `delegate` timeout followed by two failing `list` calls and an empty third
   gives no `not_started` yet (one look answered), and `list` failing for 24 h gives
   `not_started` with "couldn't check"; a push for a task whose `delegate` answer was lost, with
   the entry still `pending`, adopts it through the look and is delivered once; a push for an
   unknown task while an unrelated entry is `pending` is dropped after the look; two exist gives
   `ambiguous`; an announce that raises leaves the entry undelivered with `retry_at` set, and
   the retry succeeds once and leaves no `retry_at`; three failing announcements send the
   fourth attempt to the phone; a room route that fails six times ends `undelivered` with one
   repair issue and no seventh attempt; a phone route that fails three times ends `undelivered`;
   a `result` read that fails on every attempt ends `undelivered`; a task still running at
   5 h 59 min is left alone and at 6 h 1 min is cancelled and gives one "didn't finish in time"
   notice, also after a restart, and also when the `cancel` call fails; a 14th run on the same
   day gets its own phone message naming its label (counted from task-map entries started on
   today's local date; work started over MCP is not counted); a recurring job's last occurrence ending
   by a stale-cache refusal, by `undelivered` (in the repair issue) and by a result each carry
   "That was the last one"; every row of §5.2's "How a run ends" table frees a one-off's place; a one-off given up at 6 h
   whose ladder then fails twice is still active until the ladder ends; an occurrence whose
   instant equals `until` is due and carries "last one"; a stale-cache refusal writes no task-map entry, does not count
   toward the 12, and a one-off leaves the store; a pending
   `retry_at` survives a restart; a `result` read that fails is retried the same way; a second
   reconciliation pass after an adoption adopts nothing more; `delegate` is called once per
   `run_ref` whatever fails; a task-map entry aged past 30 days is dropped and no job's state
   changes; restart with a pending entry (reconciled); a push
   before the task id is written (adopted by its token, delivered once); a push for an unknown
   token (dropped at once); the same push twice (delivered once); a crash after the announce and
   before its record (announced exactly once more at the next start-up, and a later push for the
   task is dropped).
5. **Night hold (§7):** every step of the list; at 09:00 with night mode off and presence `on`
   (step 1: announced); night mode still on at 09:00 (step 2: phone); presence `on` while the
   satellite is down (phone at once, by step 4, not announced later); presence `off` with the
   satellite down before 09:00 (step 4: phone); a result joining the queue at 09:30 with night
   mode still on (step 2: phone at once); two held results for one area (delivered in arrival
   order, one after the other); a push and a late adoption for the same task (delivered once);
   presence `off` then `unavailable` (phone at that change); a restart with a held result before
   and after 09:00; nothing is still held after the 09:00 timer.

**In this repository**, `tests/vornik/`. Like `tests/climate/run.py`, these read the live scripts
at run time and substitute the inputs; they never keep a copy of the logic and never run a script
that writes:

6. **The scripts** pass the conversation's area, and no area when there is none. Mutation-proven.
7. **Wiring:** Lara's agent selects Device control and both Vornik tool sets; the three scripts
   and `calendar.vornik_jobs` are exposed to Assist; the integration's options name entities that
   exist (in the way `tests/climate/wiring.py` checks names). These are configuration checks:
   they catch a missing or renamed piece, not a wrong decision, and are not mutation-tested.

§9 items 1 and 2 (the redirect URI and the public client) are settled by spike S1, not by a test.

**Against Vornik** (written before the Vornik changes of §9 it checks, and seen to fail
against today's daemon, as the rule requires; not mutation-tested, because the code it checks is
Vornik's):

8. **Keys and memory, both ways:** the `ha-memory` key's `tools/list` has no task tool and the
   `ha-work` key's has no memory tool; a canary note in the operator's companion project only is
   not returned by `recall` with the `ha-memory` key; every hit for a broad query comes from
   `household`; `household` has no workflows; a `remember` with the `ha-memory` key and
   `ttl_days: 3650` gets an expiry 10 years out; once #1109 ships, the same with no `ttl_days`
   (an expiry of 30 days fails that case, which is why it is written now and kept red until
   then); a broker run's output is not returned by `recall`
   with the `ha-memory` key. Run at V1, at V2, and whenever a key is granted again.

**By hand, and written down as such:** a `remember` then a `recall` on the satellite (a canary
note, forgotten afterwards); a `when: now` job, announced once, in the right room; the same at
night, held and announced in the morning. Audio and Vornik's real push cannot be reached by an
offline test.

CI does not run any of these against the real house (`tests/fixtures/synthetic.py` rule).

## 11. Privacy

| data | where it goes |
|---|---|
| a request Lara answers with a Vornik tool | as today, its text goes to Vornik (the model is served there). Each tool call is recorded against its key |
| a recall query | Vornik's `memory_retrieval_audit`, now under a retention horizon |
| what Lara is told to remember | the `household` project, until forgotten. Spoken in any room |
| job results | Vornik's task store; spoken in the job's room or sent to the adults' phones. A failed run's phone notification carries Vornik's scrubbed error class, never the raw error |
| artifact download links | a short-lived URL, to the phones only, never spoken; it expires as Vornik sets it |
| the job list | the integration's store on the HA host |

No privacy between household members (operator, 2026-10-28). Nothing from Vornik's other projects
reaches the household keys.

## 12. Unverified, settled in the spikes

| id | question | why it matters | how |
|---|---|---|---|
| S1 | HA's MCP client completes OAuth against Vornik: discovery, a hand-registered public client, the HA redirect, PKCE, refresh; and **whether the token request with a placeholder secret is accepted or refused** (recorded either way) | layer 1 rests on it | one MCP entry, memory key, on the HA instance; Vornik's audit shows the token |
| S2 | HA accepts **two** MCP entries for the **same** URL, one per key | the two-key layout of §8 | add the second entry |
| S7 | HA lets a person switch off single tools of an MCP server (for example `memory_correct`) | decision 6 in §14 without a Vornik change | the MCP entry's options |
| S3 | the conversation's device reaches a script exposed to Assist, so `lara_schedule_job` knows the area | §5.3 `area` | a test script that echoes its context |
| S8 | a broker `delegate` stores the caller's `task_type`. The code passes it through (vornik-enterprise `internal/api/companion_broker.go:286`); not yet seen on a real run | §7 reconciliation by `run_ref` | delegate a read-only workflow with a `task_type`, then read the task |
| S5 | the model picks the memory tools at the right moments and not for device control | G4 | 30 scripted sentences through `ha_manage_pipeline process` with intents excluded: a local intent answers before the model is called (§4.3), so including intents would measure the wrong path. Device sentences only in the synthetic house |
| S9 | `status` and `result` on a failed or cancelled broker task return its state and a scrubbed error class, not an error of their own. If not: the notice says only "The <label> didn't finish", with no detail, and §11 drops the error-class line | §7 "didn't finish" notice, §11 | delegate a workflow that fails, then read it both ways |
| S6 | the §4.3 interval (`stt-end` to `tts-start` in the pipeline run) for a recall answer, and for a turn that calls no tool, before and after the tool sets are added | §4.3 | n ≥ 20 each |

Settled while writing this design, so not a spike: `list` does not return `task_type` today (read
in `companion_mcp.go`, 2026-12-13); §9 item 6.

## 13. Phases

| phase | what | done when |
|---|---|---|
| V0 | spike S1, S2, S6 (before) | both MCP entries connected, or the fallback chosen; baseline latency recorded |
| V1 | S7 (for decision 6); memory, with the `ttl_days` prompt rule and the weekly expiry check of §4.2 (#1109 later removes both): `household` project, `ha-memory` key, the tool set on Lara, the persona's memory section; S5, S6; test 8 | canary remembered and recalled on the satellite, with a 10-year expiry in `memory_list`; memory-answer latency recorded; test 8 green |
| V2 | results in the turn: `household-broker` with the three recipes, `ha-work` key, its tool set on Lara; test 8 for the work key | test 8 green; the latency budget of §4.3 met; "what did the digest say" answered from a real run; a binary artifact goes to the phone |
| V3 | integration `vornik` in mode P (§7; mode L follows #1110 and a confirmed S8), its tests 1 to 5 first, S8; HACS install | S8 recorded either way; tests 1 to 5 green and mutation-proven; a job created by a developer action runs, is pushed and is delivered once |
| V4 | schedules in the house: the three scripts, exposure, the integration's options; S3; tests 6 and 7 first | a one-off and a weekday job created by voice, run and announced; a night result held and released once |

V1 and V2 need no code and can ship before Vornik's integration exists. No phase waits for a
Vornik change: #1109, #1110 and #1111 are upgrades, each applied when it ships (drop the prompt
rule and the weekly check; turn on the looks; swap the redirect list for the preset).

**If S2 fails** (one MCP entry per URL), results by voice in the turn wait for V3. V1 ships
unchanged, because the memory key is on the ordinary project `household`. The work key cannot
share that entry: a key on a broker project gets no memory tools, and an ordinary key cannot run
broker workflows (§1.2). V2 is then not built, and V3 adds a fourth script, `lara_read_result`,
over the integration's `vornik.result`. Decision 8 in §14 records this.

## 14. Decisions for the operator

1. The two-key layout (§8), or one key if S2 fails.
2. The broker key's monthly budget (proposed 20 USD) and the first three workflows (§9.5).
3. Job caps: 10 active, 3 recurring.
4. Whether the youngest child's future assistant gets layer 1 at all. Proposed: no Vornik tool
   sets on it, as the voice design's family tier had.
5. Where long results go: both adults' phones (proposed), or the phone of whoever's satellite
   asked, which needs a per-room phone map.
6. Forgetting by voice (§8): keep it with the residual risk stated (proposed, as the house has
   no privacy between its members), or remove it. Removing it needs either HA to switch off one
   MCP tool (S7) or a Vornik key flag that grants `remember` without `memory_correct`.
7. The bounds of §5: 30 days ahead, 90 days for a recurring job, 12 runs a day, a 3 h catalog
   cache.
8. If S2 fails: accept that results by voice wait for V3 (proposed), or put both keys' work
   behind the integration from the start and skip layer 1 for work entirely.
9. Decided (operator, 2026-12-14): start with today's Vornik. V1 ships with the `ttl_days`
   prompt rule and the weekly check; V3 ships with push adoption. #1109 to #1111 are upgrades.

## Changes in rev 2 (2026-12-13, after review round 1, RED)

- F1: the workflow allow-list fails closed (sensor unavailable, empty or older than 24 h), and is
  named as a pre-filter; Vornik's gate is the enforcement (§5.3).
- F2: G5 restated as Vornik's enforcement; `when: now` defined; caps counted again by the run
  automation; recurring jobs end after 90 days; at most 12 runs a day (§2, §5.3, §5.4).
- F3: task map and hold queue persisted; pending entry written before `delegate`; a 30 s wait for
  an early push; unknown ids dropped and logged; dedup by task id; restart re-arms the queue (§7).
- F4: forgetting by voice is a stated residual risk and decision 6 (§8, §14, S7).
- F5: a numeric latency budget, a rollback order, and the 30-minute tool refresh as a revocation
  caveat (§4.3, §8).
- F6: the S2 fallback restated: memory is on an ordinary project, so V1 is unaffected; V2 moves to
  layer 2 (§13).
- F7: one path for "tell me later" once layer 2 exists; the MCP `delegate` cannot be hidden, and
  its slip is visible (§6).
- F8: the night hold names its trigger (the area's Magic Areas presence sensor) and says that with
  one bedroom satellite it ends in the morning (§7).
- F9: tests read the live expressions, straddle every bound, add the integration's restart and
  push cases and a memory-isolation check (§10).
- F10, F11: S1 records the placeholder-secret outcome; the privacy table covers phone content
  and download links (§9, §11, §12).
- Not changed: the review asked that a recurring job carry a per-job cost bound. Vornik records
  cost per key, not per job; the key's monthly budget and the per-day run bound are what exist.

## Changes in rev 3 (2026-12-13, after review round 2, RED)

- B3, M3, m2: the job store moved from HA's Local Calendar into the integration, which is its only
  writer. Local Calendar has no delete action a script can call, and a calendar anyone can edit
  cannot hold the caps. "Active" is defined; a recurring job counts once; past jobs leave the
  store; the excess-selection problem no longer exists, because nothing over the caps can be
  written (§5.2 to §5.4). S4 is withdrawn.
- B1: a lost `delegate` answer is reconciled through `list` and a per-run `task_type` (S8), with a
  fallback match, a retry limit and a phone message; pending entries are reconciled at start-up
  (§7).
- B2: a failed catalog refresh keeps its old refresh time; the bound is 3 h (three missed
  refreshes); two failures raise a repair issue (§5.3).
- M1: the per-day bound is derived from the task map in local time, survives restarts, and counts
  failed starts (§5.4).
- M2: the night hold is released on state, with presence already on, off and unavailable all
  handled (§7).
- M4: S2's failure is stated as "results by voice wait for V3" and is decision 8 (§13, §14).
- M5: the latency measurement point (`stt-end` to `tts-start` in the pipeline run), a fixed
  baseline, and the rollback as part of the failing phase (§4.3).
- M6: forgetting by voice restated: nothing enforces which notes may be refuted; recovery named
  (§8).
- m3: a push is accepted, then checked; §7 and §8 now say the same thing.
- m4: memory isolation tested in both directions (§10, test 9).
- m5: the reason for excluding intents from S5 is given (§12).
- §10 rebuilt around where the logic now lives, with every bound straddled and the wiring checks
  named for what they are.
- Not changed, and why: Vornik records cost per key, not per job, so there is no per-job cost
  bound today; adding one is a Vornik change this design does not propose. The key's monthly
  budget and the per-day run bound are the bounds that exist.

## Changes in rev 4 (2026-12-13, after review round 3, RED)

- F1, F12, F13, F15: the job calendar is read-only (no create, update or delete feature), so the
  two actions are the only writers; tested (§5.2, §10 test 1). The diagram is split into the turn
  and the later path.
- F2: the integration runs due jobs from its own timer; the house automation is gone. Missed
  occurrences: up to 15 minutes late run, older ones are reported (§5.4).
- F3, F4, F5, F21: one reconciliation rule. `delegate` is called once per `run_ref`, the match is
  on `task_type` excluding ids already in the map, and a late-found task is still adopted. Checking
  S8 in Vornik's code showed `list` does not return `task_type`, so that is now a stated Vornik
  change (§7, §9 item 6). The fallback match on workflow and time is withdrawn. The review's point
  that queueing can delay a task row does not hold: the row is created inside `delegate`.
- F7, F8, F20: the per-day bound counts integration runs only, and says so; MCP-started work is
  bounded by the key; task-map retention 30 days; the once-a-day message is persisted (§5.4).
- F9, F10, F22: the night hold is a state table with the 09:00 timer as a row; the night-mode
  reference names its document and entity (§7).
- F11: a one-off leaves the store when its run resolves, not when it starts; failed runs are not
  retried and are told (§5.2).
- F17, F18: cross-references fixed (§1.3, §6).
- F19: the crash case asserts exactly one repeat (§10 test 4).
- F23: the repair issue is raised once and cleared (§10 test 1).
- F24, F25: the key and tool-list checks moved to the tests against Vornik; the document says
  which tests are mutation-proven (§10).
- F6, F14: no change needed beyond §7's reworded push paragraph.
- Found while checking S8: a voice `remember` expires after 30 days by default. A per-key default
  TTL is now a Vornik change needed before V1 (§4.2, §9 item 7).

## Changes in rev 5 (2026-12-13, after review round 4, RED: no blocker, four major)

- M1: occurrences have an identity `{job_id, instant}` and a `fired` list written before
  `delegate`, so a restart or a late tick never starts one twice; wall-clock times in
  Europe/Prague with the clock-change rules stated; tests for both clock-change days and a late
  tick (§5.2, §5.4, §10 test 3).
- M2: the no-op exclusion clause is gone; the safety rests on `run_ref`, and an entry with a task
  id is never reconciled again (§7, §10 test 4).
- M3: the task map is a delivery record; job state lives in the job store (§5.2, §7).
- M4: the night table is ordered, first match wins, 09:00 first, so it covers every combination
  and the queue is empty after every 09:00 (§7).
- m1: the per-day bound counts attempted `delegate` calls (§5.4). m2, m3: what V3 and V1 do if
  the Vornik changes slip (§9, §14 decision 9). m4: the tests against Vornik are written before
  its changes. m5: S8 says which half is settled. m7: §5.2 points to §7's 36-minute window.
- §1.3 lists the two Vornik changes; V2 has an automated exit criterion.

## Changes in rev 6 (2026-12-13, after review round 5, RED: one blocker, five major)

- B1: the due-scan looks back over the same 7 days that `fired` keeps; longer outages produce one
  message, and several misses at once produce one message (§5.2, §5.4).
- M1, m1: every comparison is on UTC instants, with the local time resolved once per occurrence;
  the autumn late-tick and the day count on the autumn day are tested (§5.2, §5.4, §10 test 3).
- M2: Vornik's `list` change includes a filter on `task_type`, so an empty answer means absent; a
  failed `list` is not a look (§7, §9 item 6). Checked in code: `list` today returns at most 100
  rows over 14 days.
- M3: "resolves" restated: not-started is decided at about 36 minutes; a later find is delivered
  from the task map after the job has left the store; a one-off holds an active place until then
  (§5.2).
- M4, M5: the night table announces at or after 09:00 when someone is in the room, reacts to the
  satellite's state, and still leaves the queue empty after 09:00; holds are per result and
  delivered in arrival order (§7).
- m2: §6 says when the model's tasks can be told apart from the integration's (from V3).
- m3: the cache age is measured from the last successful refresh. m4: test 8 is not
  mutation-tested, and says why. m5: S8's settled half moved out of the spike table. m6: S6 uses
  §4.3's interval. V1 ships the TTL change first and settles S7.

## Changes in rev 7 (2026-12-13, after review round 6, RED: no blocker, four major)

- M1, M2, M4: the night table is now an ordered list of five steps, disjoint by construction;
  a result joining the queue is itself an evaluation, so one that arrives after 09:00 in night
  mode goes to the phone at once and the queue is empty after any evaluation from 09:00 on; the
  prose below matches the steps; three new cases in test 5 (§7, §10).
- M3: the task-map entry carries `task_id` and `state`, and every delivery (push or late
  adoption) checks and sets `state`, which outlives the job (§7).
- m1: `fired` and the due-scan share one boundary (strictly older than 7 days). m3: the per-day
  count's local date comes from the instant. m4: the three looks are at 1, 5 and 30 minutes after
  the failed call, and §5.2 says 30 minutes.
- Correction to the rev 6 notes: S8's code-read half was not moved out of §12. It stays there
  on purpose, because a real run has not confirmed it yet.

## Changes in rev 8 (2026-12-13, after review round 7, RED: no blocker, one major)

Round 7 enumerated the night steps over every combination and found a partition, the queue empty
after any evaluation from 09:00, and the 7-day boundary sound.

- Major 1: the task-map `state` now has a transition table naming the writer of every transition;
  `held` is written when the night steps keep a result, and the hold queue is the set of `held`
  entries; the push wait is keyed on `pending`; deliveries happen only from `running` or `held`
  (§7).
- Minor 1: §5.2 says the last of the three looks is at 30 minutes. Minor 2: the adoption-then-push
  order is tested (§10 test 4). Minor 4: the stray "Away: phone" is replaced by a note that Away
  never reaches the night list.
- Minor 3, for the record: the three cases rev 7 added to test 5 are "presence `off` with the
  satellite down before 09:00", "a result joining the queue at 09:30 with night mode still on" and
  "a push and a late adoption for the same task".

## Changes in rev 9 (2026-12-13, after review round 8, RED: no blocker, five major)

- Majors 1, 2: a failed or cancelled task is delivered as a "didn't finish" notice and ends
  `delivered`, so a repeated push is dropped and a restart does not repeat it (§7 table).
- Major 3: the look schedule belongs to the entry and runs to 24 h after `started`; failed `list`
  calls are not counted, and 24 h with no answer ends `not_started` with "couldn't check" (§7).
- Major 4: a push for an unknown task while an entry is `pending` triggers a reconciliation look
  for the pending entries, so a lost `delegate` answer is adopted by its own push (§7).
- Major 5, not taken: the per-day bound counts attempts, including lost answers, on purpose;
  §5.4 now says why.
- Minors: `ambiguous` and the 30-day drop are in the table; the final states are listed; S9
  added for `status`/`result` on a failed task; §10 says S1 settles §9 items 1 and 2; test 4
  checks that every state named in §7 is in the table.

## Changes in rev 10 (2026-12-13, after review round 9, RED: one blocker, one major)

- Blocker 1: a failed delivery (the `result` read, the announce or the notify) is retried at 5, 15
  and 45 minutes, falls back from the room to the phone, and after three failed phone attempts
  ends `undelivered` with a repair issue; the table has the rows (§7, test 4).
- Major 2: §7 says delivery is at-least-once, and why.
- Minors: `ambiguous` is deliberately not tracked past the phone message; §5.4 names its
  dependency on the task map's retention; S9 has a fallback.

## Changes in rev 11 (2026-12-13, after review round 10, RED: one blocker, one major)

- Blocker 1, major 1: the delivery ladder is one table of numbered attempts (a room route gets
  three room attempts and three phone attempts, a phone route three), and a `result` read failure
  is part of an attempt, so every route ends; the `undelivered` row cites the ladder (§7, test 4).
- Minors: `delivered` clears `retry_at`; one repair issue per `run_ref`, never cleared
  automatically; §5.2's "not started" now cites both of §7's exits.

## Changes in rev 12 (2026-12-13, after review round 11, RED: no blocker, two major)

- Major 1: a task still running 6 h after `started` is cancelled and reported as "didn't finish in
  time" through the delivery ladder, so a hung workflow ends too (§7, test 4).
- Major 2: §5.2's "resolves" is stated in §7's final states.
- Minors: the ladder table says what follows attempt 3; the 24-hour boundary is one instant; a
  stale-cache refusal at run time writes no entry and resolves the job (§5.4); §5.4's count
  names the crash case.

## Changes in rev 13 (2026-12-13, after review round 12, RED: no blocker, one major)

- Major 1: a run that §5.4 declines to start (stale cache, missed, 13th of the day) resolves at
  that moment, so a one-off leaves the store; §5.2 names both ways a run resolves, and test 2
  lists the three refusals.
- Minors: the 6 h give-up is `now − started > 6 h` and the `cancel` is best effort (test 4 adds the
  failing cancel); the phone attempts' gaps are stated; `not_started` comes at the third
  answering look or at 24 h, whichever is first; §5.2 names the give-up. Not taken: splitting
  test 4 and moving the change notes to an appendix (layout only).

## Changes in rev 14 (2026-12-13, after review round 13, RED: no blocker, three major)

- §5.2 gains a "How a run ends" table: seven ways, when each resolves, and what the household is
  told; the closing "That was the last one" is attached to the job's last occurrence on every row
  (majors 1 and 2).
- Major 1: every run refused by the per-day bound gets its own message, not one per day (§5.4).
- Major 3: the 24-hour rule is stated once: looks continue to 24 h, `not_started` is final only
  at 24 h (§7).
- Minor 5: the 6 h give-up fires at the first tick after the mark, however late. Tests 3 and 4
  carry the new cases. Not taken: splitting the S8 row (decided in rev 7).

## Changes in rev 15 (2026-12-13, after review round 14, RED: no blocker, two major)

- Major 1: "How a run ends" has nine rows: the outage of more than 7 days and the 6 h give-up have
  their own; the `undelivered` row and §7 both say the repair issue is the household's only notice,
  because the phone attempts were the ones that failed. Compared line by line against §5.4 steps
  2 and 3, §5.4 "Missed occurrences", §7's state table, "A task that does not end" and the
  ladder.
- Major 2: test 3 now asserts one message per refused run, matching §5.4 and the table.
- Minors: §5.4 cites §5.2's 7-day boundary instead of restating it; the table's cells give one
  bound each; "Active" points at the table.

## Changes in rev 16 (2026-12-13, after review round 15, YELLOW: no blocker, one major)

- Major 1: "That was the last one" is tied to the occurrence, not to the row: only a recurring
  job's last occurrence at or before `until` carries it, whichever row it ends by; a one-off
  never does (§5.2, tests 3 and 4).
- Minors: the table's lead-in says how rows 3 and 4 are bounded (the first tick after an outage)
  and that rows 1 to 4 write no task-map entry; the 7-day boundary is straddled in test 3; row 3
  cites §5.4's batching; the 14th-run case names the count source.

## Changes in rev 17 (2026-12-13, after review round 16: no blocker, no major, four minor)

- `until` is inclusive, and "Active" says so; a one-off given up at 6 h leaves the store when the
  ladder ends; the table's lead-in names rows 3, 4 and 6 as decided at the first tick after the
  mark; test 4 discriminates both.

## Changes in rev 18 (2026-12-14, operator: start with what exists)

- Nothing waits for Vornik. The three changes are filed as #1109 (per-key note expiry), #1110
  (`list` and `task_type`) and #1111 (HA redirect preset) and become upgrades.
- §4.2: until #1109, the prompt passes `ttl_days: 3650`, and a weekly expiry check catches a
  note filed without it.
- §7: each run has its own push token, so a push names its run; without #1110 a lost `delegate`
  answer is adopted by its push, and a run that never pushes becomes `unconfirmed` at 6 h (new
  state, final at 24 h); the looks are kept for when #1110 ships, and the integration picks the
  mode from the `list` tool's schema. The 30-second wait for a push that beats step 3 is gone:
  the token names the entry.
- §9: keys are minted at sign-in through `member_projects` (2026.12.3); the HA redirect is listed
  by hand until #1111. §1.2 records what 2026.12.3 adds. Decision 9 is settled.

## Changes in rev 19 (2026-12-14, after the review of rev 18, RED: two blocker, four major)

- §7 opens with the two modes: P (push only, today) and L (looks, after #1110 and a confirmed
  S8). The switch is the `task_type` input in the `list` tool's schema (today it has `limit`,
  `status` and `project`, read in code). An open entry keeps the mode it was created in. The
  state table marks the rows live in one mode only (blocker 1, majors 1 and 2).
- Blocker 2: in mode P a task that starts, never pushes and is still running at 24 h is not
  tracked or cancelled; this is stated as an accepted limit of mode P, and §5.2's table gains
  the `unconfirmed` row (ten rows; major 3).
- Major 4: test 4 covers the mode switch both ways, the 24 h end of `unconfirmed`, a push after
  it, and the untracked task.
- Minors: one rule for pushes; the weekly expiry check has an owner; `member_projects` is
  2026.12.3, not a filed change; S8 is recorded at V3's exit.

## Changes in rev 20 (2026-12-14, after the review of rev 19, RED: one blocker, one major)

- Blocker 1: an `unconfirmed` entry becomes final at 24 h silently; the household's notice is the
  6 h message, and §5.2's row and §7 both say so.
- Major 1: the per-day bound counts `pending` and `unconfirmed` entries on purpose (§5.4), with
  the 13th-run case in test 4.
- Minors: §5.2's `not_started` row is marked mode L and carries the "couldn't check" variant; the
  `pending → running` row is split by mode; the mode is read from the last successful
  `tools/list`.

## Changes in rev 21 (2026-12-14, after the review of rev 20, YELLOW: one major)

- Major 1: §5.2's `not_started` row matches §7: told at the third answering look, still looked at
  until 24 h, a late find delivered as late, final at 24 h; test 4 has the case.
- Minors: "final" is defined once; the 24 h exit of `pending` in mode L does not depend on a look
  answering; §5.2's lead-in names the `unconfirmed` exception; §5.4 says why retention covers the
  count.

## Changes in rev 22 (2026-12-14, after the review of rev 21, YELLOW: two major)

- Major 1: §5.4's reason for counting is the retention invariant: an entry is dropped only at 30
  days, never on reaching a final state.
- Major 2, not a defect: a `pending` entry never holds a task id, because step 3 writes the id and
  `running` in one store write; §7 now says so, and test 4 asserts it.
- Minors: the MCP-push sentence gives the right reason; the schema read dates agree; §5.2's
  `ambiguous` row is marked mode L; test 4 straddles mode L's 24 h `pending` exit.

## Changes in rev 23 (2026-12-14, after the review of rev 22, YELLOW: one major)

- Major 1: §5.2's `unconfirmed` row names both instants: the run resolves at 6 h (the household
  is told and a one-off leaves the store), and the task-map entry stays open to 24 h only to
  catch a late push; test 4 ties the two together.
- Minors: §7's push paragraph says adoption moves the entry to `running` in the same write;
  §5.2's lead-in gives one antecedent per clause.
