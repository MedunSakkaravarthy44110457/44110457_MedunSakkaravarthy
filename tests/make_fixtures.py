"""Create the small CSV test inputs in tests/fixtures/ (run once; the files are committed)."""
from pathlib import Path

F = Path(__file__).parent / "fixtures"
F.mkdir(exist_ok=True)
H = "entry_id,employee,project,task,date,hours,budget_hours\n"

files = {
    "missing_column.csv": "entry_id,employee,project,task,date,hours\nT1,EMP-1,Alpha,Design,2026-11-02,4\n",
    "header_only.csv": H,
    "not_timesheet.txt.csv": "This is just a paragraph of text.\nIt is not a timesheet at all.\n",
    "boundaries.csv": H + "\n".join([
        "B1,EMP-1,Below80,Task,2026-11-02,79.5,100",
        "B2,EMP-1,Exactly80,Task,2026-11-02,80,100",
        "B3,EMP-2,Exactly100,Task,2026-11-02,100,100",
        "B4,EMP-2,Above100,Task,2026-11-02,100.5,100"]) + "\n",
    "zero_budget.csv": H + "\n".join([
        "Z1,EMP-1,Unbudgeted,Discovery,2026-11-02,6,0",
        "Z2,EMP-2,Unbudgeted,Prototype,2026-11-03,4,0",
        "Z3,EMP-1,Normal,Build,2026-11-02,10,100"]) + "\n",
    "zero_budget_zero_hours.csv": H + "Z1,EMP-1,Empty,Placeholder,2026-11-02,0,0\n",
    "day_24h.csv": H + "\n".join([
        "D1,EMP-1,Alpha,Overnight release,2026-11-02,24,100",
        "D2,EMP-2,Alpha,Normal work,2026-11-02,6,100"]) + "\n",
    "multi_entry_day.csv": H + "\n".join([
        "M1,EMP-1,Alpha,Task A,2026-11-02,7.5,100",
        "M2,EMP-1,Beta,Task B,2026-11-02,6,100",
        "M3,EMP-2,Alpha,Task C,2026-11-02,6,100",
        "M4,EMP-2,Beta,Task D,2026-11-02,6,100"]) + "\n",   # EMP-1 = 13.5 (flag), EMP-2 = exactly 12 (no flag)
    "non_numeric_hours.csv": H + "\n".join([
        "N1,EMP-1,Alpha,Task,2026-11-02,abc,100",
        "N2,EMP-1,Alpha,Task,2026-11-03,,100",
        "N3,EMP-1,Alpha,Task,2026-11-04,5,100"]) + "\n",
    "negative_hours.csv": H + "N1,EMP-1,Alpha,Correction,2026-11-02,-3,100\nN2,EMP-1,Alpha,Work,2026-11-03,5,100\n",
    "duplicates.csv": H + "\n".join([
        "X1,EMP-1,Alpha,Task,2026-11-02,4,100",
        "X1,EMP-2,Alpha,Task,2026-11-02,4,100",
        "X2,EMP-1,Alpha,Task,2026-11-03,4,100"]) + "\n",
    "inconsistent_budget.csv": H + "I1,EMP-1,Alpha,Task,2026-11-02,4,100\nI2,EMP-1,Alpha,Task,2026-11-03,4,150\n",
    "missing_project_date.csv": H + "P1,EMP-1,,Task,2026-11-02,4,100\nP2,EMP-1,Alpha,Task,not-a-date,4,100\n",
}
for name, text in files.items():
    (F / name).write_text(text, encoding="utf-8")
(F / "zero_bytes.csv").write_bytes(b"")
(F / "binary_garbage.csv").write_bytes(bytes(range(128, 256)) * 4)
print("fixtures written:", len(files) + 2)
