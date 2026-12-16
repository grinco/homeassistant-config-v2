# Wake word second opinion: design (draft, 2026-12-16)

Status: **plan, not built.** The deciding fact (§3) was measured on 2026-12-16: the stream
starts after the wake word, so Design A cannot be built on VACA as it is. §5 is the plan.

## 1. Goal

A false wake word activation must not reach the assistant. The satellite keeps waking
on its small on-device model; a stronger model on a server re-checks the wake word, and
a run it rejects ends silently, before speech-to-text output reaches the LLM.

Target: well under one false wake a day per room (the operator's "Alexa-level"; Amazon's own
rate is not public, so this number is the target). Recall must not
drop for the household's real voices (measured on household recordings, never committed).

## 2. What is known (measured or read in code, 2026-12-16)

- **Satellites:** the office Echo Show runs VACA 0.14.1 (integration) on LineageOS. Its
  wake word engines are all on the device: `openwakeword`, `openwakeword_rt`,
  `microwakeword`.
- **The flow on a wake:** the device sends a Wyoming `Detection` (the wake word name),
  then `RunPipeline(start_stage=asr)`, then audio. Home Assistant's
  `wyoming/assist_satellite.py` starts the pipeline at speech-to-text; VACA subclasses it
  (`custom_components/vaca/assist_satellite.py`). Home Assistant never sees the audio the
  device's model scored, unless the device includes it at the start of the stream.
- **The pipeline:** `Lara`, speech-to-text `stt.datatank_npu_whisper_turbo`, agent
  `conversation.ollama_conversation`, `prefer_local_intents` on. Sentence triggers run
  before the agent in every run (`default_pipeline.py`). PR #165 uses this to silence
  Whisper's hallucinations ("you", "thanks for watching").
- **Models available:** the openWakeWord `.onnx` models from the private grinco/wakeword-lab
  repository. On openWakeWord upstream's validation set (10.7 h of speech, music and noise
  with no wake word), `hey_lara.onnx` false-wakes 0.09/h at threshold 0.7 and hears 53% of
  synthetic test clips; the old community `lara.onnx` hears 31% at 0 false wakes/h.
- **VACA runs custom openWakeWord models on the device:** `.onnx` files in
  `/config/vaca/custom/openwakeword/` become wake word options for its `openwakeword` engine
  (`custom_components/vaca/custom.py`), like the microWakeWord ones.

## 3. The deciding fact: does the stream contain the wake word?

If VACA streams a pre-roll (the second or so before the detection), the wake word is at
the start of what Home Assistant receives, and a server can re-score it (§4). If the stream
starts after the detection, the wake word never leaves the device, and verification needs
a different route (§5).

**Measured 2026-12-16: no pre-roll.** `assist_pipeline: debug_recording_dir` saved the
incoming audio of 8 office Echo runs (microWakeWord wakes, 2.0-6.2 s each). Nobody listened
to them: `hey_lara.onnx` and `lara.onnx` scored each one, and no window in any recording
scored above 0.16; in the first 1.5 s every score was 0.00. Five of the eight start in
near-silence (RMS under 70 of 32768 over the first 0.3 s), which a wake word just before
would not leave. Caveat: openWakeWord needs about 0.5 s of audio before it scores at all, so
a wake word squeezed entirely into the first half second would be missed; the quiet starts
make that unlikely. A partial pre-roll too short to score would lead to the same place: §5.
The copies were scored on the GPU host and deleted; nothing was committed.

## 4. Design A: the stream contains the wake word

A **verifying speech-to-text entity** sits in front of the real one:

1. A small custom integration provides `stt.lara_verified`; the Lara pipeline uses it.
2. It reads the first ~1.5 s of the stream and scores it with the strong model (openWakeWord
   `.onnx` on the CPU here, or a larger model on the GPU host through a small HTTP service).
3. **Accepted:** it forwards the whole stream (buffered start plus the rest) to
   `stt.datatank_npu_whisper_turbo` and returns that transcript.
4. **Rejected:** it returns a fixed sentinel transcript, which a sentence trigger (as in
   PR #165) answers with empty speech. The run ends silently with no error tone and no
   LLM call. It also logs the score, so the threshold is tuned from real rejections.

Why speech-to-text: it is the first stage that receives the audio, and Home Assistant
offers no hook between the wake word and speech-to-text. A proxy entity changes no Home
Assistant or VACA code, and switching the pipeline back to the plain entity undoes it.

Costs: the start of the transcript is delayed by the verification (target under 150 ms on
this host for a 1.5 s window). The verifier must fail open (forward unverified) if its model
or the GPU host is unreachable or slower than a hard timeout, so the assistant never goes
deaf, and its state must be an entity (verifying / failing open) so that failing open is
visible without reading logs (review 2026-12-16, F1). A rejected run must stay silent even
if the sentinel's trigger does not fire; a test proves it on the Lara pipeline (F2).

## 5. Design B: the stream starts after the wake word

This is the measured case: the wake word cannot be re-checked from what Home Assistant
receives. Options, those that need nothing upstream first:

1. **A stronger model on the device.** VACA already runs custom openWakeWord `.onnx` files.
   Running `hey_lara.onnx` (0.09 false wakes/h on the benchmark) instead of a microWakeWord
   model trades some recall for far fewer false wakes, with no new code. Compared on the
   office Echo for a week each: false wakes by the household's log, misses by asking.
2. **Better training data for the on-device model** (wakeword-lab): short everyday words
   that the office Echo woke on ("no", "now", "okay", and their Russian and Czech
   neighbours) as synthetic hard negatives, then the household's own recordings from every
   member, for both positives and negatives.
3. **Plausibility only:** a verifying entity checks that the speech after the wake looks
   like a request (voice activity, the transcript's shape). It catches noise wakes but not a
   spoken non-wake word. PR #165 already covers the commonest case, Whisper's
   hallucinations on noise.
4. **Ask VACA upstream for a pre-roll** (send the last ~1 s before the detection). Then
   Design A applies unchanged. Unknown timeline.
5. **Wake word on the server** (satellites stream continuously; Home Assistant runs
   `RunPipeline(start_stage=wake)`). Needs VACA to stream in that mode (unconfirmed), and
   sends continuous audio from every room to this host, which is a privacy decision of its
   own. Rejected unless a separate design makes the case.

## 6. Steps

1. Done: §3 measured (no pre-roll).
2. **Baseline first:** false wakes per day on the office Echo with its current model,
   counted from the household's reports and the pipeline debug view, so options 1 and 2 are
   measured against a number (review F3).
3. Option 1: one week on `hey_lara.onnx` (or the accent-trained `hey_lara_v2.onnx` if its
   retrain hears more), compared with the microWakeWord week.
4. Option 2: everyday-word hard negatives in wakeword-lab now; household recordings from
   every member next (a recording page, kept local, never committed).
5. Option 4: open the VACA feature request; Design A waits for it.
6. The debug recording option comes out of `configuration.yaml` and the recordings are
   deleted once step 2 has its baseline; keeping it on records every room's requests, so
   any longer window is the operator's decision.
