"""Project Timesheet Status Reporter - Streamlit UI (AI-59).

Numbers and RAG status: pandas (analysis.py).  Wording only: Groq LLM (ai.py).
"""
import hashlib
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

import ai
import analysis as an

SAMPLE_PATH = Path(__file__).parent / "data" / "timesheets.csv"
COLORS = {"Red": "#d62728", "Amber": "#ff9f1c", "Green": "#2ca02c", "Not Rated": "#9e9e9e"}
STATUS_SCALE = alt.Scale(domain=list(COLORS), range=list(COLORS.values()))

st.set_page_config(page_title="Project Timesheet Status Reporter", page_icon="📊", layout="wide")
st.title("📊 Project Timesheet Status Reporter")
st.caption("Upload team timesheets → effort per project, budget-overrun risk and a ready-to-send weekly status email.")

# --------------------------------------------------------------------------- sidebar
with st.sidebar:
    st.header("About this app")
    st.markdown(
        "**RAG status is calculated by code**, not by AI:\n\n"
        "- 🟢 Green: below 80% of budget\n- 🟠 Amber: 80–100%\n- 🔴 Red: above 100%\n\n"
        "A project with **0 budget hours** and hours logged is Red (unbudgeted work).\n\n"
        "The AI only writes the explanation. Any AI text that states a different status is rejected.")
    st.divider()
    st.write(f"Model: `{ai.get_model()}`")
    if ai.get_secret("GROQ_API_KEY"):
        st.success("GROQ_API_KEY found")
    else:
        st.warning("GROQ_API_KEY not found. Tables and charts work, but the AI report needs the key.")
    st.caption("Use masked employee IDs and no confidential data.")

# --------------------------------------------------------------------------- load + validate
uploaded = st.file_uploader("Upload timesheets.csv", type=["csv"],
                            help="Columns: entry_id, employee, project, task, date, hours, budget_hours")
try:
    if uploaded is not None:
        df = an.load_csv(uploaded)
        st.success(f"Loaded **{uploaded.name}** ({len(df)} entries).")
    else:
        df = an.load_csv(SAMPLE_PATH)
        st.info("No file uploaded - showing the bundled sample data (`data/timesheets.csv`, synthetic). "
                "Upload your own CSV above to replace it.")
except an.DataError as exc:
    st.error(f"❌ {exc}")
    st.stop()
except FileNotFoundError:
    st.error("❌ The bundled sample file data/timesheets.csv is missing. Please upload a CSV.")
    st.stop()

flags = an.flag_entries(df)
summary = an.project_summary(df, flags)
stats = an.portfolio_stats(df, summary, flags)
for note in an.data_quality_notes(summary, flags):
    st.warning(note)

tab_data, tab_budget, tab_flags, tab_ai = st.tabs(
    ["1 · Data preview", "2 · Budget & effort", "3 · Flagged entries", "4 · AI report & email"])

# --------------------------------------------------------------------------- tab 1: preview
with tab_data:
    c = st.columns(5)
    c[0].metric("Entries", stats["entries"])
    c[1].metric("Projects", stats["projects"])
    c[2].metric("Hours logged", f"{stats['total_hours']:g}")
    c[3].metric("Period", an.period_label(stats))
    c[4].metric("Entries on days > 12 h", stats["entries_over_12h_day"])
    st.dataframe(an.raw_columns(df), hide_index=True)

# --------------------------------------------------------------------------- tab 2: budget
with tab_budget:
    sc = stats["status_counts"]
    c = st.columns(4)
    for col, name in zip(c, an.STATUS_ORDER):
        col.metric(f"{an.STATUS_EMOJI[name]} {name}", sc[name])

    st.subheader("Budget-used table")
    table = pd.DataFrame({
        "Project": summary["project"],
        "RAG": [f"{an.STATUS_EMOJI[s]} {s}" for s in summary["status"]],
        "Hours logged": summary["total_hours"],
        "Budget hours": summary["budget_hours"],
        "Budget used": ["n/a (no budget)" if pd.isna(p) else f"{p:.2f}%" for p in summary["budget_used_pct"]],
        "Remaining hours": summary["remaining_hours"],
        "Hours last 7 days": summary["hours_last_7_days"],
        "Entries > 12 h/day": summary["entries_over_12h_day"],
        "Flagged entries": summary["flagged_entries"],
    })
    st.dataframe(table, hide_index=True)
    st.download_button("⬇️ Download budget table (CSV)", table.to_csv(index=False).encode("utf-8"),
                       file_name="project_budget_status.csv", mime="text/csv")

    st.subheader("Project effort")
    left, right = st.columns(2)
    chart_df = summary[["project", "total_hours", "budget_hours", "status", "budget_used_pct"]]
    base = alt.Chart(chart_df).encode(x=alt.X("project:N", sort=None, title=None, axis=alt.Axis(labelAngle=-30)))
    bars = base.mark_bar().encode(
        y=alt.Y("total_hours:Q", title="Hours"), color=alt.Color("status:N", scale=STATUS_SCALE, title="RAG"),
        tooltip=["project", "total_hours", "budget_hours", "status"])
    ticks = base.mark_tick(color="black", thickness=3, size=36).encode(y="budget_hours:Q")
    left.markdown("**Hours logged vs budget** (black tick = budget)")
    left.altair_chart((bars + ticks).properties(height=320, width="container"))

    rated = chart_df.dropna(subset=["budget_used_pct"])
    pct_bars = alt.Chart(rated).mark_bar().encode(
        y=alt.Y("project:N", sort="-x", title=None), x=alt.X("budget_used_pct:Q", title="Budget used (%)"),
        color=alt.Color("status:N", scale=STATUS_SCALE, legend=None),
        tooltip=["project", alt.Tooltip("budget_used_pct:Q", format=".2f")])
    rules = alt.Chart(pd.DataFrame({"x": [an.GREEN_BELOW, an.AMBER_UPTO]})).mark_rule(
        strokeDash=[4, 4]).encode(x="x:Q")
    right.markdown("**Budget used %** (dashed lines = 80% and 100%)")
    right.altair_chart((pct_bars + rules).properties(height=320, width="container"))
    if len(rated) < len(chart_df):
        right.caption("Projects without a usable budget are not shown in this chart (see table).")

    st.markdown("**Weekly effort by project**")
    weekly = an.weekly_hours(df)
    st.altair_chart(alt.Chart(weekly).mark_bar().encode(
        x=alt.X("week_start:T", title="Week starting"), y=alt.Y("hours:Q", title="Hours", stack=True),
        color=alt.Color("project:N", title="Project"),
        tooltip=["week_start:T", "project", "hours"]).properties(height=300, width="container"))

# --------------------------------------------------------------------------- tab 3: flags
with tab_flags:
    st.caption("Entries listed here are **flagged for review only**. Nothing is removed or corrected, they still "
               "count in all totals, and no judgement is made about individuals.")
    c = st.columns(3)
    c[0].metric("Flagged entries", stats["flagged_entries"])
    c[1].metric("Entries on days above 12 h", stats["entries_over_12h_day"])
    c[2].metric("Employee-days above 12 h", stats["employee_days_over_12h"])
    if flags.empty:
        st.success("No suspicious entries found.")
    else:
        st.dataframe(flags, hide_index=True)
        st.download_button("⬇️ Download flagged entries (CSV)", flags.to_csv(index=False).encode("utf-8"),
                           file_name="flagged_entries.csv", mime="text/csv")

# --------------------------------------------------------------------------- tab 4: AI
with tab_ai:
    st.write("The AI summarises the work, explains each status and drafts the email. "
             "It receives only task descriptions and the figures computed above - never employee IDs or the full CSV.")
    sig = hashlib.sha256(pd.util.hash_pandas_object(df[an.REQUIRED_COLUMNS], index=True).values.tobytes()
                         + ai.get_model().encode()).hexdigest()
    statuses = dict(zip(summary["project"], summary["status"]))

    if st.button("✨ Generate AI report", type="primary"):
        bar = st.progress(0.0, text="Starting…")
        try:
            report = ai.generate_report(df, summary, stats, progress=lambda f, m: bar.progress(f, text=m))
        except ai.LLMError as exc:
            bar.empty()
            st.error(f"❌ The AI report could not be generated: {exc}")
        except Exception as exc:  # last-resort guard so the app never shows a traceback
            bar.empty()
            st.error(f"❌ Unexpected error while generating the report ({type(exc).__name__}).")
        else:
            bar.empty()
            st.session_state.report, st.session_state.report_sig = report, sig
            st.session_state.email_text = report.email.text

    report = st.session_state.get("report")
    if report is not None and st.session_state.get("report_sig") == sig:
        st.subheader("Project status explanations")
        for r in summary.itertuples(index=False):
            t = report.projects[r.project]
            pct = "no budget set" if pd.isna(r.budget_used_pct) else f"{r.budget_used_pct:.2f}% of budget used"
            with st.expander(f"{an.STATUS_EMOJI[r.status]} {r.project} — {r.status} ({pct})", expanded=False):
                st.markdown(f"**Why {r.status}:** {t['reason'].text}")
                st.markdown(f"**Work done:** {t['summary'].text}")
                for part, label in (("reason", "RAG reason"), ("summary", "work summary")):
                    if t[part].source == "fallback":
                        st.caption(f"⚠️ {label}: template text shown. " + " ".join(t[part].notes))
        if report.email.source == "fallback":
            st.warning("The AI email was rejected or unavailable, so a template email is shown. "
                       + " ".join(report.email.notes))
        else:
            for n in report.email.notes:
                st.caption(f"ℹ️ {n}")

        st.subheader("Weekly status email")
        st.text_area("Email preview (editable before download)", key="email_text", height=420)
        problems = ai.validate_email(st.session_state.email_text, statuses)
        if problems:
            st.warning("Check the email before sending: " + "; ".join(problems))
        st.download_button("⬇️ Download email (.txt)", st.session_state.email_text.encode("utf-8"),
                           file_name="weekly_status_email.txt", mime="text/plain")
    elif report is not None:
        st.info("The data changed since the last report - click **Generate AI report** again.")
