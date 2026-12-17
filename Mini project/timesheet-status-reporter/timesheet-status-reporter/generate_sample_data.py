"""Generate the synthetic sample dataset (data/timesheets.csv).

All employee IDs are masked (EMP-1xx) and every project / task is invented, so the file
contains no real personal or confidential data. Run:  python generate_sample_data.py

The dataset is deliberately built to exercise every rule in the app:
  * Green, Amber (incl. exactly 100 %) and Red projects
  * a project with ZERO budget hours
  * a day with 24 hours in a single entry
  * an employee-day above 12 hours made of two entries on different projects
  * a single 13 hour entry
"""
import random
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

random.seed(59)

DAILY_CAP = 8.0  # normal entries never push an employee above this per day
START, END = date(2026, 11, 2), date(2026, 12, 11)  # 6 working weeks (Mon-Fri)
DAYS = [START + timedelta(d) for d in range((END - START).days + 1)
        if (START + timedelta(d)).weekday() < 5]

# project -> (budget_hours, target_logged_hours, team, tasks)
PROJECTS = {
    "Apollo CRM Revamp": (350, 210, ["EMP-101", "EMP-102", "EMP-103", "EMP-111", "EMP-112"], [
        "Customer data model design", "Build lead-scoring API", "Contact import tool development",
        "Dashboard UI wireframes", "Sprint planning and backlog grooming", "Write regression test cases",
        "Fix bugs in contact merge feature", "Stakeholder demo preparation", "Code review and refactoring"]),
    "Orion Data Platform": (200, 176, ["EMP-103", "EMP-104", "EMP-105", "EMP-106", "EMP-109"], [
        "Design ingestion pipeline", "Build ETL jobs for sales data", "Data quality rule implementation",
        "Warehouse schema optimisation", "Pipeline monitoring setup", "Performance tuning of nightly load",
        "Document data lineage", "Fix failing batch jobs", "Sprint planning and backlog grooming"]),
    "Helios Mobile App": (200, 236, ["EMP-105", "EMP-106", "EMP-107", "EMP-108", "EMP-110"], [
        "Implement login and onboarding screens", "Push notification integration", "Fix Android crash on startup",
        "iOS build and TestFlight release", "UI polish and accessibility fixes", "Offline sync development",
        "Rework payments screen after design change", "Beta tester bug triage", "App store submission checklist"]),
    "Atlas Billing Migration": (160, 160, ["EMP-102", "EMP-103", "EMP-108", "EMP-109"], [
        "Map legacy invoice fields", "Write migration scripts", "Reconcile migrated invoices",
        "Cutover rehearsal", "Update billing runbook", "Validate tax calculations",
        "Customer communication drafts", "Fix rounding differences in totals"]),
    "Zephyr Internal Portal": (0, 18, ["EMP-104", "EMP-110"], [
        "Initial discovery workshop (unplanned request)", "Collect requirements from HR team",
        "Prototype landing page", "Evaluate SSO options"]),
    "Nimbus Cloud Audit": (200, 90, ["EMP-101", "EMP-107", "EMP-111", "EMP-112"], [
        "Inventory cloud resources", "Review IAM policies", "Cost optimisation analysis",
        "Security group review", "Prepare audit findings report", "Tagging standard proposal"]),
}

# Edge-case entries: (employee, date, project, task, hours)
SPECIALS = [
    ("EMP-107", date(2026, 11, 18), "Helios Mobile App", "Overnight production release and rollback verification", 24.0),
    ("EMP-103", date(2026, 11, 24), "Orion Data Platform", "Emergency fix for broken nightly load", 7.5),
    ("EMP-103", date(2026, 11, 24), "Atlas Billing Migration", "Cutover rehearsal", 6.0),
    ("EMP-111", date(2026, 11, 12), "Apollo CRM Revamp", "Data migration cutover support", 13.0),
]

load = {}  # (employee, date) -> hours already logged
rows = []

def add(emp, d, proj, task, h):
    load[(emp, d)] = load.get((emp, d), 0) + h
    rows.append((emp, d, proj, task, h))

for s in SPECIALS:
    add(*s)

for proj, (budget, target, team, tasks) in PROJECTS.items():
    remaining = target - sum(s[4] for s in SPECIALS if s[2] == proj)
    guard = 0
    while remaining > 0:
        guard += 1
        assert guard < 20000, "generator stuck"
        h = min(random.choice([1, 1.5, 2, 2.5, 3, 3.5, 4, 4.5, 5]), remaining)
        emp, d = random.choice(team), random.choice(DAYS)
        if load.get((emp, d), 0) + h <= DAILY_CAP:
            add(emp, d, proj, random.choice(tasks), float(h))
            remaining -= h

rows.sort(key=lambda r: (r[1], r[0], r[2]))
df = pd.DataFrame(rows, columns=["employee", "date", "project", "task", "hours"])
df.insert(0, "entry_id", [f"TS-{i:04d}" for i in range(1, len(df) + 1)])
df["budget_hours"] = df["project"].map({p: v[0] for p, v in PROJECTS.items()})
df = df[["entry_id", "employee", "project", "task", "date", "hours", "budget_hours"]]
assert len(df) >= 200, len(df)

out = Path(__file__).parent / "data" / "timesheets.csv"
out.parent.mkdir(exist_ok=True)
df.to_csv(out, index=False)
print(f"Wrote {len(df)} rows to {out}")
print(df.groupby("project").agg(hours=("hours", "sum"), budget=("budget_hours", "first")))
