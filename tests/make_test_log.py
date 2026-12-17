"""Run the test suite and write test-log.md from the REAL results.   Usage: python tests/make_test_log.py"""
import platform
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


class Collector:
    def __init__(self):
        self.docs, self.results = {}, {}

    def pytest_collection_modifyitems(self, items):
        for it in items:
            self.docs[it.nodeid] = (it.function.__doc__ or it.name).strip().splitlines()[0]

    def pytest_runtest_logreport(self, report):
        if report.when == "call" or (report.when == "setup" and report.outcome != "passed"):
            self.results[report.nodeid] = report.outcome


def main():
    c = Collector()
    pytest.main([str(ROOT / "tests"), "-q", "-p", "no:cacheprovider"], plugins=[c])
    rows, passed, edge = [], 0, []
    for i, (nodeid, outcome) in enumerate(c.results.items(), 1):
        doc = c.docs[nodeid]
        inp, _, exp = doc.partition(" | Expected: ")
        inp = inp.removeprefix("Input: ")
        if "[" in nodeid:
            inp += " - case: " + nodeid.split("[", 1)[1].rstrip("]").replace("-", " → ")
        ok = outcome == "passed"
        if any(k in inp.lower() for k in ("0 budget", "single entry of 24")):
            edge.append(str(i))
        passed += ok
        rows.append(f"| {i} | {inp.replace('|', '/')} | {exp.replace('|', '/')} | {'✅ PASS' if ok else '❌ FAIL'} |")
    total = len(rows)
    md = f"""# Test log

Run date: {date.today():%d %b %Y} · Python {platform.python_version()} · `python tests/make_test_log.py`

**Result: {passed}/{total} tests passed.** (Requirement: at least 10 test inputs. Inputs are the CSV files in
`tests/fixtures/` plus the bundled `data/timesheets.csv`.)

Edge cases required by the assignment (a project with zero budget hours, and a day logged with 24 hours) are test(s) {', '.join(edge)}.

| # | Test input | Expected | Result |
|---|-----------|----------|--------|
""" + "\n".join(rows) + """

## What these tests do and do not cover

* They cover everything deterministic: CSV validation, hours per project, budget used %, rule-based RAG
  (including the 80 % / 100 % boundaries), the 12-hour and 24-hour flags, the guard that rejects AI text with a
  wrong status, prompt contents (no employee IDs, no full CSV) and the error / fallback paths.
* The Groq API is **mocked** in these tests, so they prove the app's handling of good, wrong and failing AI
  answers, **not** the quality of the real model's wording.
* Live-model checks are done by `python eval_prompt_change.py` (needs `GROQ_API_KEY`), which writes
  `prompt-eval-results.md`. See the "Improvement and re-test" section of the README.
"""
    (ROOT / "test-log.md").write_text(md, encoding="utf-8")
    print(f"test-log.md written: {passed}/{total} passed")
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()
