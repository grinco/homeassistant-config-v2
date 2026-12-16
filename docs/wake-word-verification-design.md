# Wake word second opinion: design (draft, 2026-12-16)

Status: **plan, not built.** One fact decides the design (§3) and has not been measured.

## 1. Goal

A false wake word activation must not reach the assistant. The satellite keeps waking
on its small on-device model; a stronger model on a server re-checks the wake word, and
a run it rejects ends silently, before speech-to-text output reaches the LLM. This is how
Amazon's Echo works: a small on-device model, then cloud verification of the same audio.

Target: "Alexa-level" false wakes, meaning well under one a day per room. Recall must not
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
- **Models available as a second opinion:** the wakeword-lab openWakeWord `.onnx` models
  (being retrained with a strict false-wake penalty, benchmarked on upstream's 10.7 h
  validation set), and larger models that only a server can run.

## 3. The deciding fact: does the stream contain the wake word?

If VACA streams a pre-roll (the second or so before the detection), the wake word is at
the start of what Home Assistant receives, and a server can re-score it (§4). If the stream
starts after the detection, the wake word never leaves the device, and verification needs
a different route (§5).

**Measurement (step 1, needs an operator OK: configuration.yaml + a restart):**
`assist_pipeline: debug_recording_dir: /config/assist_recordings` saves each run's
incoming audio as WAV. Wake the office Echo ten times ("Hey, Lara! what time is it"), then
listen to and plot the start of each recording: is "Hey Lara" in it, and how many
milliseconds before the command start? Then remove the option and delete the recordings,
which are household voices: local only, never committed.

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
this host for a 1.5 s window). The verifier must fail open (forward unverified, log it) if
its model or the GPU host is unreachable, so the assistant never goes deaf.

## 5. Design B: the stream starts after the wake word

The wake word cannot be re-checked from what Home Assistant receives. Options, cheapest
first:

1. **Ask VACA for a pre-roll** (an upstream feature request: send the last ~1 s of audio
   before the detection). Then Design A applies unchanged.
2. **Wake word on the server:** satellites stream audio continuously and Home Assistant
   detects the wake word itself (`RunPipeline(start_stage=wake)`), with the strong model
   only. That means continuous audio from every room over Wi-Fi to this host. It needs VACA
   to support streaming in that mode, and it raises privacy and CPU questions to settle
   first.
3. **Plausibility only:** the verifying entity checks that the speech after the wake word
   looks like a request (voice activity, the transcript's shape), which catches noise
   wakes but not a spoken non-wake word. PR #165 already covers the commonest case.

## 6. Steps

1. Measure §3 (operator OK for the restart).
2. Choose A or B from the measurement; companion review of this document.
3. A: the verifying entity, test first (recordings of accepted and rejected wakes, scored
   by the real model; a verifier that fails open is a test case), shadow mode for a week
   (it logs its verdict but forwards everything), then enforcing.
4. Recordings from the household (all members) feed both the wake word models and the
   verifier's threshold.
