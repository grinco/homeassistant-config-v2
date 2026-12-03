#!/usr/bin/env python3
"""Confirm the qundis_total cases detect bugs.

Reads the DEPLOYED macro, applies one plausible bug at a time, inlines the mutated
macro in place of the import, and requires at least one case to fail.
"""
import io, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import run  # noqa: E402
from run import CASES  # noqa: E402

LIVE = os.environ.get("HA_CONFIG", "/usr/share/hassio/homeassistant") + "/custom_templates/water_meter.jinja"

MUTATIONS = [
    ("rose: an equal reading moves", "and state | float > last | float", "and state | float >= last | float"),
    ("rose: unchecked last", "state | is_number and last | is_number and", "state | is_number and"),
    ("ended: a gone meter holds the run", "'true' if not present or", "'true' if"),
    ("ended: no 3-hour cap", "elapsed | float > 10800", "elapsed | float > 1e9"),
    ("ended: cap inclusive", "elapsed | float > 10800", "elapsed | float >= 10800"),
    ("ended: the end rule ignored", "      or water_session_over(still) == 'true' else 'false'", "      else 'false'"),
    ("over: back to 6 minutes", "still | float >= 16", "still | float >= 6"),
    ("over: threshold exclusive", "still | float >= 16", "still | float > 16"),
    ("over: no number ends the session", "and still | float >= 16 else 'false'", "and still | float >= 16 else 'true'"),
    ("rise: a fall counts as negative", "[((hi | max) - (lo | min)) | round(1), 0] | max", "((hi | max) - (lo | min)) | round(1)"),
    ("rise: baseline is the start reading, not the low", "(lo | min)) | round(1), 0]", "(lo | last)) | round(1), 0]"),
    ("rise: peak is the end reading, not the max", "((hi | max) - (lo", "((hi | last) - (lo"),
    ("rise: peak is the min", "((hi | max) - (lo", "((hi | min) - (lo"),
    ("rise: low is the max", "(lo | min)) | round(1), 0]", "(lo | max)) | round(1), 0]"),
    ("rise: live fallback dropped", "{%- set lo = lows | select('is_number') | map('float') | list -%}", "{%- set lo = lows[:1] | select('is_number') | map('float') | list -%}"),
    ("rise: dead sensor invents a rise", "{%- else -%}0{%- endif -%}\n{%- endmacro -%}", "{%- else -%}99{%- endif -%}\n{%- endmacro -%}"),
    ("big-endian digits", "format((h[6:8] ~ h[4:6] ~ h[2:4] ~ h[0:2]) | int / 1000) -}}{%- endif -%}", "format(h | int / 1000) -}}{%- endif -%}"),
    ("litres not m3", "h[0:2]) | int / 1000) -}}{%- endif -%}", "h[0:2]) | int) -}}{%- endif -%}"),
    ("hex digits accepted", "c113ffff)([0-9]{8})", "c113ffff)([0-9a-f]{8})"),
    ("long frame not decoded", "|5344.{62}c113ffff", ""),
    ("short frame not decoded", "3c44.{42}0c13|", ""),
    ("short offset unanchored", "^(?:3c44.{42}0c13", "(?:0c13"),
    ("backwards accepted", "v >= p and ", ""),
    ("no jump limit", " and v - p <= 10", ""),
    ("jump limit exclusive at 5", "v - p <= 10", "v - p <= 5"),
    ("raw filters nothing out: total skips checks", "{%- set v = qundis_raw(data) | float(none) -%}", "{%- set v = qundis_raw(data) | float(none) -%}{%- set p = none -%}"),
    ("rejected frame becomes 0", "{{- '%.3f' | format(p) -}}", "0"),
    ("unknown becomes 0", "\nunknown\n", "\n0\n"),
    ("unknown prev rejects", "((p is none and v > 0)", "((false"),
    ("zero accepted as first reading", "(p is none and v > 0)", "(p is none)"),
    ("long offset drift", "5344.{62}c113ffff", "5344.{61}c113ffff"),
    ("uppercase not folded", "(data or '') | lower | regex_findall('^(?:3c44", "(data or '') | regex_findall('^(?:3c44"),
    ("history: year and month swapped", "{%- set y = g[0] -%}{%- set mo = g[2] -%}", "{%- set y = g[2] -%}{%- set mo = g[0] -%}"),
    ("history: date year without high bits", "(b1 // 16) * 8", "0"),
    ("history: month not masked", "{%- set month = b1 % 16 -%}", "{%- set month = b1 -%}"),
    ("history: impossible date accepted", "{%- if day < 1 or month < 1 or month > 12 -%}", "{%- if false -%}"),
    ("kind: shower threshold 10", "(d_shower | float(0)) >= 8", "(d_shower | float(0)) >= 10"),
    ("kind: shower threshold exclusive", "(d_shower | float(0)) >= 8", "(d_shower | float(0)) > 8"),
    ("kind: shower without volume", "(d_shower | float(0)) >= 8 and l >= 10", "(d_shower | float(0)) >= 8"),
    ("kind: bath threshold 3", "(d_bath | float(0)) >= 4", "(d_bath | float(0)) >= 3"),
    ("kind: bath volume 30", "and l >= 40", "and l >= 30"),
    ("kind: bath before shower", "{%- if (d_shower | float(0)) >= 8 and l >= 10 -%}shower\n{%- elif (d_bath | float(0)) >= 4 and l >= 40 -%}bath", "{%- if (d_bath | float(0)) >= 4 and l >= 40 -%}bath\n{%- elif (d_shower | float(0)) >= 8 and l >= 10 -%}shower"),
    ("span: leading trickles kept", "{%- if ns.k is none -%}{%- set ns.k = i -%}{%- endif -%}", "{%- set ns.k = 1 -%}"),
    ("span: trailing trickles kept", "{%- set ns.j = i -%}", ""),
    ("span: end at the last reading", "{%- set j = ns.j if ns.j is not none else (r | count) - 1 -%}", "{%- set j = (r | count) - 1 -%}"),
    ("span: 3 L rule exclusive", "[l >= 3 or q >= 0.5]", "[l > 3 or q >= 0.5]"),
    ("span: 3 L rule dropped", "[l >= 3 or q >= 0.5]", "[q >= 0.5]"),
    ("span: rate rule dropped", "[l >= 3 or q >= 0.5]", "[l >= 3]"),
    ("span: rate 1 L/min", "[l >= 3 or q >= 0.5]", "[l >= 3 or q >= 1]"),
    # 2026-12-03: the core at 15 % of the fastest interval, plus one flow interval either side
    ("span: core at 10 % of the peak", ">= 0.15 * ns.peak", ">= 0.10 * ns.peak"),
    # 2026-12-03 sensor.water_flow
    ("flow: litres per second", "/ ((t | float - last_t | float) / 60)) | round(2)", "/ (t | float - last_t | float)) | round(2)"),
    ("flow: m3 not litres", "(total | float - last_total | float) * 1000 /", "(total | float - last_total | float) /"),
    ("flow: an unreadable total reads as 0", "{{- {'flow': none, 'total': last_total, 't': last_t} | to_json -}}", "{{- {'flow': 0, 'total': last_total, 't': last_t} | to_json -}}"),
    ("flow: an unreadable total moves the baseline", "{{- {'flow': none, 'total': last_total, 't': last_t} | to_json -}}", "{{- {'flow': none, 'total': total, 't': t} | to_json -}}"),
    ("flow: the first frame reads as 0", "or total | float < last_total | float or t | float <= last_t | float -%}\n{{- {'flow': none,", "or total | float < last_total | float or t | float <= last_t | float -%}\n{{- {'flow': 0,"),
    ("flow: a step back is negative flow", " or total | float < last_total | float or t", " or t"),
    ("flow: a step back keeps the old baseline", "{{- {'flow': none, 'total': total | float, 't': t | float} | to_json -}}", "{{- {'flow': none, 'total': last_total, 't': last_t} | to_json -}}"),
    ("flow: a zero-length interval divides", " or t | float <= last_t | float -%}", " -%}"),
    ("flow: an unreadable total with no baseline starts one", "{{- {'flow': none, 'total': last_total, 't': last_t} | to_json -}}", "{{- {'flow': none, 'total': last_total, 't': last_t if last_t is not none else t} | to_json -}}"),
    ("flow: strings not read", "{%- if not (total | is_number and t | is_number) -%}", "{%- if not (total is number and t is number) -%}"),
    ("span: core at 20 % of the peak", ">= 0.15 * ns.peak", ">= 0.20 * ns.peak"),
    # PR #95 review: a shower beside a bath fill (2.2 against 10.4 L/min) must stay above the line
    ("span: core at 25 % of the peak", ">= 0.15 * ns.peak", ">= 0.25 * ns.peak"),
    ("span: a zero-length interval divides by zero", "{%- set q = l / mins if mins > 0 else 0 -%}", "{%- set q = l / mins -%}"),
    ("span: core ignores the peak", " and ns.rate[i - 1] >= 0.15 * ns.peak", ""),
    ("span: no interval kept before the core", "{%- set ns.k = ns.k - 1 -%}", ""),
    ("span: no interval kept after the core", "{%- set ns.j = ns.j + 1 -%}", ""),
    ("span: a trickle kept before the core", "ns.k > 1 and ns.flow[ns.k - 2]", "ns.k > 1"),
    ("span: a trickle kept after the core", "ns.j < (r | count) - 1 and ns.flow[ns.j]", "ns.j < (r | count) - 1"),
    ("span: all-trickle run reported empty", "{%- set k = ns.k if ns.k is not none else 1 -%}", "{%- set k = ns.k if ns.k is not none else r | count - 1 -%}"),
    ("span: start at the kept reading, not before it", "(r[j][1] | float - r[k - 1][1] | float)", "(r[j][1] | float - r[k][1] | float)"),
    ("span: minutes from the first reading", "(r[j][0] | float - r[k][0] | float) / 60", "(r[j][0] | float - r[0][0] | float) / 60"),
    ("kind: dead sensor reads 100", "(d_shower | float(0))", "(d_shower | float(100))"),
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
