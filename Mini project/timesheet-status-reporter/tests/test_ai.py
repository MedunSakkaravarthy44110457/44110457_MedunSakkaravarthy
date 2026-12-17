"""AI-rule, prompt-safety and error-handling tests. No real Groq call is made (call_groq is mocked)."""
from pathlib import Path

import pytest

import ai
import analysis as an

SAMPLE = Path(__file__).resolve().parents[1] / "data" / "timesheets.csv"
STAT = {"Helios Mobile App": "Red", "Orion Data Platform": "Amber", "Apollo CRM Revamp": "Green"}


@pytest.fixture(scope="module")
def data():
    df = an.load_csv(SAMPLE)
    flags = an.flag_entries(df)
    s = an.project_summary(df, flags)
    return df, s, an.portfolio_stats(df, s, flags)


def test_reject_wrong_status_in_reason():
    """Input: AI says 'Green' for a project computed as Red | Expected: rejected (conflict reported)"""
    bad = ai.validate_text("Status: Green. Helios is comfortably within budget.", {"Helios Mobile App": "Red"})
    assert bad and "green" in bad[0]


def test_accept_correct_status_in_reason():
    """Input: AI text that states the computed status (Red) | Expected: accepted (no problems)"""
    assert ai.validate_text("Status: Red. 118.00% of budget used; review scope.", {"Helios Mobile App": "Red"}) == []


def test_reject_extra_status_even_when_comparing():
    """Input: AI says 'Red, not Amber' for a Red project | Expected: rejected because Amber is a different status"""
    assert ai.validate_text("Status: Red, not Amber.", {"Helios Mobile App": "Red"})


def test_email_rejects_conflicting_project_status():
    """Input: email bullet says 'Orion Data Platform - Green' but computed status is Amber | Expected: rejected"""
    email = ("Subject: Weekly status\n- Helios Mobile App - Red - 118%\n- Orion Data Platform - Green - 88%\n"
             "- Apollo CRM Revamp - Green - 60%")
    problems = ai.validate_email(email, STAT)
    assert any("green" in p for p in problems)


def test_email_accepts_correct_statuses_and_requires_subject():
    """Input: correct email, then the same email without Subject | Expected: accepted, then rejected"""
    good = ("Subject: Weekly status\n- Helios Mobile App - Red - 118%\n- Orion Data Platform - Amber - 88%\n"
            "- Apollo CRM Revamp - Green - 60%")
    assert ai.validate_email(good, STAT) == []
    assert any("Subject" in p for p in ai.validate_email(good.split("\n", 1)[1], STAT))


def test_project_name_containing_colour_word():
    """Input: project called 'Green Energy Portal' (Red) with correct text | Expected: not a false conflict"""
    assert ai.validate_text("Green Energy Portal: Status: Red.", {"Green Energy Portal": "Red"}) == []


def test_prompts_have_no_employee_ids_or_full_csv(data):
    """Input: build all three prompts for the sample data | Expected: no employee IDs / entry IDs, small size"""
    df, s, stats = data
    texts = {r.project: {"summary": ai.TextResult("Work summary.", "ai"), "reason": ai.TextResult("Status ok.", "ai")}
             for r in s.itertuples()}
    prompts = [ai.build_summary_prompt(df, "Helios Mobile App"), ai.build_reason_prompt(next(s.itertuples(index=False))),
               ai.build_email_prompt(s, stats, texts)]
    for p in prompts:
        assert "EMP-" not in p and "TS-0" not in p and len(p) < 6000


def test_missing_api_key_is_clear_error(monkeypatch):
    """Input: no GROQ_API_KEY configured | Expected: LLMError (fatal) with a clear message"""
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(ai, "get_secret", lambda name, default=None: default)
    with pytest.raises(ai.LLMError, match="GROQ_API_KEY") as e:
        ai.call_groq("sys", "user")
    assert e.value.fatal


def test_wrong_ai_output_falls_back_to_template(monkeypatch, data):
    """Input: mocked AI keeps answering with the wrong status | Expected: retried once, then template shown"""
    calls = []
    monkeypatch.setattr(ai, "call_groq", lambda *a, **k: calls.append(1) or "Status: Green. All fine.")
    _, s, _ = data
    row = next(s.itertuples(index=False))  # Zephyr, Red
    res = ai.generate_text(ai.build_reason_prompt(row), lambda t: ai.validate_text(t, {row.project: row.status}),
                           ai.fallback_reason(row))
    assert len(calls) == 2 and res.source == "fallback" and "Status: Red." in res.text


def test_ai_retry_succeeds_when_second_answer_is_valid(monkeypatch, data):
    """Input: mocked AI is wrong first, correct second | Expected: second answer accepted (source = ai)"""
    answers = iter(["Status: Amber. Wrong.", "Status: Red. 18 unbudgeted hours need approval."])
    monkeypatch.setattr(ai, "call_groq", lambda *a, **k: next(answers))
    _, s, _ = data
    row = next(s.itertuples(index=False))
    res = ai.generate_text(ai.build_reason_prompt(row), lambda t: ai.validate_text(t, {row.project: row.status}),
                           ai.fallback_reason(row))
    assert res.source == "ai" and res.text.startswith("Status: Red")


def test_api_error_uses_fallback_not_crash(monkeypatch, data):
    """Input: mocked Groq rate-limit error (non-fatal) | Expected: template text + readable note, no exception"""
    def boom(*a, **k):
        raise ai.LLMError("Groq rate limit reached (429). Wait a minute and try again.")
    monkeypatch.setattr(ai, "call_groq", boom)
    _, s, _ = data
    row = next(s.itertuples(index=False))
    res = ai.generate_text("p", lambda t: [], ai.fallback_reason(row))
    assert res.source == "fallback" and "429" in res.notes[0]


def test_full_report_with_mocked_llm_keeps_computed_statuses(monkeypatch, data):
    """Input: mocked AI that obeys the rules, full report | Expected: every project text + email validated, statuses intact"""
    df, s, stats = data
    st_map = dict(zip(s["project"], s["status"]))

    def fake(system, user, **k):
        if user.startswith("Draft the weekly"):
            return "Subject: Weekly status\n" + "\n".join(f"- {p} - {st} - on track" for p, st in st_map.items())
        if "FINAL STATUS (computed): " in user:
            status = user.split("FINAL STATUS (computed): ")[1].split("\n")[0]
            return f"Status: {status}. Explained."
        return "The team worked on delivery tasks."
    monkeypatch.setattr(ai, "call_groq", fake)
    rep = ai.generate_report(df, s, stats)
    assert rep.email.source == "ai" and all(v["reason"].source == "ai" for v in rep.projects.values())
    assert ai.validate_email(rep.email.text, st_map) == []


def test_app_runs_end_to_end_on_sample(monkeypatch):
    """Input: Streamlit app on bundled sample, click 'Generate AI report' with mocked AI | Expected: no exception, email shown"""
    from streamlit.testing.v1 import AppTest
    monkeypatch.setattr(ai, "get_secret", lambda name, default=None: "test-key" if name == "GROQ_API_KEY" else default)

    def fake(system, user, **k):
        if user.startswith("Draft the weekly"):
            return "Subject: Weekly status\nHelios Mobile App, Orion Data Platform and the rest are reviewed."
        return "Neutral text."
    monkeypatch.setattr(ai, "call_groq", fake)
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=60).run()
    assert not app.exception
    app.button[0].click().run()
    assert not app.exception and "email_text" in app.session_state
