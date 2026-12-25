#!/usr/bin/env python3
"""The harness parses automations.yaml once, and never serves a stale or damaged copy. Offline.

    python3 tests/climate/harness_test.py

2026-12-25: every case naming an automation parsed the whole file again (~1.6 s each), so run.py took
over four minutes.
"""

import io
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import yaml  # noqa: E402

import harness  # noqa: E402

DOC = """
- id: '1'
  actions: [{variables: {a: '%s'}}]
- id: '2'
  actions: [{variables: {b: 'two'}}]
"""


def main():
    failures, parses, real = [], [], yaml.safe_load

    def check(what, got, want):
        ok = got == want
        print("  %s  %s" % ("PASS" if ok else "FAIL", what))
        if not ok:
            failures.append(what)
            print("        expected %r, got %r" % (want, got))

    def counting(stream):
        parses.append(1)
        return real(stream)

    yaml.safe_load, before = counting, harness.AUTOMATIONS
    try:
        with tempfile.TemporaryDirectory() as tmp:
            harness.AUTOMATIONS = os.path.join(tmp, "automations.yaml")

            def write(text):
                with io.open(harness.AUTOMATIONS, "w", encoding="utf-8") as fh:
                    fh.write(DOC % text)

            write("one")
            first = harness.load_expressions("1")
            check("reads the expression", first, {"a": "one"})
            check("reads another automation", harness.load_expressions("2"), {"b": "two"})
            check("one parse for both", len(parses), 1)
            first["a"] = "mutated"
            check("a caller's change does not reach the next caller", harness.load_expressions("1"), {"a": "one"})
            write("edited")
            check("an edited file is read again", harness.load_expressions("1"), {"a": "edited"})
            harness.AUTOMATIONS = os.path.join(tmp, "gone.yaml")
            try:
                harness.load_expressions("1")
                check("a missing file is an error, not the cached copy", "loaded", "OSError")
            except OSError:
                check("a missing file is an error, not the cached copy", "OSError", "OSError")
    finally:
        yaml.safe_load, harness.AUTOMATIONS = real, before
    print("\n%s" % ("ok" if not failures else "%d failed" % len(failures)))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
