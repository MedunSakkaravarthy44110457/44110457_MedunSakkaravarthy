"""Pandas / validation tests. Docstring format:  'Input: ... | Expected: ...' (used for test-log.md)."""
from pathlib import Path

import pytest

import analysis as an

FIX = Path(__file__).parent / "fixtures"
SAMPLE = Path(__file__).resolve().parents[1] / "data" / "timesheets.csv"


def run(name):
    df = an.load_csv(FIX / name)
    flags = an.flag_entries(df)
    return df, flags, an.project_summary(df, flags)


def row(summary, project):
    return summary[summary["project"] == project].iloc[0]


def test_sample_csv_valid():
    """Input: bundled sample data/timesheets.csv | Expected: loads, 200+ rows, 6 projects, all 7 columns"""
    df = an.load_csv(SAMPLE)
    assert len(df) >= 200 and df["project"].nunique() == 6
    assert set(an.REQUIRED_COLUMNS) <= set(df.columns)


def test_sample_budget_math():
    """Input: sample CSV | Expected: hours/budget used match hand-checked values (Helios 236/200 = 118%, Orion 88%)"""
    s = an.project_summary(an.load_csv(SAMPLE))
    assert row(s, "Helios Mobile App")["total_hours"] == 236 and row(s, "Helios Mobile App")["budget_used_pct"] == 118
    assert row(s, "Orion Data Platform")["budget_used_pct"] == 88
    assert row(s, "Apollo CRM Revamp")["budget_used_pct"] == 60
    assert s["total_hours"].sum() == 890


def test_sample_rag_statuses():
    """Input: sample CSV | Expected: 2 Red, 2 Amber, 2 Green; exactly-100% Atlas is Amber"""
    s = an.project_summary(an.load_csv(SAMPLE))
    assert s["status"].value_counts().to_dict() == {"Red": 2, "Amber": 2, "Green": 2}
    assert row(s, "Atlas Billing Migration")["status"] == "Amber"


def test_missing_column():
    """Input: CSV without the budget_hours column | Expected: DataError naming 'budget_hours'"""
    with pytest.raises(an.DataError, match="budget_hours"):
        an.load_csv(FIX / "missing_column.csv")


def test_header_only():
    """Input: CSV with header but zero rows | Expected: DataError 'no timesheet entries'"""
    with pytest.raises(an.DataError, match="no timesheet entries"):
        an.load_csv(FIX / "header_only.csv")


def test_zero_byte_file():
    """Input: completely empty (0 byte) file | Expected: DataError 'file is empty'"""
    with pytest.raises(an.DataError, match="empty"):
        an.load_csv(FIX / "zero_bytes.csv")


def test_wrong_file_text():
    """Input: a text file that is not a timesheet | Expected: DataError listing missing columns"""
    with pytest.raises(an.DataError, match="Missing required column"):
        an.load_csv(FIX / "not_timesheet.txt.csv")


def test_binary_garbage():
    """Input: binary garbage saved as .csv | Expected: DataError (clear message, no crash)"""
    with pytest.raises(an.DataError):
        an.load_csv(FIX / "binary_garbage.csv")


@pytest.mark.parametrize("project,status", [("Below80", "Green"), ("Exactly80", "Amber"),
                                            ("Exactly100", "Amber"), ("Above100", "Red")])
def test_rag_boundaries(project, status):
    """Input: projects at 79.5%, 80%, 100%, 100.5% of budget | Expected: Green, Amber, Amber, Red"""
    _, _, s = run("boundaries.csv")
    assert row(s, project)["status"] == status


def test_zero_budget_with_hours():
    """Input: project with 0 budget hours and 10 logged hours | Expected: no crash, Red, % shown as n/a (NaN)"""
    _, _, s = run("zero_budget.csv")
    r = row(s, "Unbudgeted")
    assert r["total_hours"] == 10 and r["budget_hours"] == 0
    assert r["status"] == "Red" and r["budget_used_pct"] != r["budget_used_pct"]  # NaN
    assert row(s, "Normal")["status"] == "Green"


def test_zero_budget_zero_hours():
    """Input: project with 0 budget and 0 hours | Expected: 'Not Rated' (no division by zero)"""
    _, _, s = run("zero_budget_zero_hours.csv")
    assert row(s, "Empty")["status"] == "Not Rated"


def test_day_with_24_hours():
    """Input: single entry of 24 hours | Expected: flagged for review, still counted in totals, not removed"""
    df, flags, s = run("day_24h.csv")
    assert len(df) == 2 and row(s, "Alpha")["total_hours"] == 30
    assert flags["entry_id"].tolist() == ["D1"]
    assert "24 hours" in flags.iloc[0]["reason"]


def test_employee_day_over_12h():
    """Input: employee with 7.5h + 6h on two projects (13.5h) and another with exactly 12h | Expected: only 13.5h flagged"""
    _, flags, _ = run("multi_entry_day.csv")
    assert sorted(flags["entry_id"]) == ["M1", "M2"]


def test_non_numeric_hours():
    """Input: hours = 'abc' and blank | Expected: flagged, count as 0 in totals, no crash"""
    _, flags, s = run("non_numeric_hours.csv")
    assert sorted(flags["entry_id"]) == ["N1", "N2"] and row(s, "Alpha")["total_hours"] == 5


def test_negative_hours_flagged():
    """Input: entry with -3 hours | Expected: flagged 'Negative hours', row kept"""
    df, flags, _ = run("negative_hours.csv")
    assert len(df) == 2 and "Negative hours" in flags.iloc[0]["reason"]


def test_duplicate_entry_ids():
    """Input: two rows sharing entry_id X1 | Expected: both flagged as duplicates, none removed"""
    df, flags, _ = run("duplicates.csv")
    assert len(df) == 3 and flags["entry_id"].tolist() == ["X1", "X1"]


def test_inconsistent_budget():
    """Input: same project with budget 100 and 150 | Expected: warning flag, largest budget (150) used"""
    _, _, s = run("inconsistent_budget.csv")
    r = row(s, "Alpha")
    assert bool(r["budget_inconsistent"]) and r["budget_hours"] == 150


def test_missing_project_and_bad_date():
    """Input: blank project name and an unreadable date | Expected: both flagged, project grouped as (unassigned)"""
    _, flags, s = run("missing_project_date.csv")
    assert an.UNASSIGNED in s["project"].tolist() and len(flags) == 2


def test_flagging_never_changes_totals():
    """Input: sample CSV | Expected: 297 rows before and after flagging; flagged hours still included in totals"""
    df = an.load_csv(SAMPLE)
    n = len(df)
    an.flag_entries(df)
    assert len(df) == n == 297 and df["_hours"].sum() == 890
