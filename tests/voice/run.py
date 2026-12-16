#!/usr/bin/env python3
"""Run the voice hallucination cases through Home Assistant's built-in conversation agent.

Uses the ha-mcp server as transport (as tests/climate does), never the Home Assistant API.
The built-in agent checks sentence triggers before intents, which is the order a Lara
pipeline run with prefer_local_intents uses before handing off to the LLM.
A silent case passes when a sentence trigger matched and answered with empty speech; a
not-silent case passes when nothing matched, so the real pipeline hands it to the LLM.
"""
import json, os, sys, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.append(os.path.join(HERE, "..", "climate"))
import harness  # noqa: E402
from cases import CASES  # noqa: E402


def mcp(tool, arguments):
    url = harness._mcp_url()
    if not url:
        raise SystemExit("no ha-mcp endpoint configured")

    def rpc(method, params, _id):
        req = urllib.request.Request(url, data=json.dumps({"jsonrpc": "2.0", "id": _id, "method": method,
                                                           "params": params}).encode(),
                                     headers={"Content-Type": "application/json",
                                              "Accept": "application/json, text/event-stream"})
        body = urllib.request.urlopen(req, timeout=60).read().decode()
        for line in body.splitlines():
            if line.startswith("data:"):
                return json.loads(line[5:].strip())
        return json.loads(body)

    rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                       "clientInfo": {"name": "voice-tests", "version": "1"}}, 1)
    out = rpc("tools/call", {"name": tool, "arguments": arguments}, 2)
    if "error" in out:
        raise RuntimeError(out["error"])
    return json.loads(out["result"]["content"][0]["text"])


def recognise(text):
    """What the built-in agent WOULD do, without executing anything (recognition only)."""
    r = mcp("ha_call_service", {"ws_command": "conversation/agent/homeassistant/debug",
                                "data": {"sentences": [text], "language": "en"}})
    return (r.get("result") or {}).get("results", [None])[0]


def outcome(text):
    """'silent', 'passed on', or what else happened, for one transcript.

    Never executes an intent against the real house (docs/voice-assistant-design.md §10):
    recognition only, and a full run only once recognition shows a sentence trigger
    (the trigger then answers, so no intent can run). In a pipeline run a strict local
    match that finds no device is handed to the LLM like no match at all, so only a
    sentence trigger or a full builtin match keeps the transcript from the LLM."""
    rec = recognise(text)
    if not rec or not rec.get("match"):
        return "passed on"
    if rec.get("source") != "trigger":
        return "local intent %s (would execute)" % (rec.get("intent") or {}).get("name")
    r = mcp("ha_manage_pipeline", {"action": "process", "sentence": text, "language": "en",
                                   "agent_id": "conversation.home_assistant"})
    if "speech" not in r:
        return "no speech field (the trigger may not have answered): %r" % r
    if r.get("speech") == "" and r.get("response_type") != "error":
        return "silent"
    return "trigger answered %r" % r.get("speech")


def main():
    bad = 0
    for c in CASES:
        got = outcome(c["text"])
        want = "silent" if c["silent"] else "passed on"
        ok = got == want
        bad += not ok
        print("%s  %-45r want %-9s got %s" % ("PASS" if ok else "FAIL", c["text"], want, got))
    print("%d/%d passed" % (len(CASES) - bad, len(CASES)))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
