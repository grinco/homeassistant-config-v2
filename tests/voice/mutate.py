#!/usr/bin/env python3
"""Confirm the voice cases detect a missing filter: turn the automation off, require at
least one silent case to fail, turn it back on (also on error). The live automation is
off for a few seconds; the worst effect is a hallucinated phrase reaching the LLM."""
import sys
import run

ENTITY = "automation.voice_drop_speech_to_text_hallucinations"


def switch(on):
    run.mcp("ha_call_service", {"domain": "automation", "service": "turn_on" if on else "turn_off",
                                "entity_id": ENTITY})


def main():
    switch(False)
    try:
        failed = [c["text"] for c in run.CASES if c["silent"] and run.outcome(c["text"]) != "silent"]
    finally:
        switch(True)
    state = run.mcp("ha_get_state", {"entity_id": ENTITY, "fields": ["state"]})
    print("automation back:", state.get("data", state).get("state"))
    if not failed:
        print("MUTANT SURVIVED: cases pass with the filter off")
        sys.exit(1)
    print("killed: %d silent case(s) failed with the filter off" % len(failed))


if __name__ == "__main__":
    main()
