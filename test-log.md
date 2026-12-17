# Test log

Run date: 15 Dec 2026 · Python 3.12.3 · `python tests/make_test_log.py`

**Result: 35/35 tests passed.** (Requirement: at least 10 test inputs. Inputs are the CSV files in
`tests/fixtures/` plus the bundled `data/timesheets.csv`.)

Edge cases required by the assignment (a project with zero budget hours, and a day logged with 24 hours) are test(s) 26, 27, 28.

| # | Test input | Expected | Result |
|---|-----------|----------|--------|
| 1 | AI says 'Green' for a project computed as Red | rejected (conflict reported) | ✅ PASS |
| 2 | AI text that states the computed status (Red) | accepted (no problems) | ✅ PASS |
| 3 | AI says 'Red, not Amber' for a Red project | rejected because Amber is a different status | ✅ PASS |
| 4 | email bullet says 'Orion Data Platform - Green' but computed status is Amber | rejected | ✅ PASS |
| 5 | correct email, then the same email without Subject | accepted, then rejected | ✅ PASS |
| 6 | project called 'Green Energy Portal' (Red) with correct text | not a false conflict | ✅ PASS |
| 7 | build all three prompts for the sample data | no employee IDs / entry IDs, small size | ✅ PASS |
| 8 | no GROQ_API_KEY configured | LLMError (fatal) with a clear message | ✅ PASS |
| 9 | mocked AI keeps answering with the wrong status | retried once, then template shown | ✅ PASS |
| 10 | mocked AI is wrong first, correct second | second answer accepted (source = ai) | ✅ PASS |
| 11 | mocked Groq rate-limit error (non-fatal) | template text + readable note, no exception | ✅ PASS |
| 12 | mocked AI that obeys the rules, full report | every project text + email validated, statuses intact | ✅ PASS |
| 13 | Streamlit app on bundled sample, click 'Generate AI report' with mocked AI | no exception, email shown | ✅ PASS |
| 14 | bundled sample data/timesheets.csv | loads, 200+ rows, 6 projects, all 7 columns | ✅ PASS |
| 15 | sample CSV | hours/budget used match hand-checked values (Helios 236/200 = 118%, Orion 88%) | ✅ PASS |
| 16 | sample CSV | 2 Red, 2 Amber, 2 Green; exactly-100% Atlas is Amber | ✅ PASS |
| 17 | CSV without the budget_hours column | DataError naming 'budget_hours' | ✅ PASS |
| 18 | CSV with header but zero rows | DataError 'no timesheet entries' | ✅ PASS |
| 19 | completely empty (0 byte) file | DataError 'file is empty' | ✅ PASS |
| 20 | a text file that is not a timesheet | DataError listing missing columns | ✅ PASS |
| 21 | binary garbage saved as .csv | DataError (clear message, no crash) | ✅ PASS |
| 22 | projects at 79.5%, 80%, 100%, 100.5% of budget - case: Below80 → Green | Green, Amber, Amber, Red | ✅ PASS |
| 23 | projects at 79.5%, 80%, 100%, 100.5% of budget - case: Exactly80 → Amber | Green, Amber, Amber, Red | ✅ PASS |
| 24 | projects at 79.5%, 80%, 100%, 100.5% of budget - case: Exactly100 → Amber | Green, Amber, Amber, Red | ✅ PASS |
| 25 | projects at 79.5%, 80%, 100%, 100.5% of budget - case: Above100 → Red | Green, Amber, Amber, Red | ✅ PASS |
| 26 | project with 0 budget hours and 10 logged hours | no crash, Red, % shown as n/a (NaN) | ✅ PASS |
| 27 | project with 0 budget and 0 hours | 'Not Rated' (no division by zero) | ✅ PASS |
| 28 | single entry of 24 hours | flagged for review, still counted in totals, not removed | ✅ PASS |
| 29 | employee with 7.5h + 6h on two projects (13.5h) and another with exactly 12h | only 13.5h flagged | ✅ PASS |
| 30 | hours = 'abc' and blank | flagged, count as 0 in totals, no crash | ✅ PASS |
| 31 | entry with -3 hours | flagged 'Negative hours', row kept | ✅ PASS |
| 32 | two rows sharing entry_id X1 | both flagged as duplicates, none removed | ✅ PASS |
| 33 | same project with budget 100 and 150 | warning flag, largest budget (150) used | ✅ PASS |
| 34 | blank project name and an unreadable date | both flagged, project grouped as (unassigned) | ✅ PASS |
| 35 | sample CSV | 297 rows before and after flagging; flagged hours still included in totals | ✅ PASS |

## What these tests do and do not cover

* They cover everything deterministic: CSV validation, hours per project, budget used %, rule-based RAG
  (including the 80 % / 100 % boundaries), the 12-hour and 24-hour flags, the guard that rejects AI text with a
  wrong status, prompt contents (no employee IDs, no full CSV) and the error / fallback paths.
* The Groq API is **mocked** in these tests, so they prove the app's handling of good, wrong and failing AI
  answers, **not** the quality of the real model's wording.
* Live-model checks are done by `python eval_prompt_change.py` (needs `GROQ_API_KEY`), which writes
  `prompt-eval-results.md`. See the "Improvement and re-test" section of the README.
