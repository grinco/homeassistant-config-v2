"""Evaluate the LIVE climate decision expressions against synthetic inputs.

The one rule this suite exists to enforce:

    THE TEST NEVER CONTAINS THE LOGIC.

Every expression under test is read out of the running configuration at run
time -- `automations.yaml` for the control loop, `.storage/core.config_entries`
for the resolved-temperature template sensors.  A case supplies inputs and an
expected output, never a reimplementation.  If the automation changes, the
suite runs against the new expression and tells you what moved.

That matters here because the whole failure history of this system is fixes
that moved a hazard rather than closing it.  A test suite holding its own copy
of the logic would have agreed with every one of them.
"""

import io
import json
import os
import re
import urllib.error
import urllib.request

AUTOMATIONS = os.environ.get("HA_AUTOMATIONS", "/usr/share/hassio/homeassistant/automations.yaml")
SCRIPTS = os.environ.get("HA_SCRIPTS", "/usr/share/hassio/homeassistant/scripts.yaml")
ENTRIES = os.environ.get("HA_ENTRIES", "/usr/share/hassio/homeassistant/.storage/core.config_entries")
CONFIGURATION = os.environ.get("HA_CONFIGURATION", "/usr/share/hassio/homeassistant/configuration.yaml")
AUTOMATION_ID = "1789725511503"          # climate -- maintain per-room targets
PURIFIER_ID = "1789947000001"            # purifier -- run after the cat toilet
HA_URL = os.environ.get("HA_URL", "http://localhost:8123")

SENTINEL = "|CASE|"


class ExtractionError(Exception):
    pass


_AUTOMATIONS_CACHE = {}


def live_automations():
    """automations.yaml, parsed once per version of the file. Read-only: callers share the result.

    Parsing takes ~1.6 s and every case naming an automation needs it (2026-12-25). Keyed on the
    path, mtime and size, so an edit during a run is still seen.
    """
    import yaml

    stat = os.stat(AUTOMATIONS)
    key = (AUTOMATIONS, stat.st_mtime_ns, stat.st_size)
    if key not in _AUTOMATIONS_CACHE:
        with io.open(AUTOMATIONS, encoding="utf-8") as fh:
            autos = yaml.safe_load(fh)
        _AUTOMATIONS_CACHE.clear()
        _AUTOMATIONS_CACHE[key] = autos
    return _AUTOMATIONS_CACHE[key]


def live_scripts():
    """scripts.yaml: {script id: config}."""
    import yaml

    with io.open(SCRIPTS, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def load_expressions(automation_id=AUTOMATION_ID):
    """Pull every named `variables:` expression out of a live automation, or of a script when the
    id is written "script.<id>".

    Also collects `value_template` strings from conditions, keyed by the step's
    `alias` where it has one -- a guard expressed as a condition is still a
    decision, and this system's habit is to put the interesting logic there.
    """
    if automation_id.startswith("script."):
        script = live_scripts().get(automation_id[len("script."):])
        if script is None:
            raise ExtractionError("%s not found in %s" % (automation_id, SCRIPTS))
        match = [{"actions": script.get("sequence")}]
    else:
        match = [a for a in live_automations() if str(a.get("id")) == automation_id]
    if not match:
        raise ExtractionError("automation %s not found in %s" % (automation_id, AUTOMATIONS))

    found = {}

    def walk(node):
        if isinstance(node, dict):
            block = node.get("variables")
            if isinstance(block, dict):
                for name, tpl in block.items():
                    if isinstance(tpl, str):
                        found.setdefault(name, tpl)
            if node.get("alias") and isinstance(node.get("value_template"), str):
                found.setdefault(node["alias"], node["value_template"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(match[0].get("actions") or [])
    walk(match[0].get("conditions") or [])
    return found


# Every copy of the house's definition of night: (who, automation id or "sensor", key).  cases.py
# runs the same truth table against each, and wiring.py fails on a live copy missing from here.
# The automations keep their own copy rather than reading `binary_sensor.lighting_night`: they
# trigger on the alarm changing, and a template entity re-renders on that same state change, so a
# run reading the helper can see the night before the edge (audit 2026-10-20).  Dashboard cards
# have no such race and read the helper (lint C22).
NIGHT_CONSUMERS = (
    ("climate", AUTOMATION_ID, "night"),
    ("radiators", "1790300000001", "night"),
    ("adaptive lighting", "1790200000001", "sleep_on"),
    ("lights", "sensor", "Lighting night"),
    ("bedroom purifier", "1792300000001", "night"),
    ("stop the AC", "1798400000001", "night"),
)
NIGHT_HELPER = "binary_sensor.lighting_night"


def night_definitions():
    """Every live template that defines night: names the alarm's armed_night AND the schedule.

    Yields (where, key) in the same shape as NIGHT_CONSUMERS.  An expression that only reads the
    schedule (the preheat window) or only the alarm (Away, the alarm sync) is not a definition.
    """
    def defines(tpl):
        # Bare substrings, so neither quote style nor is_state() vs states() == hides a copy.
        return "armed_night" in tpl and "schedule.climate_night" in tpl

    autos = live_automations()
    for auto in autos:
        aid = str(auto.get("id"))
        found = {}
        for part in ("actions", "conditions"):
            stack = [auto.get(part) or []]
            while stack:
                node = stack.pop()
                if isinstance(node, dict):
                    block = node.get("variables")
                    if isinstance(block, dict):
                        for name, tpl in block.items():
                            if isinstance(tpl, str) and defines(tpl):
                                found[name] = True
                    if isinstance(node.get("value_template"), str) and defines(node["value_template"]):
                        found[node.get("alias") or "<unnamed condition>"] = True
                    # Any other template (a message, a target, a service field) defining night is a
                    # copy too, and has no name the truth table could run: report it as such.
                    for k, v in node.items():
                        if (k not in ("variables", "value_template") and isinstance(v, str)
                                and defines(v)):
                            found["<template in %s>" % k] = True
                    stack.extend(v for k, v in node.items() if k != "variables")
                elif isinstance(node, list):
                    stack.extend(node)
        for key in found:
            yield aid, key
    # Every template helper, not only the prefixes the suite reaches: a copy hiding in a helper the
    # suite never loads is the one that drifts unnoticed.
    with io.open(ENTRIES, encoding="utf-8") as fh:
        entries = json.load(fh)["data"]["entries"]
    for entry in entries:
        if entry.get("domain") == "template" and defines(json.dumps(entry.get("options") or {})):
            yield "sensor", entry.get("title") or ""


# Template sensors the suite is allowed to reach. The prefix filter is what keeps
# an unrelated template helper elsewhere in the instance from being swept in.
SENSOR_PREFIXES = ("Climate ", "House ", "Radiation ", "Lighting ", "Any ", "Energy ", "Presence ", "Corridor zone ")


def load_sensor_templates():
    """Pull the `state:` template of every template sensor the suite covers."""
    with io.open(ENTRIES, encoding="utf-8") as fh:
        data = json.load(fh)
    out = {}
    for entry in data["data"]["entries"]:
        if entry.get("domain") != "template":
            continue
        title = entry.get("title") or ""
        if not title.startswith(SENSOR_PREFIXES):
            continue
        opts = entry.get("options") or {}
        state = opts.get("state")
        if isinstance(state, str):
            out[title] = state
        # A flow template helper can gate itself with an `availability` template as
        # well as its `state`. That is the HA-idiomatic way to say "this instrument
        # is not giving me a reading", and it is invisible to a state-only oracle --
        # so it is exposed here under "<title>::availability" and tested like any
        # other expression. Learned the hard way: gating inside `state` by rendering
        # an empty string does NOT reliably clear the entity; HA kept the previous
        # numeric value instead.
        # The config flow nests `availability` inside a collapsed `additional_options`
        # section; HA flattens it when it sets the entry up, so it can be in either
        # place depending on how the entry was written. Check both.
        avail = opts.get("availability")
        if not isinstance(avail, str):
            avail = (opts.get("additional_options") or {}).get("availability")
        if isinstance(avail, str):
            out[title + "::availability"] = avail
    yaml_sensors = load_yaml_sensor_templates()
    clash = sorted(set(out) & set(yaml_sensors))
    if clash:
        # Two definitions of one name means two entities fighting for one id in the house, and
        # the suite would test only one of them (review 2026-12-20 F1).
        raise ExtractionError("template sensor defined both as a UI helper and in YAML: %s" % clash)
    out.update(yaml_sensors)
    return out


def load_yaml_sensor_templates():
    """The same, for state-based `template:` sensors in configuration.yaml (2026-12-20).

    A sensor that needs `attributes:` cannot be a UI helper, so it lives in YAML; without this the
    suite would lose sight of it the day it moves. Each attribute is exposed as
    "<name>::<attribute>" and tested like the state. Trigger-based blocks are skipped: their
    templates read `trigger`, which a state oracle cannot supply. Only the modern `template:` list
    is read; a legacy `sensor: - platform: template` block would be invisible here."""
    import yaml

    class _Loader(yaml.SafeLoader):
        pass

    # !include, !secret and friends: the value is irrelevant here, only the template text is.
    _Loader.add_multi_constructor("!", lambda loader, suffix, node: None)
    with io.open(CONFIGURATION, encoding="utf-8") as fh:
        conf = yaml.load(fh, Loader=_Loader) or {}
    out = {}
    for block in conf.get("template") or []:
        if not isinstance(block, dict) or block.get("triggers") or block.get("trigger"):
            continue
        for sensor in (block.get("sensor") or []) + (block.get("binary_sensor") or []):
            name = sensor.get("name") or ""
            if not name.startswith(SENSOR_PREFIXES) or not isinstance(sensor.get("state"), str):
                continue
            out[name] = sensor["state"]
            for attr, tpl in (sensor.get("attributes") or {}).items():
                if isinstance(tpl, str):
                    out[name + "::" + attr] = tpl
    return out


ROOM_MAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rooms.local.json")


class RoomsUnavailable(Exception):
    """The local room-alias map is absent, so the kids'-room cases cannot run."""


def load_rooms():
    """Map a published room alias (kid1/kid2) to its live entity ids.

    The two children's bedrooms are named after the operator's children on the
    live instance, and this repository is PUBLIC.  Cases therefore name rooms by
    alias only; `rooms.local.json` holds the live ids and is gitignored.  It is
    the one file in the suite that must never be committed.

    A missing map does NOT silently drop those cases -- `run.py` prints how many
    were skipped and why.  A case that vanishes quietly is worse than one that
    fails, because the count still looks green.
    """
    try:
        with io.open(ROOM_MAP, encoding="utf-8") as fh:
            return json.load(fh)
    except IOError:
        raise RoomsUnavailable(
            "tests/climate/rooms.local.json is missing -- the kids'-room cases "
            "name rooms by alias and need the local map to reach the live ids. "
            "See tests/climate/README.md."
        )


_QUOTED = re.compile(r"^\s*('[^']*'|\"[^\"]*\")\s*$")
_NUMERIC = re.compile(r"^\s*-?\d+(\.\d+)?\s*$")
_BOOL = re.compile(r"^\s*(true|false)\s*$")


def check_substitution_type(old, new, label):
    """Reject a substitution whose literal does not match the call's return type.

    Substitution is a source-to-source rewrite, so it can change an expression's
    MEANING rather than merely inject a value -- and a type-mismatched literal
    that still evaluates is precisely the case that passes for the wrong reason.

    `states()` returns a STRING.  `states('x') | float(-999)` relies on that: if
    a case substitutes the bare number 23.0 where the live system yields '23.0',
    the case stops exercising the string-coercion path the automation actually
    runs, and an entity reporting 'unavailable' would no longer be represented.
    So a `states()` substitution must be quoted.  `is_state()` returns a bool and
    `now().timestamp()` a float; those are checked the same way.
    """
    new = str(new)
    if old.startswith("states(") and not _QUOTED.match(new) and new.strip() != "none":
        raise ExtractionError(
            "%s: substituting %s with %r -- states() returns a STRING, so the "
            "literal must be quoted (e.g. \"'23.0'\") or the case stops testing "
            "the coercion path the automation really takes" % (label, old, new))
    if old.startswith("is_state(") and not _BOOL.match(new):
        raise ExtractionError(
            "%s: substituting %s with %r -- is_state() returns a BOOLEAN, "
            "use true/false" % (label, old, new))
    if old.endswith("timestamp()") and not _NUMERIC.match(new):
        raise ExtractionError(
            "%s: substituting %s with %r -- a timestamp must be numeric"
            % (label, old, new))


def apply_substitutions(expression, subs, label):
    """Replace impure reads with literals, asserting every rule actually fires.

    Two distinct hazards, both of which would make a case pass for the wrong
    reason, and they need separate guards:

    1. A rule that does not match leaves the expression reading REAL state, so
       the case silently tests the live house instead of its inputs.  Every rule
       must therefore match at least once or the case is an error, not a pass.
    2. A rule that DOES match but injects the wrong type rewrites the meaning of
       the expression rather than supplying a value.  See check_substitution_type.
    """
    for old, new in (subs or {}).items():
        if old not in expression:
            raise ExtractionError(
                "%s: substitution %r never matched -- the expression changed shape, "
                "so this case is no longer testing what it claims" % (label, old)
            )
        check_substitution_type(old, new, label)
        expression = expression.replace(old, str(new))
    return expression


def _literal(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if value is None:
        return "none"
    if isinstance(value, (list, tuple)):
        # A list is a list in the automation too: HA renders "{{ [...] }}" to a native list.
        return "[%s]" % ", ".join(_literal(v) for v in value)
    if isinstance(value, dict):
        # A service response (recorder.get_statistics) is a mapping, nested.
        return "{%s}" % ", ".join("%s: %s" % (_literal(k), _literal(v)) for k, v in value.items())
    return json.dumps(str(value))


def render_case(case, expressions, sensors):
    """Build the Jinja fragment that evaluates one case."""
    label = case["name"]
    if "sensor" in case:
        source = sensors
        key = case["sensor"]
        kind = "sensor"
    elif case.get("automation"):
        source = load_expressions(case["automation"])
        key = case["expr"]
        kind = "expression"
    else:
        source = expressions
        key = case["expr"]
        kind = "expression"
    if key not in source:
        raise ExtractionError("%s: %s %r not found in the live config" % (label, kind, key))

    expression = apply_substitutions(source[key], case.get("subs"), label)
    preamble = "".join(
        "{%% set %s = %s %%}" % (name, _literal(value))
        for name, value in sorted((case.get("given") or {}).items())
    )
    return "%s%s{%% set __out %%}%s{%% endset %%}{{ __out | trim }}" % (
        preamble, "", expression,
    )


def build_template(cases, expressions, sensors):
    parts = []
    for case in cases:
        parts.append("%s%s" % (SENTINEL, render_case(case, expressions, sensors)))
    return "".join(parts) + SENTINEL


def _token():
    token = os.environ.get("HA_TOKEN")
    if token:
        return token.strip()
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".ha_token")
    if os.path.exists(path):
        with io.open(path, encoding="utf-8") as fh:
            return fh.read().strip()
    return None


def _mcp_url():
    """The local ha-mcp endpoint, if this machine has one configured.

    Using it as transport means the suite runs with no setup at all: the MCP
    server already holds Home Assistant credentials.  A long-lived token is
    still supported and takes precedence, for CI or another machine.
    """
    if os.environ.get("HA_MCP_URL"):
        return os.environ["HA_MCP_URL"]
    path = os.path.expanduser("~/.claude.json")
    if not os.path.exists(path):
        return None
    try:
        with io.open(path, encoding="utf-8") as fh:
            cfg = json.load(fh)
    except (ValueError, OSError):
        return None
    server = (cfg.get("mcpServers") or {}).get("ha-mcp") or {}
    return server.get("url")


def _evaluate_via_mcp(template, url):
    def rpc(method, params, _id):
        req = urllib.request.Request(
            url,
            data=json.dumps({"jsonrpc": "2.0", "id": _id, "method": method,
                             "params": params}).encode("utf-8"),
            headers={"Content-Type": "application/json",
                     "Accept": "application/json, text/event-stream"},
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            body = resp.read().decode("utf-8")
        for line in body.splitlines():
            if line.startswith("data:"):
                return json.loads(line[5:].strip())
        return json.loads(body)

    rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                       "clientInfo": {"name": "climate-tests", "version": "1"}}, 1)
    out = rpc("tools/call", {"name": "ha_eval_template",
                             "arguments": {"template": template}}, 2)
    if "error" in out:
        raise RuntimeError("MCP error: %s" % out["error"])
    content = out["result"]["content"][0]["text"]
    try:
        return json.loads(content)["result"]
    except (ValueError, KeyError):
        return content


def evaluate(template):
    """Render a template through Home Assistant. Returns the raw string."""
    token = _token()
    if not token:
        url = _mcp_url()
        if url:
            return _evaluate_via_mcp(template, url)
        raise RuntimeError("NO_TOKEN")
    req = urllib.request.Request(
        HA_URL.rstrip("/") + "/api/template",
        data=json.dumps({"template": template}).encode("utf-8"),
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8")


CHUNK = 12


def evaluate_cases(cases, expressions, sensors):
    """Render every case, in batches.

    One request per case would be slow; one request for all of them silently
    broke at ~50 KB, when the suite passed 90 cases and Home Assistant started
    returning the template instead of its result -- every case "failing" at
    once, which reads like a catastrophic regression and is nothing of the
    kind. Batching keeps each request small and bounds the blast radius of a
    render error to one chunk.
    """
    out = []
    i = 0
    while i < len(cases):
        batch = cases[i:i + CHUNK]
        rendered = evaluate(build_template(batch, expressions, sensors))
        res = split_results(rendered, len(batch))
        for r in res:
            if SENTINEL.strip("|") in r or r.startswith("{%"):
                raise ExtractionError(
                    "a case rendered to template source rather than a result -- "
                    "the batch was not evaluated. Lower CHUNK.")
        out.extend(res)
        i = i + CHUNK
    return out


def split_results(rendered, count):
    parts = rendered.split(SENTINEL)
    # leading and trailing empties from the delimiters
    body = parts[1:-1] if len(parts) >= 2 else []
    if len(body) != count:
        raise ExtractionError(
            "expected %d results, parsed %d -- a case probably failed to render"
            % (count, len(body))
        )
    return [p.strip() for p in body]
