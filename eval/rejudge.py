"""
Re-run the LLM judge on a saved results file, without regenerating answers.

Use it when a run has judge errors (unparseable replies count as FAIL), or after changing
the judge prompt. Answers and retrieval stay exactly as they were, so the comparison is fair.

    python -m eval.rejudge 20261202-161903-judged.jsonl          # only rows with judge errors
    python -m eval.rejudge 20261202-161903-judged.jsonl --all    # every row

The results file is updated in place (a .bak copy is kept), and the matching row in
eval/results/runs.csv gets the new judge metrics. Retrieval, cost and latency are untouched.
"""

import argparse
import csv
import json
import shutil
from pathlib import Path

from api.retrieval import Retrieved
from common.db import close_pool, get_pool
from eval.judge import judge
from eval.run_eval import CSV_FIELDS, RESULTS_DIR, RUNS_CSV, print_summary, summarize

JUDGE_KEYS = ["answer_pass", "relevance", "groundedness", "citations", "correct_decline",
              "recent_pass", "judge_errors"]


def load_chunks(ids: list[str]) -> list[Retrieved]:
    """Fetch the chunks the answer was generated from, in the original order."""
    with get_pool().connection() as conn:
        rows = conn.execute(
            "select id, page_path, heading_path, url, content from chunks where id = any(%s)",
            (ids,)).fetchall()
    by_id = {r[0]: Retrieved(*r, similarity=0.0) for r in rows}
    missing = [i for i in ids if i not in by_id]
    if missing:
        print(f"  note: {len(missing)} chunk(s) no longer in the database: {missing[:3]}")
    return [by_id[i] for i in ids if i in by_id]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("results_file", help="file name in eval/results/ (or a full path)")
    ap.add_argument("--all", action="store_true", help="re-judge every row, not just errors")
    args = ap.parse_args()

    path = Path(args.results_file)
    if not path.exists():
        path = RESULTS_DIR / args.results_file
    rows = [json.loads(l) for l in path.read_text().splitlines() if l.strip()]
    if not rows or "judge" not in rows[0]:
        raise SystemExit("This results file has no judge scores (it wasn't run with --judge).")

    todo = [r for r in rows if args.all or "error" in r["judge"]]
    print(f"re-judging {len(todo)} of {len(rows)} rows...")
    try:
        for r in todo:
            chunks = load_chunks([x["id"] for x in r["result"]["retrieved"]])
            r["judge"] = judge(r["question"], r["result"]["answer"], chunks, bool(r["expected_pages"]))
            status = "error" if "error" in r["judge"] else ("PASS" if r["judge"]["pass"] else "FAIL")
            print(f"  {r['id']:>6}  {status}")
    finally:
        close_pool()

    shutil.copy(path, path.with_suffix(".jsonl.bak"))
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    m = summarize(rows)
    print_summary(m)

    if RUNS_CSV.exists():
        with RUNS_CSV.open() as f:
            runs = list(csv.DictReader(f))
        hit = [run for run in runs if run.get("results_file") == path.name]
        for run in hit:
            run.update({k: m.get(k, "") for k in JUDGE_KEYS})
        with RUNS_CSV.open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction="ignore")
            w.writeheader()
            w.writerows(runs)
        print(f"\nupdated {len(hit)} row(s) in {RUNS_CSV}" if hit else
              f"\nno row in {RUNS_CSV} points to {path.name}; only the results file was updated")


if __name__ == "__main__":
    main()
