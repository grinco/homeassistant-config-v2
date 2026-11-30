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
