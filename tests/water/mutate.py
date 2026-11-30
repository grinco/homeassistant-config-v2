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
    ("big-endian digits", "(h[6:8] ~ h[4:6] ~ h[2:4] ~ h[0:2])", "h"),
    ("litres not m3", "| int / 1000", "| int"),
    ("hex digits accepted", "([0-9]{8})", "([0-9a-f]{8})"),
    ("long frame not decoded", "|5344.{62}c113ffff", ""),
    ("short frame not decoded", "3c44.{42}0c13|", ""),
    ("short offset unanchored", "^(?:3c44.{42}0c13", "(?:0c13"),
    ("backwards accepted", "v >= p and ", ""),
    ("no jump limit", " and v - p <= 10", ""),
    ("jump limit exclusive at 5", "v - p <= 10", "v - p <= 5"),
    ("rejected frame becomes 0", "{{- '%.3f' | format(p) -}}", "0"),
    ("unknown becomes 0", "\nunknown\n", "\n0\n"),
    ("unknown prev rejects", "(p is none or (", "(false or ("),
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
