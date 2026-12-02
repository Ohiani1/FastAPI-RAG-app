"""
Pick an "I don't know" threshold from a saved eval run.

For each candidate threshold, shows how many answerable questions would be wrongly blocked
and how many unanswerable ones would be caught before calling the LLM.

    python -m eval.calibrate_threshold 20261202-163204-judged.jsonl            # cosine similarity
    python -m eval.calibrate_threshold <file> --signal rerank                   # reranker score

`--signal rerank` needs a run made with a reranker after this version (older results files
don't store reranker scores). Put the chosen value in .env as MIN_SIMILARITY or MIN_RERANK_SCORE.
"""

import argparse
import json
from pathlib import Path

from eval.run_eval import RESULTS_DIR


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("results_file")
    ap.add_argument("--signal", choices=["cosine", "rerank"], default="cosine")
    args = ap.parse_args()

    path = Path(args.results_file)
    if not path.exists():
        path = RESULTS_DIR / args.results_file
    rows = [json.loads(l) for l in path.read_text().splitlines() if l.strip()]
    if "result" not in rows[0]:
        raise SystemExit("Use a results file made with --answer or --judge.")

    def signal(r):
        ret = r["result"]["retrieved"]
        if not ret:
            return 0.0
        if args.signal == "cosine":
            return max(x["similarity"] for x in ret)
        if "score" not in ret[0]:
            raise SystemExit("This file has no reranker scores. Re-run the eval with --reranker.")
        return ret[0]["score"]

    ans = sorted(signal(r) for r in rows if r["expected_pages"])
    unans = sorted(signal(r) for r in rows if not r["expected_pages"])
    print(f"{args.signal}: answerable min {ans[0]:.3f}, median {ans[len(ans)//2]:.3f} | "
          f"unanswerable min {unans[0]:.3f}, max {unans[-1]:.3f}\n")
    print("threshold  blocks answerable  catches unanswerable")
    lo, hi = min(ans[0], unans[0]), max(unans[-1], ans[len(ans) // 2])
    steps = 12
    for i in range(steps + 1):
        t = lo + (hi - lo) * i / steps
        b = sum(x < t for x in ans)
        c = sum(x < t for x in unans)
        print(f"  {t:.3f}      {b:>2}/{len(ans)}              {c:>2}/{len(unans)}")
    print("\nA good threshold blocks ~0 answerable questions. Blocking a real question is worse "
          "than letting the LLM decline an unanswerable one.")


if __name__ == "__main__":
    main()
