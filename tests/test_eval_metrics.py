from types import SimpleNamespace

from eval.run_eval import check_gates, pct, summarize


def row(expected, rank, judge=None):
    r = {"expected_pages": expected, "hit_rank": rank, "tags": []}
    if judge is not None:
        r["judge"] = judge
    return r


def test_hit_rates_and_mrr():
    rows = [row(["a.md"], 1), row(["b.md"], 4), row(["c.md"], None), row([], None)]
    m = summarize(rows)
    assert m["n_answerable"] == 3 and m["n_unanswerable"] == 1
    assert m["hit@1"] == 1 / 3 and m["hit@5"] == 2 / 3 and m["hit@10"] == 2 / 3
    assert abs(m["mrr"] - (1 + 0.25) / 3) < 1e-9


def test_judge_errors_counted():
    rows = [row(["a.md"], 1, {"relevance": 5, "groundedness": 5, "citations": 5, "pass": True}),
            row(["b.md"], 2, {"error": "unparseable judge output", "pass": False}),
            row([], None, {"declined": True, "hallucinated": False, "pass": True})]
    rows[0]["result"] = rows[1]["result"] = rows[2]["result"] = {
        "found": True, "latency_ms": {"total": 100}, "usage": {
            "input_tokens": 10, "output_tokens": 5, "embedding_tokens": 1}}
    m = summarize(rows)
    assert m["judge_errors"] == 1 and m["answer_pass"] == 0.5 and m["correct_decline"] == 1.0


def test_percentile():
    assert pct([1, 2, 3, 4, 5], 50) == 3
    assert pct([], 95) is None


def test_gates():
    m = {"hit@5": 0.7, "mrr": 0.6, "answer_pass": None}
    args = SimpleNamespace(min_hit5=0.75, min_mrr=0.5, min_pass=0.6)
    failures = check_gates(m, args)
    assert len(failures) == 1 and failures[0].startswith("hit@5")
