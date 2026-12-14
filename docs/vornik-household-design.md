# Lara and Vornik: household memory, scheduled work and results by voice

Status: design, 2026-12-14, rev 47; stage 2 built in ha-vornik 0.3.0 (rev 1 to rev 14: companion review RED; rev 15: YELLOW; rev 16: no blocker or major; rev 18 starts with today's Vornik, see its note; rev 19 and 20 after its reviews; see the change notes at
the end). Nothing here is built; rev 24 moves memory into the integration, after V1's first
measurement failed (§4.4). This document replaces phase P5 of
`docs/voice-assistant-design.md` ("Vornik integration") and amends, for this house, Vornik's own
design for the same epic ("Home Assistant agent: Vornik as tools behind Assist", vornik-enterprise
`docs/low-level-design/2026-10-24-home-assistant-agent-design.md`, GitHub #520). The rest of the
voice design (wake word, satellites, speech rules) is unchanged.

> **Moved (2026-12-14).** The integration's own design is now authoritative in
> [`grinco/ha-vornik` `docs/design.md`](https://github.com/grinco/ha-vornik/blob/main/docs/design.md),
> and its plan is that repository's GitHub issues, by milestone. This document keeps this
> household's choices and the review history. Where the two differ on how the integration
> works, ha-vornik wins.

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

- **Layer 1: two tool sets on Lara's agent.** Memory is the `vornik` integration's own LLM API,
  "Vornik memory": `recall` and `remember` on a **household memory project**, over a
  companion key the entry holds: minted by hand and used on the LAN (recommended, memory-only;
  §8 records the unencrypted LAN), or taken through OAuth (§4.4). Through HA's MCP client
  it cost 0.8 s at p90 on every turn, against a 300 ms budget (§4.3), so it moved at rev 24.
  Work is HA's MCP client against Vornik's companion MCP endpoint, signed in with OAuth (§9 item 3; HA's MCP client
  takes no static key), on a separate key held by HA's MCP entry until V3 (§4.4): `catalog`, `delegate`, `status`, `result`, `list` and the artifact tools. Asks 1
  and 3 are met here, inside the turn.
- **Layer 2, a thin integration: the clock and the voice back.** The integration keeps the
  schedule in its own persisted store and shows it as a read-only calendar entity. When a job is due, HA asks Vornik to run it. When Vornik finishes, it pushes to
  HA, and HA speaks the result in the right room, or sends it to a phone. This needs a small
  custom integration, `vornik`. It is a reduced form of Vornik's planned slice H2 (#523). It
  owns the job store, starts the runs, keeps the task map, and receives Vornik's completion
  pushes on a webhook. Ask 2 is met here.

**Start with what Vornik has today.** Nothing in V1 waits for a Vornik change. Four changes
would make the design better and are filed: a per-key default expiry for notes (#1109), `list`
returning and filtering by `task_type` (#1110), a Home Assistant redirect preset (#1111), and
OAuth keys offered only the tools they need (#1112), which V2's work key needs before §10
test 8 can go fully green.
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
| tools a key is offered | **filtered by the key**: `tools/list` offers exactly what the gate allows (`companionToolsFor`). A memory-only key (`DelegateDisabled`) has no task tools; a broker-project key has only the broker tools and **no memory tools** (`brokerProjectTools`, `internal/api/companion_broker.go:42`: `catalog`, `delegate`, `status`, `result`, `cancel`, `list`, `list_artifacts`, `read_artifact`, `whoami`, and the diagnosis tools `task_logs`, `task_explain`, `daemon_log`, `doctor`); memory tools need `memory_read` / `memory_write` | `internal/api/companion_admin.go:87`, `companion_broker.go:119` |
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
| no Vornik change needed for memory or results | none is needed to start; four would improve it and are filed (§9 items 6 to 9: #1112 OAuth keys offered only the tools they need; #1110 `list` with `task_type`, #1109 a per-key default expiry, since a voice note otherwise expires after 30 days, #1111 an HA redirect preset) |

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

**Rev 46:** the work half below (the "Vornik work" MCP entry and its broker key) is superseded by §15.2; memory stands.

In the turn (layer 1):

```
 satellite ─► Lara pipeline: STT ─► local intents (instant) ─► no match ─► Lara agent (LLM)
                                                                             │ AI tool sets
   Device control (Assist API; includes the scripts exposed to Assist) ◄────┤
   LLM API "Vornik memory" (integration vornik, 2 tools; LAN key or OAuth) ── ha-memory ──► household ◄───┤
   MCP "Vornik work"   ── key ha-work   ──► Vornik project household-broker ◄┘
```

Since rev 24 the memory tool set is the integration's own LLM API, not an MCP entry (§4.4): the
MCP entry offered fifteen tools and failed the time budget. Memory therefore needs the
integration's first slice, and is no longer "no code".

Later (layer 2, the integration `vornik`):

```
 script lara_schedule_job / lara_cancel_job ─► action vornik.schedule_job / cancel_job
                                                 (the only writer of the job store)
 the integration's own timer: a job is due ─► checks ─► Vornik delegate(notify = webhook)
 Vornik push {task_id, state} ─► webhook ─► result ─► speech ─► satellite or phone
 calendar.vornik_jobs: a read-only view of the job store
```

Lara speaks to Vornik in the turn only through these two tool sets. Everything that happens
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
- Key `ha-memory` on it: `memory_read`, `memory_write`, no skill scopes. **Since rev 27 it is
  minted by hand** with `vornikctl companion` (memory read and write, `--no-delegate`, no
  `--workflows`), which makes it memory-only: its `tools/list` is the memory tools and `whoami`,
  no task tools (§4.4). **If the OAuth path is taken instead (correction, rev 24):** a key minted
  at OAuth sign-in is never delegate-disabled (nothing in `companion_oauth_*` sets
  it), so its `tools/list` also offers the task tools, fifteen tools in all. #1112 asks for
  memory-only OAuth keys and a per-key tool list. Since §4.4 the key is held by the integration,
  which calls only `recall` and `remember`; the extra tools stay callable by anyone holding the
  key, which is the integration alone.
- What goes in: what people tell Lara ("remember..."), and documents the operator chooses to
  ingest on purpose (appliance manuals, warranty dates, the bin calendar) through
  `companion-rag-ingest` into this project. Nothing is copied in from other projects.

### 4.2 How Lara uses it

The memory section below is the **"Vornik memory" API's own prompt** (since rev 26), not part of
the persona prompt. HA adds an API's prompt only while the API is registered and selected, so the
instructions can never be ahead of the tools: a wrong key, or a setup that has not finished,
leaves Lara with neither. Its text is kept short, because it is in every prompt too:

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
  per key (§9 item 7, #1109). **Since rev 24 the model never sees the argument:** the
  integration's `remember` tool (§4.4) sends `ttl_days: 3650` (Vornik's maximum) on every call,
  in code. The prompt rule and the weekly expiry check of rev 18 are dropped: the integration is
  the only writer of notes into `household` through Lara, and its test pins the value. Notes
  filed by the operator's own tools are not covered; they take Vornik's 30-day default unless a
  TTL is passed (§8). #1109 is then a
  tidy-up, not a need. The tool takes an optional date, which it sends as `event_time`
  ("on Friday" becomes that Friday), so recall by date works.
- A remembered note is **unverified**, and Lara says so: "Noted. It's marked unverified." No
  confirm step exists in Vornik (#520 §16 A3). Lara must not say "confirm it in Vornik".
- **Corrections by voice (rev 38, §4.5):** "no, I said Wednesday" or "forget that" right after
  a note came up. The operator asked for it (2026-12-14): misheard notes are common, and
  forgetting them by hand is impractical. Rev 24 had left it out.
- Answers from memory name their age ("you told me in March").

### 4.3 What it costs in time

A `recall` took 0.5 to 2.2 s when measured (#520 §1.4), and the model needs a second pass to
answer from the hits. The voice design's 3 s target therefore covers answers **without** a Vornik
tool. Memory answers get their own target: speech starts within 5 s at p90.

Every tool set added to the agent lengthens every prompt that reaches the model, because HA merges
the sets into one list. Device control is not affected: local intents answer before the model is
called. What can get slower is every other turn. **Budget:** with the Vornik tool sets added, the
time Lara's agent takes on a turn that calls **no** tool may rise by at most 300 ms at p90 (n ≥ 20,
the same 20 sentences before and after, S6). The quantity is the `conversation.process` interval
timed inside HA (below); it stands in for `stt-end` to `tts-start` of the pipeline run, which holds
the same intent stage and cannot be read with the tools used here.
The baseline is recorded in this document at V0 and is the fixed reference for every later
re-measurement. **A rise above 300 ms fails V1 or V2**, and the rollback is part of that phase:
deselect whichever Vornik tool set is selected: at V1 the "Vornik memory" API; at V2 the work
set first, then memory, re-measuring after each step. Deselecting an API stops only that tool set. Uninstalling the integration is not
a latency rollback: it would also stop schedules and delivery (§9 item 4).

**How it is measured (V1, 2026-12-14).** The pipeline-run events cannot be read through the
tools available here, so each turn is timed inside HA: a script records the time before and after
`conversation.process` on Lara's agent. That interval is the intent stage, which is what
`stt-end` to `tts-start` contains. Runs with and without the tool set alternate, 20 fixed
questions per pass, two passes each; the first pass of the day is discarded as a cold start
(its p90 was 4.6 s). **Baseline (Lara on device control only): median 1.31 s, p90 1.72 s
(n = 40).**

**Results with the "Vornik memory" API (rev 40).** Each row is one session; the comparison holds
only within a row, because the same questions without the tool set moved between sessions:
their mean went from 1242 to 1828 ms.

| session, 2026-12-14 | device control only: mean, median, p90 | with "Vornik memory": mean, median, p90 | rise at p90 |
|---|---|---|---|
| two tools (`recall`, `remember`), ha-vornik 0.1.x | 1242, 1194, 1605 ms | 1330, 1258, 1750 ms | +145 ms: passes |
| three tools (with `correct`), ha-vornik 0.2.1 | 1828, 1548, 2946 ms | 1544, 1458, 2120 ms | none measurable: passes |
| three tools, ha-vornik 0.2.1, local model (rev 41) | 410, 342, 651 ms | 371, 321, 593 ms | none measurable: passes |

n = 40 per column (two passes of 20 questions). Each verdict compares the two columns of its own row, not the V0 baseline
above, because of that drift; the V0 baseline stays the reference for a change of model. In the second session the run with the tool set came out faster, which no
prompt can cause: the variation between turns (single turns up to 6 s) is larger than the third
tool's cost, which is therefore below what this method resolves. Most of the time per turn is
the model's inference and prompt processing, not the tools (operator's reading, 2026-12-14);
moving Lara to a local model is being tried, and the budget is measured again on that model.

**On the local model (rev 41).** The first two rows ran on Nemotron Super through OpenRouter (a
hosted model, reached through the same Ollama entry). The operator then moved Lara's agent to a
local model, `qwen4-35b-a3b-qengine`, and the third row was measured the same day by
the same method. Against the V0 baseline (median 1.31 s, p90 1.72 s, Nemotron Super with
device control only), the same no-tool questions now take 342 ms at the median and 651 ms at p90 with
device control only, and 321 ms and 593 ms with "Vornik memory" selected (row 3): about four times faster at the median and three times at p90. This is
the change of model the V0 baseline is kept for; it is consistent with the operator's reading that
the time was the model's, though one session on another model does not isolate the cause. The
tool set's cost is again below what the method resolves: as in the second session, the column
with the tool set came out faster, which is noise, not a saving. The first turn after a change to the
agent's settings took 1.5 s (in the device-control column), consistent with the changed prompt being
processed afresh; it is kept in the numbers. **Memory answers** (a smaller sample, outside the
no-tool method: one pass after the no-tool passes, nothing discarded): ten turns that call
`recall` (six distinct questions, four of them asked twice) took a mean of 1.05 s, median 0.92 s and 1.66 s at p90. That is the agent's part of the
5 s target for memory answers (speech start also includes speech recognition and the first audio,
not measured here), and it leaves most of the 5 s for them; the model called `recall` on each and answered from its result.

**Prompt length (rev 44).** The 60-word cap on the memory prompt (§4.5) was set in rev 38 to keep
the prompt from growing, not from a measurement. Rev 44 measures it on the local model, with
everything else in the context as it is in use: Lara's own prompt (69 words), device control with
the 107 entities exposed to Assist, and the three memory tools' schemas. Filler instructions about
notes, written so as not to shorten answers, were appended to Lara's prompt so that the memory part
came to 60 (none added), 120, 250, 500, 1000 and 2000 words; the sizes double so that a rise shows
where it starts. Each size ran the same 20 general questions twice, once in a round of ascending
sizes and once in a round of descending ones, so that drift over the hour falls on every size alike
(n = 40 per size, a fresh conversation for each question, one warm-up question per run
discarded). Answer length did not change with size (113 to 127 characters on average).

| Memory part | mean | median | p90 | median, round 1 / round 2 |
|---|---|---|---|---|
| 60 words | 486 ms | 400 ms | 941 ms | 322 / 496 ms |
| 120 words | 640 ms | 407 ms | 1163 ms | 400 / 531 ms |
| 250 words | 599 ms | 461 ms | 1234 ms | 436 / 530 ms |
| 500 words | 557 ms | 419 ms | 1143 ms | 410 / 433 ms |
| 1000 words | 599 ms | 472 ms | 1354 ms | 490 / 436 ms |
| 2000 words | 670 ms | 499 ms | 1186 ms | 568 / 463 ms |

The same prompt measured 322 ms and 496 ms at the median in its two rounds: the drift between runs
is as large as any effect of length, so a single difference below about 150 ms means nothing here.
Read that way, the medians rise slowly, about 100 ms from 60 to 2000 words, and only at 2000 words
does a bootstrap interval of the median's difference from 60 words exclude zero (+22 to +317 ms).
The cost of length is well inside the 300 ms budget up to 1000 words. It is small because the
model processes an unchanged prompt once and reuses it; the first turn after any change to the
agent's settings took 0.8 to 1.9 s, which is when the length is paid. **The cap is therefore 250
words** (§4.5): room for plain sentences instead of compressed ones, a quarter of the length where
a cost first shows, and short enough that the memory instructions do not crowd Lara's own. One of
the about 250 general questions asked during the sweep logged a recall; the log does not say
which, and the run it fell in was not one whose answers were kept.

### 4.4 Memory through the integration (rev 24)

> Integration design: see ha-vornik `docs/design.md` §2, 5. Kept here as history.


The first V1 measurement put the MCP entry on Lara and asked the same 20 questions, none of which
calls a tool: median 1.64 s, p90 2.53 s (n = 40), a rise of 0.8 s at p90 and 0.5 s on average for
the same question. That fails the budget, and the entry was taken off Lara the same night. The
cause is not measured. The leading hypothesis is the tool list: the OAuth key is offered fifteen
tools (§4.1) whose descriptions run to hundreds of words, and HA puts every one into every prompt.

So the memory tool set is the integration's own LLM API, registered with HA as **"Vornik
memory"**, with exactly two tools and a one-sentence description each:

| tool, argument | bound | outside it |
|---|---|---|
| `recall(query)` | 1 to 200 characters after trimming | "I couldn't understand what to look for." |
| `remember(note)` | 1 to 500 characters after trimming | "That's too long to note; say it shorter." |
| `remember(date)` | optional; an ISO calendar date (`YYYY-MM-DD`, nothing else) from 1 year ago to 10 years ahead | the note is kept, without `event_time`, and the value is logged: an unparseable value ("next Friday", "2026-02-30", a date with a time) is treated as out of range, never as an error |

- **`recall`'s description (rev 43)** names what it covers: "Look up what the household told
  you: people, ages, birthdays, plans, arrangements, past events." Before, a question about the
  household's members was answered from the names Home Assistant exposes, without a recall. It
  sits in the tool's schema, not in the 60-word prompt. Each recall is logged at INFO with the
  number of hits returned to the model after the 600-character cut (0 included), never the
  query or a note's text. **The prompt (rev 43, operator)** now opens "Always use recall before
  answering about the household, its people, past or arrangements; not for devices or general
  knowledge.", and "If a note is wrong, or to forget or merge notes, use correct." becomes "To
  fix, forget or merge notes, use correct." to stay at 60 words; §4.5's other sentences stand.
- `recall` asks Vornik for 5 hits (`limit: 5`; 3 before rev 42) and returns each with its age in words ("in
  March", "3 days ago", from `event_time` when set, else `created_at`). The integration then
  truncates in hit order: whole hits are dropped from the end until the text, age lines
  and newlines included, is at most 600 characters; a first hit whose line is longer than that
  alone is cut so that the line, "…" included, is exactly 600. No hit: "I don't have anything about that."
- `remember` sends the note, `ttl_days: 3650` and, when the date is in range, `event_time`, and
  returns "Noted. It's marked unverified."
- **Time and errors, both tools:** 4 s of wall clock for the whole Vornik round trip, measured
  from the tool call, with an OAuth token refresh inside it (the client fetches the token inside
  the same bound; a static key needs none); no retry; the request is cancelled at 4 s. A
  timeout or any error returns "I can't reach my memory right now". The integration logs the
  Vornik error text on the HA host (§11); it is never returned to the model, so it is never read
  aloud.

**Topology:** the integration holds one config entry per Vornik key. V1 creates one, for
`household`; the work key stays in HA's MCP entry until V3 (§6).

**Two ways to sign in** (operator, 2026-12-14), chosen in the entry's setup:

- **A static companion key on the LAN (recommended).** The operator's Vornik admin mints a key
  on `household` with `vornikctl companion` (memory read and write, delegate disabled), and the
  entry holds it with Vornik's LAN address. Such a key is memory-only, so its `tools/list` is the
  memory tools alone: the narrowness #1112 asks for OAuth keys, today. On the LAN each request
  costs 0.1 ms against a median of 56 ms (p90 64 ms) through the public Cloudflare tunnel
  (operator's measurement, 2026-12-14); that saves time on every turn that calls a tool, not on
  the no-tool turns of §4.3's budget. The key travels unencrypted on the house network; §8.
- **OAuth through the public address**, as S1 proved, with the client registered by hand (§9 item 2): HA's Application Credentials (kept per
  integration, so the client is entered once more for `vornik`), and the operator picks
  `household` on Vornik's consent page.

The way is chosen once per entry; replacing the key means removing the entry and setting it up
again (revocation is in §8).

**The registration gate.** On setup the integration reads `tools/list` and calls `whoami`, which
every key is offered and which returns the key's `project_id`. If the key is not offered both
`recall` and `remember`, **or** its project is not the entry's expected project (an option,
`household` by default), the integration registers no memory API, raises one repair issue naming
the entry, and logs the tool names and project it saw. Otherwise it registers the API. The
project check is what stops a key with memory scopes on the wrong project (for example a
mis-set `member_projects` entry on `household-broker`) from pointing Lara's recall at it, the
outcome §4.1 exists to prevent. A `tools/list` or `whoami` that fails leaves the entry to retry
setup, HA's usual path.

What it gains besides time: an LLM API tool receives the asking device in its `LLMContext`
(§1.1), which an MCP tool does not. V1 does not use it.

**Re-measurement:** the same method, the same baseline, on the same no-tool questions with the
"Vornik memory" API selected; the budget is the same 300 ms. The time of a recall answer is
recorded separately against its own 5 s target. The two tools' schema and the API prompt are
counted in words at V1 and recorded here (estimate before then: about 120 words). If the integration's
API also fails, V1 stops (rollback as in §4.3) and the cause is measured (a turn timed with an empty tool that has the
same names) before anything else is tried.

### 4.5 Corrections by voice (rev 38)

> Integration design: see ha-vornik `docs/design.md` §5. Kept here as history.


A third tool, `correct`, refutes **one note that came up on the same satellite in the last 10
minutes**, and can store the right fact in its place.

- **Arguments:** `which` (required, 1 to 200 characters: the wrong note in the speaker's words);
  `right` (optional, 1 to 500, the same bounds as `remember`'s note; its description says to pass
  it only if the speaker said the correct fact, rev 39) and `date` (optional, the
  same rule as `remember`'s).
- **What it can reach.** The integration keeps a list of recent notes for each `device_id`. HA
  passes no conversation id to a tool, so typed chat without a device shares one list. The list
  holds every `recall` hit returned to Lara (Vornik's `chunk_id` and text) and every note
  `remember` stored **and Vornik admitted** (its text). Each entry expires 10 minutes after it is added to the list; the list holds
  at most 10 entries, newest first, and is kept in memory only. **The same text is one entry
  (rev 39):** when a note is added again, by `recall` or `remember`, the older entry with that text
  (compared ignoring surrounding spaces) leaves the list and the new one goes first. The new entry
  keeps its own chunk id if it has one (so when both have one, the new id wins), and otherwise
  takes the older entry's (which may be none). An older note is reached by asking about it first ("what
  do you know about the bins?"), which puts its hits on the list.
- **Choosing the note.** With one entry on the list it is that one. With more, each entry's score
  is the number of distinct words that appear both in its text and in `which`, a word being a run
  of 3 or more letters (digits and punctuation split words), compared whole and ignoring case. The
  entry with the strictly highest score, at least 1, is chosen; equal top scores are a tie.
  If no entry has a strictly highest score of at least 1 (a tie at the top, or no shared word),
  nothing changes and Lara asks "Which one: a; b; c": the newest three entries, newest
  first, each cut to 60 characters with the "…" inside the 60. **One note per call, never more.** With an empty
  list: "I can only change a note that just came up. Ask me about it first."
- **Finding a written note's id.** `remember` returns no chunk id (it returns an `artifact_id`
  and an admission decision). For a note the integration wrote, it calls `recent_memory` (20
  entries, newest first, which lists a note before its embedding is ready, unlike `recall`) and
  takes the newest entry whose snippet is the note: equal, ignoring surrounding spaces, or, since
  Vornik cuts a snippet at 240 bytes and adds "…", the note starts with the snippet's text before
  the "…" (a broken last character dropped). Without such an entry nothing changes: "I couldn't
  find that note to change." If the entry found is already refuted, Vornik flips nothing
  (`refuted_count` 0) and Lara says the same sentence; nothing is written.
- **The refutation:** `memory_correct` with `chunk_ids` set to that one id and `reason`
  `forget_command`. Never the claim-search mode (`wrong_claim`), which refutes whatever matches
  closely, and never the `correction` field, which Vornik stores as verified and protects from
  later correction: a misheard correction would then stick. A refuted note is excluded from
  `recall`, not deleted, so the operator can restore one. The integration relies on Vornik for
  that exclusion and does not filter refuted ids itself.
- **The replacement.** If `right` is given, it is stored as a normal `remember` after the
  refutation succeeds: unverified, `ttl_days` 3650, and it joins the list like any admitted
  note. If the refutation fails, nothing is written.
  If the refutation succeeds but the new note fails: "I forgot the old note, but I couldn't note
  the new one."
- **Time:** each Vornik call is bounded at 4 s as in the bounds above, and the whole tool at 8 s.
  There is no retry. The 8 s cover `correct` alone; a `recall` asked first, to put an older note
  on the list, is its own tool call with its own 4 s bound (§4.4). The 8 s run from the tool call and cover, in order, `recent_memory` (only
  for a note the integration wrote), `memory_correct` and, when `right` is given, `remember`. If
  they run out after the refutation succeeded, Lara says "I forgot the old note, but I couldn't
  note the new one."; before it, "I can't reach my memory right now."
- **Sentences:** "Done, I've forgotten that." / "Done, I've replaced it. The new note is
  unverified." The entry refuted leaves the list.
- **Log (rev 39):** every way `correct` ends is logged, with ids only, never a note's text. At
  INFO: an unclear choice (with the number of entries), a written note not found in
  `recent_memory`, the chunk id with Vornik's `refuted_count` (0 is logged too, then "not found by
  Vornik"), and, when `right` was given, "replacement noted" or "not noted". A Vornik call that
  fails or runs out of time is logged as a warning, as for the other tools.
- **Prompt:** "You cannot forget notes." becomes "If told a note is wrong or to forget it, use
  correct." and the rest is shortened, so the prompt stays at most 60 words (rev 44: at most 250,
  measured in §4.3; the 60-word text stands until it needs the room). **Rev 42:** "If a note is
  wrong, or to forget or merge notes, use correct. If recall lacks a fact, say you have no note,
  not that you weren't told." (60 words in all, with "Give each note's age; it's unverified." and
  "dated if about a day" shortened to fit). **Merging** needs no new tool and keeps one note per
  call: for N notes it is N `correct` calls, the first with `right` set to the combined text (which
  refutes that note and stores the combined one) and the others with no `right` (each refutes one
  note); `correct`'s description says so. Each is its own tool call with its own bounds, so every
  note merged must be on the list (one `recall` of up to 5 hits puts them there). Nothing is pushed
  out during a merge: the recall adds at most 5 entries, the first call takes one off and adds
  the combined note, and each later call takes one off, so the list never holds more than 6 of
  its 10 entries from the merge (only 5 other notes coming up in between could push one out). A
  merge is therefore at most 5 calls, each bounded at 8 s. If one call fails, the others stand, and its own sentence says what happened to
  that note; a note that has expired or been pushed out of the list gets "I can only change a note that just came up. Ask
  me about it first." The prompt cost is
  measured again with the third tool, against the same 300 ms budget: the third tool's cost is below
  what the method resolves (§4.3, rev 40).

**`remember`'s admission (rev 38).** Vornik answers a note with a `decision` and counts of
`admitted`, `quarantined` and `rejected`. A note with nothing admitted is not kept, so Lara says
"I couldn't keep that note." and not "Noted". Before rev 38 she said "Noted" either way.

**The MCP route is not dropped.** Once #1112 ships, a memory-only key offered two tools could
serve memory without the integration; the choice is then made by measuring both.

## 5. Schedules by voice (G2), layer 2

**Rev 46:** superseded by §15.3. Vornik's schedules own the cadence; §7's delivery is kept and reused by §15.2.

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
| started, then given up at 6 h (§7) | the give-up starts at the first tick at or after `started` + 6 h; the run resolves when the ladder ends, `delivered` or `undelivered` (below) | "The <label> didn't finish in time" |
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
3. **A per-day bound:** at most 12 runs started **by the integration** per local
   calendar day (Europe/Prague). The count is derived from the task-map entries whose `started`
   instant falls on today's Europe/Prague calendar date (an entry exists only for a run that reached `delegate`; the refusals of steps 2 and 3 write none, §5.2 rows 1 to 4, so they never count), whatever became of them, `pending` and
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

**Rev 46:** superseded by §15.2 (results of work started in the turn) and §15.3 (scheduled results).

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

> Integration design: see ha-vornik `docs/design.md` §6.4 and 6.5. Kept here as history.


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
   occurrence, label, workflow, area, deliver, started, task_id, state, push_token}` (rev 46 adds
   `waiting_since`, set on entering `waiting`; the 72 h re-notice counts from it) with no task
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
| `running` | `waiting` | rev 46, §15.2: a `status` read (or, after #1114, a push `input-required`) reports the task awaiting input or approval; the phones are told once "The <label> is waiting for you in Vornik" |
| `waiting` | `running` | a `status` read reports it running again, or a push for it arrives |
| `waiting` | `delivered`, `held` or (same state, `attempts` + 1, `retry_at` set) | it ended while waiting: handled exactly as an end seen from `running` (night hold, ladder) |
| `waiting` | (same state) | 72 h in `waiting`: the phones are told once more |
| `waiting` | `undelivered` | as from `running` |
| `waiting` | (dropped) | the entry is 30 days old |
| any | (dropped) | the entry is 30 days old |

**A task that does not end.** An entry still `running` when `now − started` exceeds 6 h, with no
end seen by push or by `status`, is given up at the first tick at or after `started` + 6 h,
however late that tick is. A `waiting` entry is exempt (rev 46, §15.2 delta 4): its clock is
the household's, not the task's. For a `running` entry the integration calls `cancel` for the task and delivers "The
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
`undelivered`, `ambiguous`, and `not_started` once 24 h have passed since `started`. `waiting`
(rev 46) is not final: it is exempt from the 6 h give-up, its own bound is the 72 h re-notice, and
it ends at the 30-day drop like any entry. Looks run until 24 h after `started` and no further: a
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
that is not final; that token names the entry. Every other push (one whose token names no open entry, a push for a
`delivered` entry included) is dropped and logged. A push for a `waiting` entry (rev 46) moves it to `running`, and it is then
handled as an end seen from `running`. A push for a `pending` or `unconfirmed` entry writes
the push's `task_id` into it and moves it to `running` in the same store write (adoption, which
also covers a push that beats step 3). A push whose
`task_id` differs from the one the entry already holds is dropped and logged.
This catches a push that reaches the webhook for a task the entry did not start. Tasks
started over MCP in the turn pass no `notify` and never push at all. A restart during that wait loses nothing: the push is only a prompt, and the
start-up check reads every open entry with `status` anyway.

The dedup key is the `task_id`, and the record is the entry's `state`, which lives in the task map
and so outlives the job. A delivery is attempted only from `running`, `held` or `waiting` (rev 46), whichever path
triggers it (a push, a late adoption, the start-up check, a hold release), and the entry is set to
`delivered` after the announce or notify call returns. A push for an entry already `delivered` is
dropped. A crash between the two repeats that one announcement at the next start-up, which
is preferred to losing it (#520 §5); later pushes for the task are then dropped. The integration
acts on the state it reads with `result`, not on the state in the push.

- Push `completed` → `vornik.result` → `speech` field. No `speech` field: "Your <label> is
  ready", and the content goes to the phone.
- `failed`, `canceled`: "The <label> didn't finish." The detail goes to the phone notification
  only.
- **Where:** the job's `area` satellite (rev 46: the entry's `area`, §15.2 delta 1), if the area has one and its state is not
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

**Rev 46:** the work rows below are superseded: the `ha-work` broker key and HA's MCP entry by §15.2, the job caps and the job calendar (§5's job store) by §15.3. The memory rows stand.

| control | what it bounds |
|---|---|
| two keys, each on one project | **rev 46: the work half of this row is superseded by §15.2** (an ordinary key on `household-work`, held by the integration); the memory half stands. `ha-memory`: `household` only. `ha-work`: listed workflows of `household-broker` only, with a budget (proposed: 20 USD a month). Either can be revoked alone with `vornikctl key revoke`. **Tools:** the static memory key minted by hand is memory-only (§4.1, §4.4, next row); an OAuth-minted key is offered every tool its scopes allow, task tools included, and the narrowing for OAuth keys is #1112. Until then the bound is who holds them: the memory key only the integration, which calls the three memory tools of §4.5; the work key only HA's MCP entry, whose tool set V2 measures |
| the static memory key on the LAN (§4.4, rev 27) | sent as a bearer token over plain HTTP between the HA host and Vornik on the house network; anyone who can read that traffic can read and write `household`'s memory. Bounded by the key being memory-only on one project, and revocable alone. **Accepted for the house network**; use HTTPS if Vornik offers it on the LAN, or OAuth through the tunnel. The gateway firewall admits Vornik's port on its VLAN only from the HA host. Detection: each call is recorded against the key (§11) and companion keys are rate-limited (`api.rate_limit.companion_key`); an unexpected call rate or pattern is the signal |
| bound on voice-started work | **rev 46: superseded by §15.2** (workflow list and budget, rate limit, the integration's refusal of unlisted and writing workflows, device list, per-day start bound); the text after this note is rev 45's: the broker key's workflow list and budget (Vornik, on every call); in HA, the job caps, the 90-day end of a recurring job, the per-day run bound and the read-back, all held by the integration's two writing actions; the job calendar has no write path (§5.2 to §5.4). Work started over MCP in the turn is bounded by the key alone (§6) |
| read-only workflows only, to start | the broker key lists no workflow that `proposes` a write. A later write workflow (for example "add to the shopping list") is still approved on the phone, per Vornik's broker write actions. **Never by voice** |
| no HA token in Vornik | Vornik reaches HA only through the integration's webhook. A push only prompts the integration to read a task it started itself; a push for any other task is dropped (§7) |
| webhook secrets | the webhook id is 256 random bits per config entry, and each run has its own 256-bit push token. The webhook is `local_only` while Vornik is on the LAN; Vornik's project lists only the HA host's address in `companion_push.allowed_cidrs` |
| the model's arguments | validated by the integration (§5.3 for job writes; §4.4's bounds table for the memory API: query ≤ 200, note ≤ 500, a date within range) and by Vornik's typed broker inputs. Spoken results come from workflows that may have read the web or mail: they are spoken, never executed |
| memory poisoning | anyone can tell Lara something false. Notes are labelled unverified, Lara names their age, and listing and forgetting exist (Vornik's memory page, the phone export) |
| notes expiring early | closed by rev 24 for voice notes: the integration is the only writer of voice notes into `household` and sends `ttl_days: 3650` on every `remember`, pinned by a test (§4.4, §10). A note filed into `household` by any other route (the operator's own tools) gets Vornik's 30-day default unless they pass a TTL |
| a run that never pushes (until #1110) | a task whose `delegate` answer was lost and whose push never comes is reported `unconfirmed` at 6 h; its result can still be asked for in the turn. It goes away when #1110 ships |
| forgetting by voice | **offered since rev 38, bounded (§4.5).** `correct` refutes one note per call, and only a note that came up on the same device in the last 10 minutes (typed chat without a device shares one list, so another chat window on the instance reaches the same notes); it never uses the claim search. Anyone at that satellite can refute such a note, an ingested document Lara just read back included. A refuted note is excluded from recall, not deleted: the operator restores it in Vornik. The replacement is unverified like any voice note, and is written only after the refutation succeeded; if it then fails, the old note is already gone and Lara says so (§4.5) |
| revocation | a revoked key fails on its next call, at once. The memory API calls Vornik on every tool call, so a revoked memory key fails on the next `recall` or `remember`. For the work key's MCP entry, HA re-reads the tool list only every 30 minutes, so for up to that long Lara may still try a tool that now fails; she says it failed |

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
   The work key is minted at OAuth sign-in: `household-broker` is an entry in
   `companion.oauth.member_projects` (2026.12.3) with the three recipes, a budget and no memory
   (`ha-work`); its MCP entry picks the project on the consent page. The memory key (`ha-memory`:
   memory read and write, no workflows, on `household`) is minted first, by hand, with `vornikctl companion` as a memory-only static key
   for the LAN (recommended since rev 27, §4.4); `household` is added to `member_projects` only
   if the OAuth path is taken instead.
   `household-broker`'s `companion_push.allowed_cidrs` lists the HA host. `member_projects` is part of
   the released 2026.12.3, not one of the filed changes; on 2026.12.2 V1 runs with
   `member_default` pointing at `household`, and V2 waits only for that routine upgrade.
4. **The integration `vornik`** (#523, reduced; **built by the operator in `grinco/ha-vornik`**,
   a HACS custom repository, decided 2026-12-14, rather than in vornik-enterprise): config flow holding the broker key; the job
   store, its timer and missed-occurrence handling, and the read-only `calendar.vornik_jobs`
   (§5.2, §5.4); actions `vornik.schedule_job`, `vornik.cancel_job` and `vornik.result` (with
   response data); options naming the Away entity, the night-mode alarm panel, each area's
   presence sensor and satellite, and the phones' notify target; the `catalog` cache with its
   refresh time and repair issue; the persisted task map, reconciliation and hold queue; the
   push webhook with the delivery of §7; since rev 24 also the two-tool memory API of §4.4.
   **Not needed here:** the work tools of #523's LLM API (layer 1's MCP entry serves those),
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
   years. **Optional**, and since rev 24 only a tidy-up: the integration's `remember` sends
   `ttl_days: 3650` in code (§4.4).
8. **A `home-assistant` redirect preset** (#1111). **Optional**; item 1 is the interim.
9. **Offer a key only the tools it needs** (#1112): an OAuth key from an entry with no workflows
   is memory-only, and an entry may list its tools. **Optional** since rev 24 (§4.4); it reopens
   the MCP route for memory and is likely needed for V2's work key, whose tool set has not been
   measured yet.

This repository: three scripts; exposure of the scripts and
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
   `not_started` with "couldn't check"; in mode L, a push for a task whose `delegate` answer was
   lost, with the entry still `pending`, adopts it through the look and is delivered once; a push for an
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
7. **Wiring:** Lara's agent selects Device control, the "Vornik work" MCP entry and the
   "Vornik memory" API. Both are read from the agent's stored options (`llm_hass_api`): the
   memory API's id is `vornik-memory-<entry id>`, and the test also checks that the id names a
   loaded `vornik` entry, so a removed or re-added entry turns it red. The three scripts
   and `calendar.vornik_jobs` are exposed to Assist; the integration's options name entities that
   exist (in the way `tests/climate/wiring.py` checks names). These are configuration checks:
   they catch a missing or renamed piece, not a wrong decision, and are not mutation-tested.

§9 items 1 and 2 (the redirect URI and the public client) are settled by spike S1, not by a test.

9. **The memory API (§4.4), in the integration's repository, written first and mutation-proven like
1 to 5:** the API offers exactly `recall` and `remember`; every `remember` sends `ttl_days: 3650`;
a date 1 year ago and 10 years ahead are sent as `event_time`, one day beyond either is not and
the note is still kept; "next Friday", "2026-02-30" and "2026-12-13T18:00" keep the note without
`event_time` and return the "Noted" sentence; `query` of 200 characters is sent, 201 is refused with its sentence, and
so is an empty one; `note` of 500 is sent, 501 refused; `recall` asks for 5 hits, and of six short hits the five first are returned (rev 42); five hits
totalling 600 characters with their age lines are all returned (rev 42); three hits
totalling 600 characters with their age lines are all returned, one more character drops the
third whole; a first line of 600 is returned whole and one of 601 is cut to 600 with the "…"
inside the 600; a first line of 599 with a second hit drops the second whole; the API's prompt
is present only while the API is registered; a fake Vornik that answers in 3.9 s is
answered, one that takes 4.1 s gets the "can't reach" text and no retry is made; a Vornik error's
text never appears in the tool's result; an OAuth token refresh that takes 3 s followed by a
2 s Vornik answer gets the "can't reach" text (the refresh is inside the bound); a static key is
sent as the bearer token; a key offered `recall` but not `remember`, a broker key, and a key with
both tools whose `whoami` names another project each register no memory API and raise exactly
one repair issue; a `whoami` that fails leaves the entry retrying setup.
   **Corrections (§4.5, rev 38):** the API offers exactly `recall`, `remember` and `correct`; a
   note remembered on a device and then corrected there is refuted by the id its own text recalls,
   (found through `recent_memory`, the newest of two notes with the same text, and a note over 240
   bytes through its cut snippet) with `reason` `forget_command` and never `wrong_claim` or
   `correction`; a recall hit corrected
   on the same device is refuted by its `chunk_id`; the same correction from another device, or
   after 10 min 1 s, changes nothing, and one at 9 min 59 s works; two entries that share no word
   with `which`, or tie, change nothing and return "Which one:" naming both, each at most 60
   characters; the better-matching of two is the only one refuted; with one entry, a `which`
   sharing no word with it still reaches it; `right` is stored with `ttl_days` 3650 only after the refutation succeeded; a
   failed refutation writes nothing; a written note that no `recent_memory` entry matches (neither equal nor, for a cut snippet, a
   prefix) changes nothing; an eleventh entry pushes out the oldest; a corrected entry cannot be corrected twice;
   a note remembered and then recalled is one entry, refuted by the recall's id, with no tie; a
   note recalled and then remembered again is one entry that keeps the recall's id and needs no
   `recent_memory` lookup (rev 39); each outcome's INFO line carries the chunk id and no note text;
   `which` of 200 characters is accepted and 201 refused, and `right` follows `remember`'s bounds;
   a Vornik call taking 4.1 s inside `correct` gets the "can't reach" text, and three calls of
   3 s each stop at 8 s with the half-done sentence, and three of 2.6 s (7.8 s) complete; a `remember` answered with nothing admitted returns "I couldn't keep that
   note." and puts nothing on the list.

**Against Vornik, for corrections (rev 38):** a note refuted with `chunk_ids` and
`forget_command` is no longer returned by `recall` or `recent_memory`.

**Against Vornik** (written before the Vornik changes of §9 it checks, and seen to fail
against today's daemon, as the rule requires; not mutation-tested, because the code it checks is
Vornik's):

8. **Keys and memory, both ways:** the `ha-memory` key's `tools/list` has no task tool (it checks
   least privilege: the hand-minted key's case runs at V1 and S10 records it green; the OAuth
   memory key's case is on the "when #1112 ships" list, red until then) and the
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
| a Vornik error's text from the memory API | the integration's log on the HA host, kept as HA keeps its logs; never returned to the model or spoken (§4.4) |

No privacy between household members (operator, 2026-10-28). Nothing from Vornik's other projects
reaches the household keys.

## 12. Unverified, settled in the spikes

| id | question | why it matters | how |
|---|---|---|---|
| S1 | **done 2026-12-14:** HA's MCP client signed in to `household` with a hand-registered public client and a placeholder secret, which the token endpoint accepted; the entry loaded. Asked: HA's MCP client completes OAuth against Vornik: discovery, a hand-registered public client, the HA redirect, PKCE, refresh; and **whether the token request with a placeholder secret is accepted or refused** (recorded either way) | layer 1 rests on it | one MCP entry, memory key, on the HA instance; Vornik's audit shows the token (historical: memory left MCP at rev 24; S1 proved the OAuth sign-in, which the work key uses) |
| S2 | HA accepts **two** MCP entries for the **same** URL, one per key | the two-key layout of §8 | add the second entry |
| S3 | the conversation's device reaches a script exposed to Assist, so `lara_schedule_job` knows the area | §5.3 `area` | a test script that echoes its context |
| S8 | a broker `delegate` stores the caller's `task_type`. The code passes it through (vornik-enterprise `internal/api/companion_broker.go:286`); not yet seen on a real run | §7 reconciliation by `run_ref` | delegate a read-only workflow with a `task_type`, then read the task |
| S5 | the model picks the memory tools at the right moments and not for device control | G4 | 30 scripted sentences through `ha_manage_pipeline process` with intents excluded: a local intent answers before the model is called (§4.3), so including intents would measure the wrong path. Device sentences only in the synthetic house |
| S9 | `status` and `result` on a failed or cancelled broker task return its state and a scrubbed error class, not an error of their own. If not: the notice says only "The <label> didn't finish", with no detail, and §11 drops the error-class line | §7 "didn't finish" notice, §11 | delegate a workflow that fails, then read it both ways |
| S10 | the companion endpoint accepts a hand-minted memory-only key over plain HTTP at Vornik's LAN address; record the key's scopes, the `tools/list` it is offered, and the `project_id` `whoami` returns (the mint binds the key to `household`, which the gate of §4.4 checks) | the static path of §4.4 | one `tools/list` with the bearer key from the HA host; V0, beside S1 |
| S6 | the §4.3 interval (`conversation.process` timed inside HA, procedure in §4.3 and §4.4) for a turn that calls no tool, before and after each tool set is selected (the memory API at V1, the work MCP entry at V2), and for a recall answer | §4.3 | n ≥ 20 each; **baseline and the MCP-entry run done 2026-12-14** (§4.3, §4.4) |

S4 was withdrawn at rev 3 and S7 struck at rev 27.

Settled while writing this design, so not a spike: `list` does not return `task_type` today (read
in `companion_mcp.go`, 2026-12-13); §9 item 6.

## 13. Phases

**Rev 46:** V1 is stage 1 (built). V2 to V4 are replaced by stages 2 and 3 of §15.

| phase | what | done when |
|---|---|---|
| V0 | spike S1 (done), S10, S2, S6 baseline (done) | S1 recorded (done); S2 recorded; the work key's MCP entry connected for V2 (memory is the integration's API, §4.4), or S2's fallback chosen; baseline latency recorded (done) |
| V1 | memory through the integration (§4.4): its first slice in `grinco/ha-vornik` (an entry signed in with a static LAN key or OAuth, the registration gate, the two-tool API and its prompt, its tests first), HACS install, the API on Lara; S5, S6; test 8 | canary remembered and recalled on the satellite, with a 10-year expiry in `memory_list`; the §4.3 budget met against the recorded baseline; memory-answer latency recorded; test 8 green except the #1112 case |
| V2 | results in the turn: `household-broker` with the three recipes, `ha-work` key, its tool set on Lara; test 8 for the work key | test 8 green; the latency budget of §4.3 met; "what did the digest say" answered from a real run; a binary artifact goes to the phone |
| V3 | integration `vornik` in mode P (§7; mode L follows #1110 and a confirmed S8), its tests 1 to 5 first, S8; HACS install | S8 recorded either way; tests 1 to 5 green and mutation-proven; a job created by a developer action runs, is pushed and is delivered once |
| V4 | schedules in the house: the three scripts, exposure, the integration's options; S3; tests 6 and 7 first | a one-off and a weekday job created by voice, run and announced; a night result held and released once |

V2 needs no code. V1 needs the integration's first slice in `grinco/ha-vornik`: the OAuth
entry and the two-tool memory API of §4.4, built in V1. V3 extends the same integration with the
job store, timer, task map and webhook. No phase waits for a Vornik change: #1109 to #1112 are upgrades, each applied when
it ships (turn on the looks; swap the redirect list for the preset; measure the MCP route for
memory against §4.4's API).

**If S2 fails** (one MCP entry per URL), results by voice in the turn wait for V3. V1 ships
unchanged: since rev 24 its memory path is the integration's own LLM API (static LAN key or OAuth,
§4.4), not an MCP entry,
so S2 affects only V2. The memory key is not involved: the integration holds it (§4.4). The work key cannot
share that entry: a key on a broker project gets no memory tools, and an ordinary key cannot run
broker workflows (§1.2). V2 is then not built, and V3 adds a fourth script, `lara_read_result`,
over the integration's `vornik.result`. Decision 8 in §14 records this.

## 14. Decisions for the operator

1. The two-key layout (§8), or one key if S2 fails. Each key is on one project. The memory key
   is memory-only in tools today (minted by hand, §4.4); the work key, and a memory key taken
   through OAuth, are wide in tools until #1112 ships (§8).
2. The broker key's monthly budget (proposed 20 USD) and the first three workflows (§9.5).
3. Job caps: 10 active, 3 recurring.
4. Whether the youngest child's future assistant gets layer 1 at all. Proposed: no Vornik tool
   sets on it, as the voice design's family tier had.
5. Where long results go: both adults' phones (proposed), or the phone of whoever's satellite
   asked, which needs a per-room phone map.
6. Forgetting by voice (§8): **corrections offered since rev 38** (operator, 2026-12-14),
   bounded as §4.5 states: one note, from the same device (a deviceless typed chat shares one list, §8), in the last
   10 minutes, refuted and
   not deleted. Rev 24 had left it out.
7. The bounds of §5: 30 days ahead, 90 days for a recurring job, 12 runs a day, a 3 h catalog
   cache.
8. If S2 fails: accept that results by voice wait for V3 (proposed), or put both keys' work
   behind the integration from the start and skip layer 1 for work entirely.
9. Decided (operator, 2026-12-14): start with today's Vornik. V3 ships with push adoption.
   #1109 to #1112 are upgrades. (Rev 24: V1 ships through the integration's memory API, so the
   `ttl_days` prompt rule and the weekly check are gone.)
10. Decided (operator, 2026-12-14): the integration is built in `grinco/ha-vornik` and carries
   the two-tool memory API (§4.4).

## 15. Three stages, three integrations (rev 46)

**This section supersedes the work half of the design** (layer 1's "Vornik work" MCP entry in §3
and §6, the broker key of §8 and §9 item 3, phases V2 to V4 of §13) and reframes §5's job
store. Memory (§4) stands. The operator's direction, 2026-12-14: Lara should do work with
Vornik, not only remember: research on the household's behalf, custom workflows, "which of my
emails wait for me", "which invoices are unpaid". Vornik has no predefined tasks; its predefined,
recurring work is **autonomy and scheduled workflows**. The design therefore follows Vornik's own
three kinds of key, one stage each, and each stage is a setting: not every household wants an
assistant that can start paid work, or one that can build more of it.

| stage | what Lara can do | Vornik surface | key | who approves |
|---|---|---|---|---|
| 1 Memory (built, 0.2.x) | recall, remember, correct notes | companion memory tools | memory-only key on `household` | nobody: notes are unverified by design (§4) |
| 2 Delegate (this revision) | hand any request to the workflows the key lists, hear the result | companion MCP: `catalog`, `delegate` with `notify`, `status`, `result`, `list`, artifacts | an ordinary companion key on a work project, with a workflow list and a budget | the key's list and budget, set by the operator in Vornik; no approval per task |
| 3 Build (outline) | propose new workflows, schedules, connections and projects; receive their scheduled results | the agent-admin verbs on the companion MCP (`define_workflow` with `schedule`, `add_api`, `add_mcp_server`, `request_credential`, `set_budget`, `install_recipe`) | an agent-admin key | every widening change on the paired phone, by Vornik (§15.3) |

Facts below are read from Vornik 2026.12.3 (`origin/main` 239c18f30, 2026-12-13): its public docs
and, where the docs are silent, its code. Each stage is a level of the integration's options, set
by the operator; the default is stage 1. A stage needs the one before it.

### 15.1 Stage 1: memory, what remains

Built and measured (§4, revs 24 to 45). Two items remain for stage 1:

- **Recall before answering, by the integration (proposed, operator to decide).** On 2026-12-14
  the local model answered one question in ten about the household without calling `recall`
  ("no notes about pets" when a pets note exists), with both prompts asking it to look first
  (§4.3, rev 45). Wording reduces the rate; it cannot reach zero, because the choice is the
  model's every turn. Home Assistant hands the integration the spoken text with each turn's
  context, so the integration can run one `recall` on that text before the model answers and put
  the hits in the API prompt. Cost: one Vornik call on each turn that reaches Lara (local intents
  never do), measured by §4.3's method before it ships; the 300 ms budget applies. Privacy: every
  utterance that reaches Lara becomes a recall query on the LAN, where today only the ones the
  model chooses do; queries are not stored as notes. The `recall` tool stays for follow-ups.
- **#1109** (a per-key default expiry) remains an upgrade, as before.

### 15.2 Stage 2: delegate work, and hear the result

> Integration design: see ha-vornik `docs/design.md` §6. Kept here as history.


**The route: the integration, not HA's MCP entry.** Rev 24 measured HA's MCP client at 0.8 s
p90 added to every turn with Vornik's fifteen companion tools (§4.3). Work tools have not been
measured; the stage is gated on measuring them, because neither the memory API's result nor HA's
MCP client's is known to carry over.
The integration gets a second LLM API, **"Vornik work"**, beside "Vornik memory". It calls the
companion MCP endpoint (`/api/v1/mcp/companion`) itself with a second key, as it does for
memory. Stage 2 ships only if §4.3's method (n = 40 a column, warm-up discarded) shows the
no-tool turn inside 300 ms at p90 with both APIs selected.

**A2A was considered and not chosen.** A2A takes a text task and pushes on completion and on
input-required, but a workflow published for A2A is listed on the daemon's public agent card
(`/.well-known/agent.json`), reachable through the tunnel; publishing the household's workflows
would advertise them. A2A also needs a workflow per endpoint and has no catalog, list or artifact
tools. The companion route has all of those.

**The work project.** A Vornik project for the household's work, **ordinary, not broker**:
a broker key's `delegate` takes typed inputs only, never a prompt, and the operator wants free
requests. Proposed name `household-work`. The operator sets, in Vornik:

- the key's **workflow list**: what Lara may start. Read live with `catalog`, which also gives
  each workflow's description, cost estimate and `network_access`. Proposed start: `deep-research`
  (web research), `companion-report-summarize`, `companion-rag-ingest` (for "file this").
  `companion-research-gather` has no network access and answers from memory (open bug #1095); it
  is listed only if that is what is wanted.
- the key's **budget** (`--budget-usd`, enforced by Vornik on every task; proposed 20 USD a
  month) and Vornik's companion rate limit.
- the project's **memory and connections**: invoices ingested into its memory, a read-only mail
  connection for "which emails wait for me". Any tool that writes is a `broker_write` proposal
  approved on the phone (Vornik's broker write actions); stage 2 lists no workflow that proposes
  one. Building those workflows is stage 3's, or the operator's in Vornik's console.

The project's memory is **not** `household`. Voice notes stay sealed in `household` (§4.1); the
work key has no memory tools (its scopes grant none), and workflows of `household-work` search
`household-work`'s memory only.

**The tools** (four today, five after #1114 adds `answer_work`; descriptions are part of §4.3's
measured budget):

| tool | arguments | what the integration does |
|---|---|---|
| `start_work` | `request` (1 to 1000 characters after trimming), `workflow` (optional, one of the catalog's names, an enum built from the cached catalog) | checks the device, the day's count and the workflow (below), calls `delegate` once with `prompt`, `workflow` (default: the operator's chosen default), `notify` = the webhook and a fresh 256-bit token, `task_type` = a fresh 128-bit `run_ref`; writes the task map entry; returns "started", the workflow's description and its cost estimate, never a promise of a time |
| `work_status` | none, or `which` (a label or "latest") | the task map's entries for this household from the last 7 days, newest first, at most 5: label, state, age; an entry in state `waiting` (delta 4) is reported as "waiting for you in Vornik" |
| `work_result` | `which` | reads `result`; returns the `speech` field if the workflow writes one (at most 400 characters), else the first 600 characters of the result text, marked as untrusted text; offers the phone for the rest |
| `send_result_to_phone` | `which` | sends the whole result text, and a signed link for each binary artifact (Vornik's 5-minute URL is fetched by the integration and stored in HA's media so the link outlives it), to the phones of §14 decision 5 |

The model never sees a task id: `which` is resolved by the integration against the task map, so
Lara can only read tasks the integration started, and a task started anywhere else (the operator's
own companion sessions) is out of reach. **Resolving `which`:** "latest" (or none) is the newest
entry; otherwise an exact label match (case ignored); otherwise a label that starts with the
words given. Two or more matches are never guessed between: the tool returns the at most 5
newest, with labels and ages, and Lara asks which. No match returns the same list.

**Who may start work, and what.** The tool reads the turn's device. An option lists the
satellites (and the typed chat) allowed to start work; a turn from any other device gets "work
isn't available here" and nothing starts. Proposed: every satellite except a child's room, per
§14 decision 4. A per-day bound (proposed 20 tasks) counts every start of the config entry,
whatever the device, and resets at local midnight; it sits under Vornik's budget, and both are
visible as sensors. **The integration enforces the workflow list too:** `start_work` refuses a
workflow that is not in the last successful `catalog`, and one whose catalog entry declares any
`proposes` (a write), before calling Vornik. Vornik enforces the key's list and budget again on
every call; the integration's check makes stage 2's "no writes" hold even if the operator lists
a writing workflow on the key, without waiting for #1112.

**The result comes back.** This is §7's delivery, with the run started in the turn instead of by
a job, and with these deltas to §7:

1. **The entry** is §7's, keyed by `run_ref`, without `job_id` and `occurrence`. Where §7 says
   "the job's `area`", read the entry's `area`: the area of the device that asked (none for the
   typed chat, which therefore routes to the phone).
2. **The route.** `deliver` is `phone` for a phone-only workflow (below) and for a request with no
   area; it is `room` otherwise. **Room route:** attempts 1 to 3 go to the room, 4 to 6 to the
   phone, `undelivered` after 6. **Phone route:** attempts 1 to 3 go to the phone, `undelivered`
   follows the third, and there is no attempt 4. A result that ended after `waiting` takes the
   same route.
3. **The 6 h give-up** calls `cancel` only when the entry holds a task id. An entry without one
   (mode P, `delegate` answer lost, no push) is `pending` at that tick and follows §7's
   `pending → unconfirmed` row instead, and nothing is cancelled.
4. **Waiting for the household:** the state `waiting`, added to §7's table by this revision, with
   its rows there. The integration reads `status` for every `running` or `waiting` entry that
   holds a task id once an hour, and on every `work_status` call. A failed `status` read
   concludes nothing; the entry keeps its state. A `waiting` entry is exempt from the 6 h give-up:
   the clock is the household's, not the task's. **In mode P an entry without a task id is never
   polled and never reaches `waiting`:** it stays in §7's `pending`/`unconfirmed` rows, and its
   only way back is its own push (§7's accepted limit of mode P). Mode L (#1110) removes this.
5. Everything else in §7 holds unchanged: the push payload and its token check, the night hold,
   at-least-once delivery, the repair issue, and mode P until #1110 ships.

- **Completed:** the `speech` field is announced in the area; without one, "Your research on
  <label> is ready; ask me or check your phone", and the text goes to the phone.
- **Phone-only workflows.** An option lists workflows whose results are never spoken in a room
  (proposed: any workflow that reads mail or invoices). Their announcement is "Your <label> is on
  your phone".
- **Waiting for input or approval.** Today's companion push does not report it (#1114 asks for
  it), so the hourly `status` read finds it (delta 4), and it is answered in Vornik. After
  #1114: the push `input-required` is announced like a result ("the <label> has a question"), and
  a fifth tool, `answer_work`, sends the household's answer; approvals stay on the phone.
- **The label** is the request's first words, cut to 40 characters, set by the integration; it is
  what Lara and the announcements name.

**The webhook.** Home Assistant's webhook component, one id of 256 random bits per entry,
`local_only` while Vornik is on the LAN; Vornik's `household-work` lists the HA host in
`companion_push.allowed_cidrs` (loopback is always refused by Vornik). A push is accepted only
with the bearer token of an open entry (§7, "Pushes").

**Safety, beyond §8.**

- **Free text reaches Vornik.** Unlike the broker design, the request is the household's words,
  passed as the prompt. Bounds: the key's workflow list and budget and the rate limit (Vornik, on
  every call), and the integration's refusal of unlisted and writing workflows (above). A
  misheard request starts at most one task from the list, inside the budget. Its cost is money,
  plus what the listed workflows' own read tools do (search the web, read the mail the project
  is connected to); it writes nothing.
- **Results are untrusted text,** on three paths, each with its own radius. A result may quote a
  web page or an email that says "turn off the heating".
  1. **Announced** by the integration (`assist_satellite.announce`, a fixed text): spoken, never
     given to a model. Radius: what the listener does.
  2. **Sent to a phone** (HA's mobile app notification): shown as text by the companion app; no
     model reads it. Radius: what the reader does.
  3. **Read into a turn** by `work_result`: here Lara's device tools are live, and a planted
     instruction can reach anything exposed to Assist. Today that is the room lamps and the
     Magic Areas light groups, the room climate switches and targets, the sleep switches and the
     TV; not the alarm, the locks or the doors (the house's assistant-exposure policy). Marking
     the text as quoted is a convention a model may ignore, not a control. **Accepted risk**
     (proposed, decision 17): path 3 can change a light, a room's heating target or the TV; it is
     revisited whenever the exposure policy widens.
- **Spoken in a room means heard by whoever is there.** Hence the phone-only list and the
  device list.
- **Children.** Work is off on a child's satellite by the device list; memory is unchanged.

**Tests first** (added to §10 when the stage is built): `start_work` refuses a device not on the
list and a request over the day's bound, before any Vornik call; calls `delegate` exactly once
per start with a fresh token and `run_ref`; a lost `delegate` answer starts nothing twice;
`work_result` reads only tasks in the map; a push with an unknown token is dropped; a phone-only
workflow is never announced; a `status` read reporting awaiting input moves the entry to
`waiting`, a failed read moves nothing, a `waiting` entry is not cancelled at 6 h, is re-noticed
at 72 h, and its result after it ends reaches the ladder by its route; a push for a `waiting` entry
moves it to `running` and its result is delivered as an end; a mode-P entry with no task id never
enters `waiting`; the tool descriptions and both API prompts stay inside the measured
latency budget; mutants for each (the repo's `mutate.py`).

**Stage 2 is done when:** a request spoken at a satellite runs `deep-research` in
`household-work`; with night mode off, presence on and the satellite up, its result is announced
in that room; started with night mode on, it is held and released by §7's rules; "what did you
find?" reads it back; a phone-only workflow's result reaches the phone and is never spoken; the
no-tool turn is inside 300 ms at p90 by §4.3's method (n = 40 a column) with both APIs; and a
refused device, an exhausted day and an unlisted workflow each say so without calling Vornik.

### 15.3 Stage 3: build, with Vornik's approvals (outline, designed later)

> Integration design: see ha-vornik `docs/design.md` §8. Kept here as history.


An agent-admin key lets Lara set up work, not only start it: `define_workflow` (with
`schedule: {cron, timezone, inputs}`, at most hourly), `install_recipe` (inbox digest, agenda,
morning brief), `add_api` and `add_mcp_server` with `request_credential`, `set_budget`,
`hand_over` between workflows. Every widening change returns an `approval_url` and waits for the
paired phone; the user enters secrets on the phone, never by voice (§8). Nothing spoken approves
anything; Lara says "check your phone".

**Scheduled results, back by voice.** Vornik's schedules own the cadence and the artifacts; Home
Assistant owns where and when they are heard (rooms, presence, night: §7). This replaces §5's
HA-side job store: the house no longer keeps its own clock for Vornik work, because a Vornik
schedule is approved, budgeted and visible in Vornik, and the operator wants autonomy jobs to be
the way predefined work is defined. §5's reasons for HA's clock (one-off runs at a given time,
minute precision) remain true and are a stage 3 question: a one-off "at six tonight" is either an
HA timer that calls `start_work` or a Vornik feature.

**What stage 3 waits for** (filed 2026-12-14):

- **#1114** (`release:next`): a push when a task needs input, a way to answer it, and a push for
  scheduled runs; without it a scheduled run is found by polling `list_my_setup`.
- **#1115**: subscribing to events beyond one task's end: approvals the key caused (approved,
  rejected, expired), broker write actions, inbox items, scheduled runs, connection state; so Lara
  can say "the schedule is live" after the phone tap.
- **#1112**: a per-key tool allowlist, so an agent-admin key on the integration is offered the
  verbs it uses.
- **#1110** is stage 2's, not stage 3's: it moves §7's delivery from mode P to mode L.

### 15.4 Options, per stage

| option | stage | default |
|---|---|---|
| level: memory / memory + work / memory + work + build | all | memory |
| work key (static, LAN) and the work project's address | 2 | none (rev 47: a second config entry) |
| Lara may start work (rev 47: stage 2's switch, on the work key's entry) | 2 | off |
| workflows Lara may start (rev 47) | 2 | none listed: every workflow the catalog offers that writes nothing |
| default workflow | 2 | the only usable workflow, if there is one; otherwise Lara asks |
| devices allowed to start work | 2 | rev 47: none listed, which allows every device and the typed chat |
| tasks per day | 2 | 20 |
| phone-only workflows | 2 | none |
| phones for long results | 2 | §14 decision 5; at least one when work is on |
| night mode entity (rev 47) | 2 | none (never night) |
| agent-admin key | 3 | none |

Options for `answer_work` are added when #1114 ships. Raising the level needs the key for it; lowering it removes the API from Lara's agent at once
(the entry reloads), and open task map entries are still delivered.

### 15.5 Decisions for the operator (rev 46; answered in rev 47)

Rev 47 (operator, 2026-12-14): 11 as proposed. 12: the work project is the existing
`household-broker`, and the integration supports ordinary and broker keys alike. 13: a device
option in the integration, empty for now, which allows every device. The workflows are an option
too, default all. 15: recall before answering is Vornik's to do, not Home Assistant's. 17:
accepted. 14 and 16 stay open.

11. The stage levels and their default (proposed: stage 1 default; stage 2 turned on here).
12. The work project: name (`household-work`), ordinary not broker, its workflow list and budget.
13. Devices allowed to start work (proposed: every satellite but a child's) and the day's bound.
14. Phone-only workflows (proposed: anything reading mail or invoices).
15. Stage 1's recall-before-answering (§15.1): build it, or keep the model's choice.
16. Stage 3's one-off timing: an HA timer calling `start_work`, or a Vornik feature.
17. The accepted risk of §15.2's path 3: a planted instruction in a result read into a turn can
    reach what Assist exposes (lights, room climate, sleep switches, TV).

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

## Changes in rev 24 (2026-12-14, after V1's first measurement)

- The MCP entry on Lara raised the time per turn by 0.8 s at p90 (budget 0.3 s) and was taken
  off. Memory moves into the integration as a two-tool LLM API (§4.4); the integration is built
  in `grinco/ha-vornik` (operator, 2026-12-14). §3, §4.1, §4.2, §9, §10, §13 follow.
- The model no longer passes `ttl_days`; the integration sends 3650 in code. The prompt rule
  and the weekly expiry check are dropped.
- Correction: OAuth keys are never memory-only (§4.1). Filed as #1112, optional.
- Forget by voice is dropped from V1.
- §4.3 records how V1 measures and the baseline (median 1.31 s, p90 1.72 s).

## Changes in rev 25 (2026-12-14, after the review of rev 24, RED: two blocker, five major)

- B1: V0's exit is the OAuth path proven (S1, done) and the work key's entry; V1 builds the
  integration's first slice (§13). S1 and S6's baseline are recorded as done.
- B2: §8 and decision 1 say both OAuth keys are wide in tools until #1112, and what bounds them.
  (Superseded by rev 28: the hand-minted memory key is memory-only; this applies to OAuth keys.)
- M1: the memory key is one offered both `recall` and `remember`; any other key registers no API
  and raises one repair issue (§4.4, tests).
- M2: §4.4's arguments have bounds in a table, the 4 s is the whole round trip without retry,
  truncation is defined; the tests straddle each bound.
- M3: §4.3's budget names the instrument actually used, and S6 matches it.
- M4, not a defect: the 0.8 s was measured on the same no-tool questions; §4.4 now says so, and
  the recall answer is recorded separately.
- M5: the rollback deselects APIs; uninstalling the integration is not a latency rollback.
- Minors: §3 heading, decision 6's reason, §4.2 on the operator's own notes, test 8 moved to a
  "when #1112 ships" list, the S2 paragraph.

## Changes in rev 26 (2026-12-14, after the review of rev 25, RED: two blocker, four major)

- B1: V0's exit no longer names a memory MCP entry.
- B2: test 7 reads the memory API's id from the agent's stored options and checks it names a
  loaded `vornik` entry.
- M1: `date` is an ISO calendar date only; anything unparseable is out of range (note kept, no
  `event_time`), with tests.
- M2: truncation counts newlines and the "…"; the first-line 600/601 and 599-plus-second cases
  are tested.
- M3: the memory instructions are the API's own prompt, so they exist only while the API does.
- M4: §8's arguments row names §4.4's bounds.
- Minors: schema size to be counted at V1; error text logging in §11; rollback per phase; S6
  cites the procedure.

## Changes in rev 27 (2026-12-14, after the review of rev 26, YELLOW: two major; and the operator's note on static keys)

- M-1: the memory instructions live only in the API's prompt; §9 and §13 no longer assign a
  memory section to the persona prompt.
- M-2: one config entry per key, V1 creates one; the registration gate also checks the key's
  project through `whoami`, so a memory-capable key on the wrong project registers nothing.
- Operator, 2026-12-14: the entry may hold a static companion key on Vornik's LAN address
  (recommended): memory-only today, and 56 ms faster per Vornik call than the tunnel. OAuth
  stays as the other way. §8 records the key crossing the LAN unencrypted.
- Minors: the OAuth token refresh is inside the 4 s bound, with a test; §8 "voice notes"; S7
  struck from §12; §4.4 points at §4.3's rollback.

## Changes in rev 28 (2026-12-14, after the review of rev 27, YELLOW: one major)

- Major: §4.1 and §8 say the memory key is minted by hand as memory-only (`--no-delegate`); the
  wide-tools statement applies only if the OAuth path is taken.
- Minors: §8 names the firewall rule and the detection hooks for the LAN key; §9 item 3 gives
  the order (static key first); S10 spikes the static path; one way per entry.
- Not taken: refusing a key that is offered more than the memory tools. The gate checks what Lara
  needs; the narrowness is the mint's, and an OAuth key (the other way) is wide by Vornik's
  design until #1112. The integration logs the tools it was offered at setup.

## Changes in rev 29 (2026-12-14, after the review of rev 28, YELLOW: one major)

- Major: §14 decision 1 matches §8: the hand-minted memory key is memory-only today; the work
  key and an OAuth memory key are wide until #1112.
- Minors: §8 revocation separates the memory API (fails on the next call) from the MCP entry's
  30-minute tool-list refresh; §3's diagram names the LAN key.

## Changes in rev 30 (2026-12-14, after the review of rev 29, YELLOW: two major)

- Majors: §9 item 3 and §13's S2 paragraph no longer assume OAuth for the memory key; the work
  key is minted at OAuth sign-in, the memory key by hand (§4.4).
- Minors: §4.1 drops the stale prompt-cost clause; §10 test 7 says "MCP entry", not "MCP
  entry's API"; §10 test 8's rationale is least privilege only.

## Changes in rev 31 (2026-12-14, after the review of rev 30, YELLOW: one major, in the change notes)

- Rev 25's note B2 is marked superseded by rev 28. S1 is marked historical for memory; §4.4's
  OAuth way cites §9 item 2.

## Changes in rev 32 (2026-12-14, after the review of rev 31, YELLOW: one major)

- Major: the Summary's layer 1 describes memory as the integration's API on a hand-minted LAN
  key and work as the MCP entry on OAuth, and says why memory left the MCP client.
- Minors: §10 test 8 separates the hand-minted case (runs at V1) from the OAuth case (#1112);
  §12 notes the withdrawn S4 and struck S7; §10 test 4's adoption-by-look case is
  marked mode L. Not taken: the date (the document uses local time,
  Europe/Prague, where it is 2026-12-14).

## Changes in rev 33 (2026-12-14, after the review of rev 32, YELLOW: two major, both in the Summary)

- Majors: the Summary lists #1112 and says V1 waits for nothing; layer 2 says the schedule lives
  in the integration's store and the calendar is a read-only view (§5.2).
- Minors: the memory-API test block is test 9; §3's diagram names both sign-in ways. The rev 32
  sweep of §1 and §3 found no MCP-entry or OAuth-only memory description.

## Changes in rev 34 (2026-12-14, after the review of rev 33, YELLOW: one major, in the Summary)

- Major: the Summary's layer 1 names both ways the memory entry signs in, and that the
  unencrypted LAN is accepted only on the static-key way (§8).
- Minors: §1.3 counts four filed changes (#1112 added); the Summary says the work key is held by
  HA's MCP entry until V3.

## Changes in rev 35 (2026-12-14, after the review of rev 34, YELLOW: one major)

- Major: the Summary says the work key signs in with OAuth only, and why (HA's MCP client takes
  no static key).
- Minors: §13's S2 paragraph says the memory key is unaffected; §5.2 row 6 resolves when the
  ladder ends, as the prose below it says.

## Changes in rev 36 (2026-12-14, after the review of rev 35, YELLOW: one major)

- Major, refuted by the code and closed by writing it down: a broker-project key **is** offered
  `catalog`; §1.2 now lists `brokerProjectTools` from `companion_broker.go:42`.
- Minors: §5.4 step 3 counts runs started (task-map entries), not `delegate` calls; S10 records
  `whoami`'s `project_id`.

## Changes in rev 37 (2026-12-14, after the review of rev 36, YELLOW: one major, wording)

- Major: §5.4 step 3 says in the same sentence that refusals write no entry and never count.
- Minor: §13's S2 paragraph says the integration holds the memory key. Not taken: §4.4's
  hypothesis wording (the quoted sentence is not in the document).

## Changes in rev 38 (2026-12-14, the operator asked for corrections by voice)

- §4.5: a `correct` tool refutes one note that came up on the same satellite in the last 10
  minutes, by its chunk id (`forget_command`), and can store the right fact as a normal
  unverified note. It never uses the claim search or Vornik's verified `correction`.
- `remember` reports a note Vornik did not admit instead of saying "Noted"; only admitted notes go
  on the list.
- Review (YELLOW): the selection score and the tie rule are defined exactly; the 8 s bound is
  straddled; the reliance on Vornik's exclusion of refuted notes is stated and checked against
  Vornik. Round 2 (YELLOW): test 9's lookup clause names `recent_memory`'s match rule; an
  already-refuted match, the 8 s call sequence and the shared deviceless list are stated. Round 3
  (YELLOW): the 8 s cover `correct` alone; entry expiry, the tie wording, §8's tool count and
  decision 6's device wording are made exact.
- §4.2, §8, decision 6 and test 9 follow.

## Changes in rev 39 (2026-12-14, the first smoke test through Lara)

- §4.5: a note written and then recalled sat on the list twice and tied with itself; the same
  text is now one entry. On "forget that", Lara most likely passed a `right` nobody said and it
  was stored; `right`'s description now says to pass it only if the speaker said the correct
  fact. Each outcome is logged at INFO with ids only, so a claimed "removed" can be checked.
- Review round 1 (YELLOW): which id a merged entry keeps is stated for every case; every exit of
  `correct` is logged, the replacement's outcome included; test 9 names the merge cases. Round 2
  GREEN; the both-ids case is stated.

## Changes in rev 40 (2026-12-14, the latency with the third tool)

- §4.3 records the results with "Vornik memory": two tools +145 ms at p90, three tools no rise
  measurable, both within the 300 ms budget; each verdict is within its session, because the
  same questions drifted by half a second between sessions. A local model is measured next.
- Review (YELLOW): the table is in exact milliseconds (+145 ms at p90, which the rounded seconds
  did not show), the verdicts are stated as within-session, and §4.5's pointer says the cost is
  below what the method resolves. Round 2 GREEN; the drift is sourced from the table's means.

## Changes in rev 41 (2026-12-14, the local model)

- §4.3 adds the local model's row: no-tool turns 321 ms median, 593 ms at p90 with "Vornik memory" selected
  (about four times faster at the median and three times at p90 than the V0 baseline on Nemotron
  Super through OpenRouter), the tool set's cost below what the method
  resolves, and `recall` turns at 1.66 s p90 (the agent's part of the 5 s target only; speech recognition and
  first audio are not measured).
- Review (YELLOW): "confirms" became "consistent with", the p90 ratio is stated, the negative
  gap is called noise, and the memory-answer sample is described. Round 2 (YELLOW, its MAJOR read
  0.32 s as the mean; it is the median, 321 ms): each figure now names its column in milliseconds.

## Changes in rev 42 (2026-12-14, a fact crowded out of recall)

- Found in use: a household fact was spread over five short notes (one with every member's
  birth year, four with one birthday each). Asked about one member's age, Lara recalled, got the
  three best hits, all birthday notes, and missed the note with the years; she then told the
  speaker they had never given the years. A request to merge the notes failed the same way.
- §4.4: `recall` asks for 5 hits instead of 3, inside the same 600 characters, so short notes on
  one subject reach the model together; long notes are still cut by the 600.
- §4.5: the prompt says to report a fact recall lacks as "no note", not as something the
  speaker did not say, and that `correct` also merges; merging is one `correct` call per note.
- Verified by the integration's tests (five short hits all reach the model, the sixth does not;
  the prompt carries the "no note" line and `correct`'s description the merge recipe, each
  mutation-checked) and by asking the household question again through Lara after the release.
- Review (YELLOW): the prompt line is a positive instruction; the merge's call count, its
  partial failure and an expired note are stated. Round 2 (YELLOW): its MAJOR, a merge's own
  replacement pushing out a note still to merge, cannot happen (at most 6 of 10 entries); the
  arithmetic and the 5-call bound are stated, and the minors fixed.
- Test 9 follows.

## Changes in rev 43 (2026-12-14, a question answered without a recall)

- After rev 42, asked how old everyone in the household is, Lara twice answered from the names
  Home Assistant exposes and did not call `recall`, so rev 42's "no note" line never applied.
  §4.4: `recall`'s description now names people, ages, birthdays, plans, arrangements and past
  events, and each recall logs its hit count at INFO, so whether a question reached the memory
  can be read in the log. The operator asked that Lara always recall before answering about the
  household; the prompt now says so, scoped to the household so that general questions do not
  pay for a recall. Verified by the integration's tests and, after the release, through Lara:
  the household question asked ten times must log a recall line each time (a turn without one
  answered without the memory), and the 20 general questions of §4.3 must log none; any miss
  reverts the description and the prompt sentence.
- Review (YELLOW): the log's count is the hits after the cut; the pass rule and the no-recall
  check are stated.

## Changes in rev 44 (2026-12-14, the prompt's length measured)

- §4.3: the memory prompt's length measured on the local model with the whole context in place,
  60 to 2000 words, n = 40 a size: the median rises about 100 ms over that range, inside the
  300 ms budget, and only 2000 words differs measurably from 60. §4.5: the cap becomes 250 words,
  from a measurement instead of a guess; the prompt text is unchanged. The integration's test of
  the cap follows.
- Rev 43's check: the household question asked ten times after the release recalled each time and
  answered from the notes. Of the general questions, one in about 250 logged a recall, against
  rev 43's "none"; the operator kept the sentence (rev 45).

## Changes in rev 45 (2026-12-14, rev 43's check amended)

- Rev 43's pass rule asked that general questions log no recall. The operator kept the "Always use
  recall" sentence after one of about 250 general questions logged a recall in rev 44's sweep, and
  wants Lara to use the memory more often, not less: a needless recall costs about a second on
  that turn (§4.3, memory answers) and answers nothing wrongly, while a missed one answers a
  household question without the notes. The rule is now one-sided: the household question asked
  ten times must log a recall each time; on general questions a recall is allowed, and the check
  fails only if more than 1 in 20 of §4.3's questions logs one, which would show in §4.3's
  latency before it showed anywhere else. Measured: 10 of 10 and 1 in about 250, a pass.
- The operator will also tell Lara in her own prompt to use the memory more often. That prompt is
  the operator's, not the integration's (§4.4); its effect is read in the same log.
- The integration's release 0.2.4 carries rev 44's 250-word cap in its test; the memory prompt is
  unchanged.

## Changes in rev 46 (2026-12-14, three stages)

- §15 (new): the work half of the design is rebuilt as three stages, each a setting, each one of
  Vornik's key kinds: memory (built), delegate (an ordinary companion key on a work project,
  through the integration's own "Vornik work" API with four tools and §7's delivery), and build
  (an agent-admin key whose changes Vornik approves on the phone; outlined). §3, §5, §6 and §13
  point to it. A2A was considered and not chosen (the public agent card). Two Vornik issues
  filed for stage 3: #1114 (input-required push, answering a waiting task, scheduled-run push;
  labelled for the next release) and #1115 (event subscriptions: approvals, write actions,
  inbox, scheduled runs, connection state).
- Review (YELLOW: five major, five minor), all taken: §15.2 now lists its deltas to §7 (the
  route per workflow and its ladder, `cancel` only with a task id, a `waiting` state with its
  transitions and an hourly `status` read, the entry's `area`); `start_work` refuses unlisted and
  writing workflows itself; untrusted results are split into three paths with their radii, and
  the in-turn radius is corrected (room climate, sleep switches and the TV are exposed, not only
  lights); the per-day bound, `which` resolution and the done-when conditions are stated; §8
  points to §15; #1110 is named as stage 2's.
- Review round 2 (YELLOW: two major, four minor), all taken: `waiting` now lives in §7's own
  table, is a state a delivery may start from, and is named non-final with its bounds; §15.2
  keeps a pointer instead of a second table. Delta 2 states both routes' attempts. A failed
  `status` read changes nothing; tests cover `waiting`; §8's work row points to §15.2.
- Review round 3 (YELLOW: three major, four minor), all taken: §7's give-up and push paragraphs
  now name `waiting`; delta 4 states that in mode P an entry without a task id never reaches
  `waiting`; the entry gains `waiting_since`; the tool count, §8's attribution and §7's "Where"
  bullet are updated.
- Review round 4: GREEN (no blocker, no major); its six minors taken (the push drop sentence
  scoped, `waiting`'s 30-day row, delta 3's state, two tests, §8's key row, `answer_work`'s
  options deferred to #1114).

## Changes in rev 47 (2026-12-14, the operator's answers; stage 2 built)

**Decisions** (§15.5): the default level is stage 1 and this house runs stage 2. The work
project is `household-broker`, which already exists, not a new `household-work`. The device
list and the workflow list are options of the integration; both default to empty, which means
all. Recall before answering moves to Vornik: §15.1's first item is withdrawn from this design,
and Home Assistant does nothing for it. §15.2's path 3 risk is accepted.

**Broker or ordinary, both supported.** The integration reads `broker` from `catalog`. On an
ordinary key it passes the request as `prompt`. On a broker key it passes typed `inputs`: the
request fills the schema's one required field when that field is a string, or its one field
when nothing is required, and a schema with no fields takes no inputs. Any other schema cannot
be filled from a sentence: the workflow is refused by voice ("it needs details I can't fill in")
and stays reachable in Vornik. A workflow that declares `proposes` is still refused and is not
offered in the options, whatever the workflow list says.

**As built, ha-vornik 0.3.0.**
- **Stage 2's switch.** Stage 2 is the option "Lara may start work" on a work key's entry,
  which is a second config entry beside the memory key's. A key with `delegate`, `status`,
  `result` and `catalog` and no `recall` is a work key. It raises no repair issue, and it
  registers "Vornik work" only when the switch is on.
- **The four tools of §15.2**, with an API prompt of 46 words.
- **Delivery is §7 in mode P,** with the rev 46 deltas:
  - the hourly `status` read;
  - `waiting`;
  - the 6 h give-up with `cancel`;
  - `unconfirmed` at 6 h;
  - the ladder;
  - one repair issue for an undelivered result;
  - the night hold. It is re-evaluated on the minute timer and on every change of the night
    entity and of a held entry's satellite and presence sensor. The presence sensor is the
    area's Magic Areas `binary_sensor.*_area_state`.
- **Where a result is spoken.** The room satellite is the asking device's `assist_satellite`
  entity. A device without an area, and the typed chat, route to the phone.
- **The webhook's id** is kept in the integration's store, not in the entry, so writing it
  never reloads the entry.
- **Phone-only results are never announced.** §15.2's "Your <label> is on your phone" is
  dropped, because the label would tell the room what was asked.

**Not built yet:**
- links for binary artifacts in `send_result_to_phone`, which sends the text only;
- `start_conversation` for `expects_reply`;
- sensors for the day's count and the budget;
- the cost estimate in `start_work`'s answer;
- mode L (#1110);
- `answer_work` (#1114).

The latency gate of §15.2 (n = 40 a column, both APIs) is measured on the live house before
the work API is added to Lara's agent.

**Code review** (two rounds; round 1 RED, round 2 one major). Taken:

- **A held result with a retry armed belongs to the ladder.** A change in the house no longer
  re-attempts it.
- **The 6 h give-up clock restarts when a wait ends.** The household's wait does not count
  against the task. A workflow that waits more than once is therefore cancelled 6 h after its
  last wait, bounded by the 30-day drop; this revision accepts that.
- **One read or delivery per entry at a time.** An entry skipped because it is busy is picked
  up by the minute timer or the hourly read.
- **Error boundaries** on the webhook, on the timer, and on each entry inside the timer.
- **Transitions are saved before the phones are told.**
- **A 72 h re-notice is marked only once a phone has taken it.** Phones that are down are tried
  again each minute.

Not taken, because §7 rules them:

- **A failed result read counts as a failed attempt** (§7, "When a delivery fails").
- **Night mode is read again inside the hold decision.** Night turning on in between holds the
  result, which is the safe side.

## This house's stage 2 (rev 47; maintained here)

- **The work project** is `household-broker` (a broker project), and its key goes in a second
  Vornik entry. The memory key stays on `household`.
- **Options:**
  - phones: the adults' phones;
  - night entity: the house alarm panel (`armed_night` is the house's night mode);
  - device list: empty, so every satellite and the typed chat may start work;
  - workflow list: empty, so every catalog workflow that writes nothing;
  - phone-only: anything that reads mail or invoices, once such workflows are on the key.
- **Presence** comes from the Magic Areas area-state sensors. The only satellite today is in a
  bedroom, so night holds matter.
- **The agent is Lara.** "Vornik work" is added to her LLM APIs only after the latency gate
  passes on this house. Passed on 2026-12-14; ha-vornik's release notes have the figures.
- **State on 2026-12-14:** ha-vornik 0.3.0 is pushed, not yet released or installed. The work
  key is not minted yet, and `companion_push.allowed_cidrs` on `household-broker` is not set yet.

