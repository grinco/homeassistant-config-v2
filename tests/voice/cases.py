"""Cases for automation `voice_drop_stt_hallucinations` (automations/voice-drop-stt-hallucinations.json).

Whisper, given a false wake word activation and room noise, transcribes phrases nobody
said ("you", "thank you for watching"). The Lara pipeline then asked the LLM, whose
reply often ended in a question, which re-opened the microphone: the chained nonsense
seen on the office Echo Show on 2026-12-15. The Lara pipeline prefers local intents,
so a conversation-trigger automation answers these phrases first, with no speech.

Each case: the transcript, and whether the run must end silently. Not-silent cases
must match NO intent either: the runner sends them to the built-in agent, which
would execute a matched intent (actuate the house).
"""

CASES = [
    dict(text="you", silent=True, finding="2026-12-15 office Echo: Whisper heard 'you' after a false wake"),
    dict(text="You.", silent=True, finding="punctuation and case do not matter"),
    dict(text="thank you", silent=True, finding="Whisper's commonest hallucination on noise"),
    dict(text="Thank you for watching!", silent=True, finding="YouTube-subtitle hallucination"),
    dict(text="thanks for watching", silent=True, finding="YouTube-subtitle hallucination"),
    dict(text="please subscribe", silent=True, finding="YouTube-subtitle hallucination"),
    dict(text="subtitles by the amara.org community", silent=True, finding="subtitle-credit hallucination"),
    # Real requests that only contain those words must still reach the assistant.
    dict(text="you know what I was thinking about", silent=False, finding="contains 'you': not a whole-transcript match"),
    dict(text="thank you, and what is a fun fact about otters", silent=False, finding="'thank you' plus a request"),
    dict(text="tell me a joke about subtitles", silent=False, finding="near-miss of a hallucination phrase"),
    # Filler (2026-12-17): a false wake in the middle of a conversation transcribes a
    # sound or a stray word. Dropped only when it carries neither a request nor an
    # answer, so a wrong drop costs the same as Lara ending the conversation.
    dict(text="Hmm.", silent=True, finding="filler: hesitation sound"),
    dict(text="Mm-hmm.", silent=True, finding="filler: Whisper writes the hyphen"),
    dict(text="um", silent=True, finding="filler: hesitation sound"),
    dict(text="Uh...", silent=True, finding="filler: trailing dots"),
    dict(text="Oh.", silent=True, finding="filler: interjection"),
    dict(text="Now.", silent=False, finding="review 2026-12-17 F1: answers 'now or later?'"),
    dict(text="Oh, that one.", silent=False, finding="review 2026-12-17 F2: 'oh' opening an answer is not a whole-transcript match"),
    dict(text="Bye.", silent=True, finding="Whisper's noise hallucination; silence ends the conversation anyway"),
    dict(text="Bye-bye.", silent=True, finding="Whisper's noise hallucination"),
    # Follow-up answers: once a trigger matches, Home Assistant answers 'Done' and the
    # LLM never sees the text (conversation/default_agent.py _handle_trigger_result), and
    # no trigger variable tells a follow-up from a fresh wake. These must pass.
    dict(text="Yes.", silent=False, finding="answer to Lara's follow-up question"),
    dict(text="No.", silent=False, finding="answer to Lara's follow-up question"),
    dict(text="Okay.", silent=False, finding="answer to Lara's follow-up question"),
    dict(text="Yeah.", silent=False, finding="answer to Lara's follow-up question"),
    dict(text="hmm, what's the weather tomorrow", silent=False, finding="filler plus a request"),
    dict(text="now tell me a story about otters", silent=False, finding="filler word starts a real request"),
]
