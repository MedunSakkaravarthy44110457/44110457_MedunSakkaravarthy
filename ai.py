"""ai.py - Groq calls, prompt building, and the guard that enforces the critical AI rule.

CRITICAL RULE: the RAG status is computed in analysis.py. The AI only explains it, and any AI
text that states a different status is rejected (see find_status_conflicts) and replaced by a
template-based fallback so the UI never shows a wrong status.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import pandas as pd
from dotenv import load_dotenv

import analysis as an

load_dotenv()  # reads .env for local runs; harmless when there is no .env file

PROMPT_DIR = Path(__file__).parent / "prompts"
DEFAULT_MODEL = "llama-3.3-70b-versatile"
MAX_TASKS_IN_PROMPT = 25     # only the most frequent distinct tasks are sent, never the whole CSV
MAX_TASK_CHARS = 140


class LLMError(Exception):
    """A readable error for the UI. fatal=True means retrying other items is pointless."""

    def __init__(self, message: str, fatal: bool = False):
        super().__init__(message)
        self.fatal = fatal


# --------------------------------------------------------------------------- config
def get_secret(name: str, default: str | None = None) -> str | None:
    """st.secrets first (Streamlit Cloud / secrets.toml), then environment / .env."""
    try:
        import streamlit as st
        if name in st.secrets:
            return str(st.secrets[name])
    except Exception:  # no secrets file, or not running under Streamlit
        pass
    return os.getenv(name, default)


def get_model() -> str:
    return get_secret("GROQ_MODEL", DEFAULT_MODEL) or DEFAULT_MODEL


def call_groq(system: str, user: str, *, temperature: float = 0.3, max_tokens: int = 600) -> str:
    """The ONLY place the LLM is called. Maps every failure to a clear LLMError."""
    key = get_secret("GROQ_API_KEY")
    if not key:
        raise LLMError("GROQ_API_KEY was not found. Add it to Streamlit Secrets, "
                       ".streamlit/secrets.toml or a .env file.", fatal=True)
    import groq
    client = groq.Groq(api_key=key, timeout=30.0, max_retries=2)
    try:
        resp = client.chat.completions.create(
            model=get_model(), temperature=temperature, max_tokens=max_tokens,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        )
    except groq.AuthenticationError:
        raise LLMError("Groq rejected the API key (401). Check GROQ_API_KEY.", fatal=True)
    except groq.PermissionDeniedError:
        raise LLMError("Groq denied access for this key or model (403).", fatal=True)
    except groq.NotFoundError:
        raise LLMError(f"Model '{get_model()}' was not found on Groq. Set GROQ_MODEL to a current model.", fatal=True)
    except groq.RateLimitError:
        raise LLMError("Groq rate limit reached (429). Wait a minute and try again.")
    except groq.APITimeoutError:
        raise LLMError("The Groq request timed out. Try again.")
    except groq.APIConnectionError:
        raise LLMError("Could not reach the Groq API. Check the internet connection.")
    except groq.APIStatusError as exc:
        raise LLMError(f"Groq returned an error (HTTP {exc.status_code}).")
    except Exception as exc:  # never let an unexpected SDK error crash the UI
        raise LLMError(f"Unexpected error while calling Groq: {type(exc).__name__}.")
    text = (resp.choices[0].message.content or "").strip() if resp.choices else ""
    if not text:
        raise LLMError("Groq returned an empty response.")
    return text


# --------------------------------------------------------------------------- prompts
def load_prompt(name: str) -> str:
    return (PROMPT_DIR / name).read_text(encoding="utf-8")


def fill(template: str, **values) -> str:
    for key, val in values.items():
        template = template.replace("{{" + key + "}}", str(val))
    return template


def _h(x) -> str:
    return "not set" if pd.isna(x) else f"{x:g}"


def project_task_lines(df: pd.DataFrame, project: str) -> str:
    """Distinct task descriptions for one project with counts - the only data the summary prompt gets."""
    tasks = df.loc[df["_project"] == project, "task"].str.strip()
    tasks = tasks[tasks != ""]
    if tasks.empty:
        return ""
    stats = (tasks.groupby(tasks.str.lower()).agg(["first", "size"])
             .sort_values("size", ascending=False, kind="stable"))
    lines = [f"- {t[:MAX_TASK_CHARS]} (x{n})" for t, n in stats.head(MAX_TASKS_IN_PROMPT).itertuples(index=False)]
    if len(stats) > MAX_TASKS_IN_PROMPT:
        lines.append(f"- (+{len(stats) - MAX_TASKS_IN_PROMPT} less frequent tasks not listed)")
    return "\n".join(lines)


def build_summary_prompt(df: pd.DataFrame, project: str) -> str:
    return fill(load_prompt("work_summary.txt"), project=project, tasks=project_task_lines(df, project))


def reason_context(row) -> str:
    """Facts (computed in code) handed to the model so it never has to do arithmetic."""
    total, budget, pct = row.total_hours, row.budget_hours, row.budget_used_pct
    if pd.isna(budget):
        facts = "Budget hours are missing or invalid in the data, so the project cannot be rated."
    elif budget == 0 and total > 0:
        facts = ("Budget is 0 hours, so budget used (%) cannot be calculated. All logged hours are "
                 "unbudgeted effort; the rules treat this as Red.")
    elif budget == 0:
        facts = "Budget is 0 hours and no hours were logged."
    elif total > budget:
        facts = f"The project is {total - budget:g} hours over budget."
    else:
        facts = f"{budget - total:g} budgeted hours remain."
    if row.budget_inconsistent:
        facts += " The file lists more than one budget value for this project; the largest was used."
    return facts


def build_reason_prompt(row, template: str = "rag_reason.txt") -> str:
    pct = "n/a (no budget set)" if pd.isna(row.budget_used_pct) else f"{row.budget_used_pct:.2f}%"
    rem = "n/a" if pd.isna(row.remaining_hours) else f"{row.remaining_hours:g}"
    return fill(load_prompt(template), project=row.project, budget_hours=_h(row.budget_hours),
                total_hours=f"{row.total_hours:g}", budget_used_pct=pct, remaining_hours=rem,
                status=row.status, context=reason_context(row))


def project_fact_lines(summary: pd.DataFrame, texts: dict) -> str:
    lines = []
    for r in summary.itertuples(index=False):
        pct = "n/a (no budget)" if pd.isna(r.budget_used_pct) else f"{r.budget_used_pct:.1f}%"
        lines.append(
            f"- {r.project} | Status: {r.status} | Hours logged: {r.total_hours:g} of {_h(r.budget_hours)} budgeted | "
            f"Budget used: {pct} | Hours in last 7 days: {r.hours_last_7_days:g}\n"
            f"  Why: {texts[r.project]['reason'].text}\n"
            f"  Work done: {texts[r.project]['summary'].text}")
    return "\n".join(lines)


def build_email_prompt(summary: pd.DataFrame, stats: dict, texts: dict) -> str:
    c = stats["status_counts"]
    return fill(load_prompt("status_email.txt"), period=an.period_label(stats), n_projects=stats["projects"],
                total_hours=f"{stats['total_hours']:g}", n_red=c["Red"], n_amber=c["Amber"], n_green=c["Green"],
                n_not_rated=c["Not Rated"], n_flagged=stats["flagged_entries"],
                projects=project_fact_lines(summary, texts))


# --------------------------------------------------------------------------- the AI rule guard
_STATUS_RE = re.compile(r"\b(red|amber|green)\b", re.I)


def find_status_conflicts(text: str, statuses: dict[str, str]) -> list[str]:
    """Return a problem for every line that states a status different from the computed one.

    A line that names project(s) may only use those projects' statuses. A line that names no
    project may only use statuses that exist in the portfolio. Project names that themselves
    contain a colour word (e.g. 'Green Energy Portal') are ignored while scanning.
    """
    names = sorted(statuses, key=len, reverse=True)
    portfolio = {s.lower() for s in statuses.values()}
    problems = []
    for line in text.splitlines():
        scan = line
        for n in names:
            scan = re.sub(re.escape(n), " ", scan, flags=re.I)
        found = {m.lower() for m in _STATUS_RE.findall(scan)}
        if not found:
            continue
        mentioned = [p for p in names if p.lower() in line.lower()]
        allowed = {statuses[p].lower() for p in mentioned} if mentioned else portfolio
        bad = found - allowed
        if bad:
            problems.append(f"states status '{', '.join(sorted(bad))}' that differs from the computed status: "
                            f"\"{line.strip()[:100]}\"")
    return problems


def validate_text(text: str, statuses: dict[str, str], max_chars: int = 900) -> list[str]:
    problems = []
    if not text.strip():
        problems.append("empty text")
    if len(text) > max_chars:
        problems.append("text is too long")
    return problems + find_status_conflicts(text, statuses)


def validate_email(text: str, statuses: dict[str, str]) -> list[str]:
    problems = []
    if not re.match(r"\s*subject:\s*\S", text, re.I):
        problems.append("email must start with a 'Subject:' line")
    absent = [p for p in statuses if p.lower() not in text.lower()]
    if absent:
        problems.append("email does not mention: " + ", ".join(absent))
    return problems + find_status_conflicts(text, statuses)


# --------------------------------------------------------------------------- generation
@dataclass
class TextResult:
    text: str
    source: str                      # "ai" | "fallback"
    notes: list[str] = field(default_factory=list)


@dataclass
class Report:
    projects: dict                   # project -> {"summary": TextResult, "reason": TextResult}
    email: TextResult


def generate_text(user_prompt: str, validator: Callable[[str], list[str]], fallback: str,
                  *, max_retries: int = 1, max_tokens: int = 600) -> TextResult:
    """Call the LLM, validate, retry once with feedback, else fall back to a template."""
    system = load_prompt("system.txt")
    notes: list[str] = []
    prompt = user_prompt
    for attempt in range(max_retries + 1):
        try:
            text = call_groq(system, prompt, max_tokens=max_tokens)
        except LLMError as exc:
            if exc.fatal:
                raise
            notes.append(str(exc))
            break
        problems = validator(text)
        if not problems:
            return TextResult(text, "ai", notes)
        notes.append(f"AI text rejected (attempt {attempt + 1}): " + "; ".join(problems))
        prompt = (user_prompt + "\n\nYour previous reply was REJECTED because: " + "; ".join(problems) +
                  ". Rewrite it and fix this. Keep every status exactly as given.")
    return TextResult(fallback, "fallback", notes + ["A template-based text is shown instead."])


def fallback_summary(df: pd.DataFrame, project: str) -> str:
    lines = project_task_lines(df, project)
    if not lines:
        return "No task descriptions were logged for this project."
    top = [re.sub(r" \(x\d+\)$", "", l[2:]) for l in lines.splitlines() if not l.startswith("- (+")][:4]
    return "Main tasks logged: " + "; ".join(top) + "."


def fallback_reason(row) -> str:
    if pd.isna(row.budget_used_pct):
        return f"Status: {row.status}. {reason_context(row)}"
    return (f"Status: {row.status}. {row.total_hours:g} of {row.budget_hours:g} budgeted hours are used "
            f"({row.budget_used_pct:.2f}%). {reason_context(row)}")


def fallback_email(summary: pd.DataFrame, stats: dict) -> str:
    c, period = stats["status_counts"], an.period_label(stats)
    lines = [f"Subject: Weekly project status ({period}) - {c['Red']} Red project(s)", "",
             "Hello team,", "",
             f"Here is the weekly status for {stats['projects']} projects ({stats['total_hours']:g} hours logged "
             f"in the period {period}). Red: {c['Red']}, Amber: {c['Amber']}, Green: {c['Green']}, "
             f"Not rated: {c['Not Rated']}.", ""]
    for r in summary.itertuples(index=False):
        pct = "no budget set" if pd.isna(r.budget_used_pct) else f"{r.budget_used_pct:.1f}% of budget used"
        lines.append(f"- {r.project} - {r.status} - {pct} ({r.total_hours:g} of {_h(r.budget_hours)} h)")
    risky = summary[summary["status"].isin(["Red", "Amber"])]
    if len(risky):
        lines += ["", "Risks and actions: " + "; ".join(f"{r.project} ({r.status})" for r in risky.itertuples())
                  + " need budget review with the project owners."]
    if stats["flagged_entries"]:
        lines.append(f"{stats['flagged_entries']} timesheet entries are flagged and are being reviewed with the teams.")
    lines += ["", "Regards,", "[Your Name]", "Project Management Office"]
    return "\n".join(lines)


def generate_report(df: pd.DataFrame, summary: pd.DataFrame, stats: dict,
                    progress: Callable[[float, str], None] | None = None) -> Report:
    """Generate per-project summary + RAG reason, then the stakeholder email."""
    statuses = dict(zip(summary["project"], summary["status"]))
    total_steps, step = 2 * len(summary) + 1, 0

    def tick(msg: str):
        nonlocal step
        if progress:
            progress(min(step / total_steps, 1.0), msg)
        step += 1

    texts: dict = {}
    for row in summary.itertuples(index=False):
        own = {row.project: row.status}
        tick(f"Summarising work on {row.project}")
        if project_task_lines(df, row.project):
            work = generate_text(build_summary_prompt(df, row.project), lambda t, o=own: validate_text(t, o),
                                 fallback_summary(df, row.project))
        else:
            work = TextResult(fallback_summary(df, row.project), "fallback", ["No tasks to summarise."])
        tick(f"Explaining {row.status} status of {row.project}")
        reason = generate_text(build_reason_prompt(row), lambda t, o=own: validate_text(t, o, 500),
                               fallback_reason(row), max_tokens=250)
        texts[row.project] = {"summary": work, "reason": reason}

    tick("Drafting the weekly status email")
    email = generate_text(build_email_prompt(summary, stats, texts), lambda t: validate_email(t, statuses),
                          fallback_email(summary, stats), max_tokens=900)
    if progress:
        progress(1.0, "Done")
    return Report(texts, email)
