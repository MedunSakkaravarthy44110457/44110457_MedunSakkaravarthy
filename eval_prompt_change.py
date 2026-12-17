"""Before/after check for the ONE prompt change (RAG-reason prompt, v1 -> v2) using the real Groq model.

    python eval_prompt_change.py            # 5 runs per project per prompt version
    python eval_prompt_change.py --runs 10

What is measured (all by code, no human judgement):
  * conflict-free : the text states no status other than the computed one (the critical AI rule)
  * format-ok     : the text begins with "Status: <computed status>."
Results are written to prompt-eval-results.md - paste the honest numbers into the README.
"""
import argparse
import time
from datetime import date
from pathlib import Path

import ai
import analysis as an

ROOT = Path(__file__).parent
VERSIONS = {"v1 (before)": "archive/rag_reason_v1.txt", "v2 (after)": "rag_reason.txt"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()

    df = an.load_csv(ROOT / "data" / "timesheets.csv")
    summary = an.project_summary(df)
    system = ai.load_prompt("system.txt")
    table, errors = [], 0
    for label, template in VERSIONS.items():
        n = clean = fmt = 0
        for row in summary.itertuples(index=False):
            for _ in range(args.runs):
                try:
                    text = ai.call_groq(system, ai.build_reason_prompt(row, template), max_tokens=250)
                except ai.LLMError as exc:
                    errors += 1
                    print(f"[{label}] {row.project}: {exc}")
                    if exc.fatal:
                        raise SystemExit(f"Stopping: {exc}")
                    continue
                n += 1
                clean += not ai.find_status_conflicts(text, {row.project: row.status})
                fmt += text.lstrip().startswith(f"Status: {row.status}.")
                time.sleep(1.0)  # stay inside free-tier rate limits
        table.append((label, n, clean, fmt))
        print(f"{label}: {n} answers, conflict-free {clean}, format-ok {fmt}")

    lines = ["# Prompt change evaluation (live Groq model)", "",
             f"Run date: {date.today():%d %b %Y} · model `{ai.get_model()}` · {len(summary)} projects × {args.runs} runs per version", "",
             "| Prompt version | Answers | Conflict-free | Format-ok |", "|---|---|---|---|"]
    for label, n, clean, fmt in table:
        pct = lambda x: f"{x}/{n} ({x / n:.0%})" if n else "n/a"
        lines.append(f"| {label} | {n} | {pct(clean)} | {pct(fmt)} |")
    lines += ["", f"API errors during the run: {errors}", "",
              "Conclusion (write honestly after reading the table): _helped / no change / made it worse_"]
    (ROOT / "prompt-eval-results.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("Wrote prompt-eval-results.md")


if __name__ == "__main__":
    main()
