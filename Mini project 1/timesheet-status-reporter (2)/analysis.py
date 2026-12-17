"""analysis.py - every number in this project is computed here with pandas.

The LLM never counts, sums, averages, filters or decides a RAG status.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

REQUIRED_COLUMNS = ["entry_id", "employee", "project", "task", "date", "hours", "budget_hours"]

# RAG thresholds (% of budget used) - decided here in code, the AI only explains them.
GREEN_BELOW = 80.0    # Green: used < 80 %
AMBER_UPTO = 100.0    # Amber: 80 % <= used <= 100 %   |   Red: used > 100 %
DAILY_LIMIT_HOURS = 12.0
UNASSIGNED = "(unassigned)"

RAG_RULE_TEXT = "Green: below 80% of budget | Amber: 80-100% | Red: above 100%"
STATUS_ORDER = ["Red", "Amber", "Green", "Not Rated"]
STATUS_EMOJI = {"Red": "🔴", "Amber": "🟠", "Green": "🟢", "Not Rated": "⚪"}
_SEVERITY = {"Red": 0, "Amber": 1, "Not Rated": 2, "Green": 3}


class DataError(Exception):
    """Raised for a wrong / empty / unreadable file. The message is shown to the user."""


# --------------------------------------------------------------------------- loading
def load_csv(source) -> pd.DataFrame:
    """Read a CSV (path or file-like) and return the validated, prepared DataFrame."""
    try:
        raw = pd.read_csv(source, dtype=str, keep_default_na=False)
    except pd.errors.EmptyDataError:
        raise DataError("The file is empty. Please upload a CSV with a header row and timesheet entries.")
    except pd.errors.ParserError as exc:
        raise DataError(f"The file could not be read as a CSV ({exc}).")
    except UnicodeDecodeError:
        raise DataError("The file is not a text CSV (it could not be decoded). Please upload timesheets.csv.")
    return prepare(raw)


def prepare(raw: pd.DataFrame) -> pd.DataFrame:
    """Validate columns, parse types and add helper columns (prefixed with '_')."""
    df = raw.copy()
    df.columns = [str(c).strip().lower().replace(" ", "_") for c in df.columns]
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise DataError(
            f"Missing required column(s): {', '.join(missing)}. "
            f"Expected columns: {', '.join(REQUIRED_COLUMNS)}. "
            f"Found: {', '.join(map(str, df.columns)) or 'none'}."
        )
    df = df[REQUIRED_COLUMNS].copy()
    for col in REQUIRED_COLUMNS:
        df[col] = df[col].astype(str).str.strip()
    df = df[~df[REQUIRED_COLUMNS].eq("").all(axis=1)].reset_index(drop=True)
    if df.empty:
        raise DataError("The file has a header row but no timesheet entries.")

    df["_project"] = df["project"].where(df["project"] != "", UNASSIGNED)
    hours = pd.to_numeric(df["hours"], errors="coerce")
    df["_hours"] = hours.where(np.isfinite(hours))
    budget = pd.to_numeric(df["budget_hours"], errors="coerce")
    df["_budget"] = budget.where(np.isfinite(budget))
    df["_date"] = pd.to_datetime(df["date"], errors="coerce", format="mixed")

    # Total hours the same employee logged on the same date (across all projects).
    df["_day_total"] = np.nan
    ok = df["_date"].notna() & (df["employee"] != "")
    if ok.any():
        df.loc[ok, "_day_total"] = df[ok].groupby(["employee", "_date"])["_hours"].transform("sum")
    return df


def raw_columns(df: pd.DataFrame) -> pd.DataFrame:
    """The columns of the original file (without helper columns) for previewing."""
    return df[REQUIRED_COLUMNS]


# --------------------------------------------------------------------------- RAG
def budget_used_pct(total_hours: float, budget_hours: float) -> float:
    """Budget used in %, or NaN when there is no usable budget (missing / zero / negative)."""
    if budget_hours is None or pd.isna(budget_hours) or budget_hours <= 0:
        return float("nan")
    return total_hours / budget_hours * 100.0


def compute_rag(total_hours: float, budget_hours: float) -> str:
    """Rule-based RAG status. Green < 80 %, Amber 80-100 %, Red > 100 % of budget.

    Edge cases: zero budget with hours logged = Red (all effort is unbudgeted, i.e. infinitely
    over budget); zero budget and no hours, or missing/negative budget = "Not Rated".
    Comparisons use cross-multiplication so the 80 % and 100 % boundaries are exact.
    """
    if budget_hours is None or pd.isna(budget_hours) or budget_hours < 0:
        return "Not Rated"
    if budget_hours == 0:
        return "Red" if total_hours > 0 else "Not Rated"
    used = total_hours * 100.0
    if used < GREEN_BELOW * budget_hours:
        return "Green"
    if used <= AMBER_UPTO * budget_hours:
        return "Amber"
    return "Red"


# --------------------------------------------------------------------------- flags
def flag_entries(df: pd.DataFrame) -> pd.DataFrame:
    """Return suspicious entries with a reason. Nothing is removed from the data."""
    reasons: dict[int, list[str]] = {i: [] for i in df.index}
    h = df["_hours"]

    for i in df.index[h.isna()]:
        reasons[i].append("Hours missing or not a number (counted as 0 in totals)")
    for i in df.index[h < 0]:
        reasons[i].append("Negative hours")
    for i in df.index[h == 24]:
        reasons[i].append("24 hours in a single entry - please verify")
    for i in df.index[h > 24]:
        reasons[i].append("More than 24 hours in a single entry - not possible, please verify")
    for i in df.index[df["_day_total"] > DAILY_LIMIT_HOURS]:
        reasons[i].append(
            f"Employee total of {df.at[i, '_day_total']:g} h on this date (above {DAILY_LIMIT_HOURS:g} h)")
    for i in df.index[df["_date"].isna()]:
        reasons[i].append("Date missing or unreadable")
    for i in df.index[df["employee"] == ""]:
        reasons[i].append("Employee ID missing")
    for i in df.index[df["project"] == ""]:
        reasons[i].append(f"Project missing (grouped as {UNASSIGNED})")
    for i in df.index[df["entry_id"] == ""]:
        reasons[i].append("entry_id missing")
    dup = df["entry_id"].duplicated(keep=False) & (df["entry_id"] != "")
    for i in df.index[dup]:
        reasons[i].append("Duplicate entry_id")

    flagged = [i for i, r in reasons.items() if r]
    out = df.loc[flagged, ["entry_id", "employee", "project", "task", "date", "hours"]].copy()
    out["reason"] = ["; ".join(reasons[i]) for i in flagged]
    return out


# --------------------------------------------------------------------------- summaries
def project_summary(df: pd.DataFrame, flags: pd.DataFrame | None = None) -> pd.DataFrame:
    """One row per project: hours, budget, budget used %, RAG status and review counts."""
    if flags is None:
        flags = flag_entries(df)
    grouped = df.groupby("_project", sort=True)
    out = pd.DataFrame({
        "entries": grouped.size(),
        "total_hours": grouped["_hours"].sum(),
        "budget_hours": grouped["_budget"].max(),
        "distinct_budgets": grouped["_budget"].nunique(),
    })
    out.loc[out["budget_hours"] < 0, "budget_hours"] = np.nan
    out["budget_inconsistent"] = out["distinct_budgets"] > 1
    out = out.drop(columns="distinct_budgets")

    out["budget_used_pct"] = [budget_used_pct(t, b) for t, b in zip(out["total_hours"], out["budget_hours"])]
    out["remaining_hours"] = out["budget_hours"] - out["total_hours"]
    out["status"] = [compute_rag(t, b) for t, b in zip(out["total_hours"], out["budget_hours"])]

    end = df["_date"].max()
    if pd.notna(end):
        recent = df[df["_date"] > end - pd.Timedelta(days=7)]
        last7 = recent.groupby("_project")["_hours"].sum()
    else:
        last7 = pd.Series(dtype=float)
    out["hours_last_7_days"] = last7.reindex(out.index).fillna(0.0)

    out["entries_over_12h_day"] = (
        df[df["_day_total"] > DAILY_LIMIT_HOURS].groupby("_project").size().reindex(out.index).fillna(0).astype(int))
    out["flagged_entries"] = (
        df.loc[flags.index].groupby("_project").size().reindex(out.index).fillna(0).astype(int))

    out.index.name = "project"
    out = out.reset_index()
    out["_sev"] = out["status"].map(_SEVERITY)
    out = (out.sort_values(["_sev", "budget_used_pct"], ascending=[True, False], na_position="first")
              .drop(columns="_sev").reset_index(drop=True))
    return out


def weekly_hours(df: pd.DataFrame) -> pd.DataFrame:
    """Hours per project per week (week starts Monday) - long format for charts."""
    valid = df[df["_date"].notna()].copy()
    if valid.empty:
        return pd.DataFrame(columns=["week_start", "project", "hours"])
    valid["week_start"] = valid["_date"] - pd.to_timedelta(valid["_date"].dt.weekday, unit="D")
    wk = valid.groupby(["week_start", "_project"])["_hours"].sum().reset_index()
    return wk.rename(columns={"_project": "project", "_hours": "hours"})


def portfolio_stats(df: pd.DataFrame, summary: pd.DataFrame, flags: pd.DataFrame) -> dict:
    over = df["_day_total"] > DAILY_LIMIT_HOURS
    dates = df["_date"].dropna()
    counts = summary["status"].value_counts().reindex(STATUS_ORDER, fill_value=0)
    return {
        "entries": int(len(df)),
        "projects": int(len(summary)),
        "total_hours": float(df["_hours"].sum()),
        "status_counts": {k: int(v) for k, v in counts.items()},
        "flagged_entries": int(len(flags)),
        "entries_over_12h_day": int(over.sum()),
        "employee_days_over_12h": int(df.loc[over, ["employee", "_date"]].drop_duplicates().shape[0]),
        "period_start": dates.min() if len(dates) else None,
        "period_end": dates.max() if len(dates) else None,
    }


def data_quality_notes(summary: pd.DataFrame, flags: pd.DataFrame) -> list[str]:
    notes = []
    for p in summary.loc[summary["budget_inconsistent"], "project"]:
        notes.append(f"'{p}' has more than one budget_hours value in the file; the largest was used.")
    for p in summary.loc[summary["status"] == "Not Rated", "project"]:
        notes.append(f"'{p}' could not be rated (no usable budget and no hours).")
    if len(flags):
        notes.append(f"{len(flags)} entries are flagged for review (nothing was removed).")
    return notes


def period_label(stats: dict) -> str:
    if stats["period_start"] is None:
        return "dates unavailable"
    return f"{stats['period_start']:%d %b %Y} to {stats['period_end']:%d %b %Y}"
