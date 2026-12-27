import api.rag as rag
from api.retrieval import Retrieved


def chunk(i, sim=0.5, score=0.0):
    return Retrieved(id=f"p{i}.md#a", page_path=f"p{i}.md", heading_path=f"Page {i} > Sec",
                     url=f"https://x/p{i}/#a", content=f"content {i}", similarity=sim, score=score)


def test_citations_only_for_existing_sources():
    chunks = [chunk(1), chunk(2)]
    cites = rag.extract_citations("A [1]. B [2][2]. C [7].", chunks)
    assert [c.number for c in cites] == [1, 2]
    assert cites[1].page_path == "p2.md"


def test_not_found_detection():
    assert not rag.is_found("I couldn't find this in the docs.")
    assert rag.is_found("Use a default value [1].")


def test_follow_up_retrieval_includes_previous_question():
    history = [{"role": "user", "content": "How do dependencies work?"},
               {"role": "assistant", "content": "..."}]
    assert rag.retrieval_query("and for routers?", history) == \
        "How do dependencies work?\nand for routers?"
    assert rag.retrieval_query("plain question", []) == "plain question"


def test_threshold_gate(monkeypatch):
    monkeypatch.setattr(rag, "MIN_SIMILARITY", 0.3)
    monkeypatch.setattr(rag, "MIN_RERANK_SCORE", 0.2)
    assert rag.below_threshold([], "none")
    assert rag.below_threshold([chunk(1, sim=0.1), chunk(2, sim=0.25)], "none")
    assert not rag.below_threshold([chunk(1, sim=0.1), chunk(2, sim=0.4)], "none")
    # The rerank gate only applies when a reranker is on.
    assert rag.below_threshold([chunk(1, sim=0.5, score=0.1)], "cohere")
    assert not rag.below_threshold([chunk(1, sim=0.5, score=0.1)], "none")


def test_excerpts_only_on_latest_question():
    history = [{"role": "user", "content": "q1"}, {"role": "assistant", "content": "a1"}]
    msgs = rag.build_messages("q2", [chunk(1)], history)
    assert msgs[:2] == history
    assert "[1] Page 1 > Sec" in msgs[-1]["content"] and msgs[-1]["content"].endswith("Question: q2")


def test_cost(monkeypatch):
    monkeypatch.setattr(rag, "LLM_PRICE_IN_PER_M", 1.0)
    monkeypatch.setattr(rag, "LLM_PRICE_OUT_PER_M", 5.0)
    monkeypatch.setattr(rag, "EMBED_PRICE_PER_M", 0.02)
    monkeypatch.setattr(rag, "RERANK_PRICE_PER_SEARCH", 0.002)
    usage = {"input_tokens": 1_000_000, "output_tokens": 100_000, "embedding_tokens": 1_000_000}
    assert abs(rag.cost_usd(usage, "none") - 1.52) < 1e-9
    assert abs(rag.cost_usd(usage, "cohere") - 1.522) < 1e-9
