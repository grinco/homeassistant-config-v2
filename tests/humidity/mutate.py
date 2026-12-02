#!/usr/bin/env python3
"""Confirm the humidity cases detect bugs.

Reads the DEPLOYED macro, applies one plausible bug at a time, inlines the mutated
macro in place of the import, and requires at least one case to fail.
"""
import io, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import run  # noqa: E402
from run import CASES  # noqa: E402

LIVE = os.environ.get("HA_CONFIG", "/usr/share/hassio/homeassistant") + "/custom_templates/humidity.jinja"

MUTATIONS = [
    ("ah: Celsius not shifted to kelvin", "* 2.1674 / (273.15 + t)) | round(2)", "* 2.1674 / t) | round(2)"),
    ("ah: fabricated 0 for no input", "{%- else -%}unknown{%- endif -%}\n{%- endmacro -%}\n\n{#- drier", "{%- else -%}0{%- endif -%}\n{%- endmacro -%}\n\n{#- drier"),
    ("need: mould line 80", "mould | float >= 75", "mould | float >= 80"),
    ("need: mould line exclusive", "mould | float >= 75", "mould | float > 75"),
    ("need: dry air outranks the wall", "{%- elif (mould | is_number and mould | float >= 75) or rh | float > 60 -%}drier\n{%- elif rh | float < 40 -%}moister", "{%- elif rh | float < 40 -%}moister\n{%- elif (mould | is_number and mould | float >= 75) or rh | float > 60 -%}drier"),
    ("need: damp line inclusive", "rh | float > 60", "rh | float >= 60"),
    ("need: dry line inclusive", "rh | float < 40", "rh | float <= 40"),
    ("need: unknown mould reads as wet", "(mould | is_number and mould | float >= 75)", "(not mould | is_number or mould | float >= 75)"),
    ("trend: fixed 0.4 again", "{%- set thr = 2.4 * (sat | float) / 100 -%}", "{%- set thr = 0.4 -%}"),
    ("trend: one step, not 1.2", "{%- set thr = 2.4 * (sat | float) / 100 -%}", "{%- set thr = 2.0 * (sat | float) / 100 -%}"),
    # No ">= thr" vs "> thr" mutation: thr is a computed float that a rate never equals exactly,
    # so that mutant is equivalent; the straddles above (0.43/0.44 at 21 C) carry the line.
    ("trend: losing side halved", "rate | float <= -thr", "rate | float <= -thr / 2"),
    ("trend: no rate reads steady", "{%- if not rate | is_number or not sat | is_number -%}unknown", "{%- if not sat | is_number -%}unknown{%- elif not rate | is_number -%}steady"),
    ("trend: no temperature uses 21 C", "{%- set sat = abs_humidity(t, 100) -%}", "{%- set sat = abs_humidity(t if t | is_number else 21, 100) -%}"),
    ("verdict: direction inverted", "(need == 'drier') == (trend == 'losing')", "(need == 'drier') == (trend == 'gaining')"),
    ("verdict: fine room never judged", "{%- elif need == 'fine' -%}{{- 'helping' if", "{%- elif need == 'fine' -%}neutral{{- '' if"),
    ("verdict: fine room direction inverted", "'helping' if (rh | float > 50) == (trend == 'losing') else 'hurting'", "'hurting' if (rh | float > 50) == (trend == 'losing') else 'helping'"),
    ("verdict: fine room middle moved", "(rh | float > 50) == (trend == 'losing')", "(rh | float > 45) == (trend == 'losing')"),
    ("verdict: steady judged", "{%- elif trend == 'steady' -%}neutral", "{%- elif false -%}neutral"),
    ("verdict: the middle judged", "{%- elif need == 'fine' and rh | float == 50 -%}neutral", "{%- elif false -%}neutral"),
    ("effect: sign flipped", "(a_out | float) / (a_sat | float) * 100 - (rh | float)", "(rh | float) - (a_out | float) / (a_sat | float) * 100"),
    ("effect: saturation at outdoor temperature", "{%- set a_sat = abs_humidity(t, 100) -%}", "{%- set a_sat = abs_humidity(ot, 100) -%}"),
    ("minutes: no clamp floor", "{{- [2, [15,", "{{- [0, [15,"),
    ("minutes: ceiling 30", "[15, (m | round(0, 'ceil')) | int] | min", "[30, (m | round(0, 'ceil')) | int] | min"),
    ("minutes: rounded, not up", "(m | round(0, 'ceil'))", "(m | round(0))"),
    ("minutes: air into wetter air", "{%- if effect | int >= 0 -%}{%- set m = 0 -%}", "{%- if false -%}{%- set m = 0 -%}"),
    ("minutes: unrounded effect again", "{%- if effect | int >= 0 -%}{%- set m = 0 -%}", "{%- if a_out >= a -%}{%- set m = 0 -%}"),
    ("minutes: wall target ignored", "{%- set target = [target, a * 70 / (mould | float)] | min -%}", ""),
    ("minutes: no 3-tau cap", "{%- else -%}{%- set m = [3 * tau, tau * log((a - a_out) / (target - a_out))] | min -%}", "{%- else -%}{%- set m = tau * log((a - a_out) / (target - a_out)) -%}"),
    ("minutes: unreachable target 1 tau", "{%- if target <= a_out -%}{%- set m = 3 * tau -%}", "{%- if target <= a_out -%}{%- set m = tau -%}"),
    ("minutes: height ignored", "9.81 * (height | float) * dt", "9.81 * dt"),
    ("minutes: area not divided by 3", "0.6 * (area | float) / 3 *", "0.6 * (area | float) *"),
    ("minutes: signed dT", "{%- set dt = (t - ot) | abs -%}", "{%- set dt = t - ot -%}"),
    ("minutes: bad geometry accepted", "or not vol | is_number or not area | is_number or not height | is_number", "or false"),
    ("line: dry room told to air", "{%- elif need == 'moister' and effect | float < 0 -%}outdoor air is drier — keep windows shut; for stale air only, wide open {{ minutes | int }} min{{ tail }}", "{%- elif need == 'moister' and effect | float < 0 -%}air it wide open {{ minutes | int }} min{{ tail }}"),
    ("season: line 15", "and ot | float < 12 else", "and ot | float < 15 else"),
    ("season: line inclusive", "and ot | float < 12 else", "and ot | float <= 12 else"),
    ("season: no outdoor temperature advises", "'true' if ot | is_number and ot | float < 12 else", "'true' if not ot | is_number or ot | float < 12 else"),
    ("line: improving never said", "{%- set tail = ', improving now' if verdict == 'helping' else '' -%}", "{%- set tail = '' -%}"),
    ("line: fine room advised", "{%- elif need == 'moister' -%}outdoor air is not drier", "{%- else -%}outdoor air is not drier"),
    ("chip: Damp and Dry swapped", "{'drier': 'Damp', 'moister': 'Dry', 'fine': 'OK'}", "{'drier': 'Dry', 'moister': 'Damp', 'fine': 'OK'}"),
    ("chip: unknown rooms get a line", "{%- if need in ['drier', 'moister', 'fine'] -%}\n  {%- set p", "{%- if true -%}\n  {%- set p"),
    # (no "fine rooms get advice" row: an OK room never reaches an advice branch, so dropping the
    #  need != 'fine' guard is an equivalent mutant)
    ("chip: steady never said", "{%- elif verdict == 'neutral' -%}{%- set p = p + ['steady']", "{%- elif false -%}{%- set p = p + ['steady']"),
    ("chip: advice in mild weather", "and effect | is_number and airing_season(ot) == 'true' -%}\n    {%- if need", "and effect | is_number -%}\n    {%- if need"),
    ("line: advice in mild weather", "minutes | is_number and airing_season(ot) == 'true' -%}", "minutes | is_number -%}"),
    ("chip: damp outdoor air still airs", "{%- if need == 'drier' and effect | float >= 0 -%}{%- set p = p + [\"don't air\"]", "{%- if need == 'drier' and effect | float > 0 -%}{%- set p = p + [\"don't air\"]"),
    ("chip: unknown minutes trusted", "and minutes | is_number and minutes | float > 0 -%}{%- set p = p + ['air '", "-%}{%- set p = p + ['air '"),
    ("chip: dry room told to air", "{%- elif need == 'moister' and effect | float < 0 -%}{%- set p = p + ['keep shut']", "{%- elif need == 'moister' -%}{%- set p = p + ['keep shut']"),
    ("chip: verdict dropped", "{%- if verdict == 'helping' -%}{%- set p = p + ['improving']", "{%- if false -%}{%- set p = p + ['improving']"),
    ("chip: hurting reads improving", "{%- elif verdict == 'hurting' -%}{%- set p = p + ['degrading']", "{%- elif verdict == 'hurting' -%}{%- set p = p + ['improving']"),
    ("push: damp outdoor air still airs", "effect | float >= 0 -%}Outdoor", "effect | float > 0 -%}Outdoor"),
    ("push: always 5 minutes", "for {{ minutes | int }} minutes", "for 5 minutes"),
    ("push: 0 minutes passed through", "minutes | float > 0 -%}Open", "minutes | float >= 0 -%}Open"),
    ("push: unknown effect trusted", "{%- elif effect | is_number and minutes | is_number", "{%- elif minutes | is_number"),
]


def main():
    src = io.open(LIVE, encoding="utf-8").read()
    body = src[src.index("{%- macro"):]
    base = run.build(CASES)
    survived = 0
    for label, old, new in MUTATIONS:
        if body.count(old) != 1:
            print("  STALE    %s  (pattern not found once in the live macro)" % label)
            survived += 1
            continue
        tpl = base.replace(run.IMPORT, body.replace(old, new), 1)
        res = [x.strip() for x in str(run.results(tpl)).split("@@@")]
        killed = len(res) != len(CASES) or any(r != str(c["expect"]) for c, r in zip(CASES, res))
        survived += not killed
        print("  %s  %s" % ("KILLED  " if killed else "SURVIVED", label))
    print("\n%d/%d mutations killed" % (len(MUTATIONS) - survived, len(MUTATIONS)))
    return 1 if survived else 0


if __name__ == "__main__":
    sys.exit(main())
