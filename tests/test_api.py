import json

import pytest
from fastapi.testclient import TestClient

import api.main as main
from api.rag import Answer, Citation


def fake_stream(question, history):
    yield "sources", {"sources": [{"number": 1, "url": "https://x/#a"}]}
    yield "token", {"text": "Hello "}
    yield "token", {"text": "[1]"}
    yield "done", {"answer": Answer("Hello [1]", [Citation(1, "H", "https://x/#a", "p.md")], True,
                                    [], {}, {"total": 5})}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main, "apply_schema", lambda: None)
    monkeypatch.setattr(main, "close_pool", lambda: None)
    monkeypatch.setattr(main, "stream_answer", fake_stream)
    monkeypatch.setattr(main, "log_query", lambda *a, **k: "11111111-1111-1111-1111-111111111111")
    monkeypatch.setattr(main, "save_feedback", lambda qid, r, c: qid.startswith("1111"))
    monkeypatch.setattr(main, "usage_stats", lambda days: {"days": days, "queries": 0})
    monkeypatch.setattr(main, "ADMIN_TOKEN", "test-admin")
    main._hits.clear()
    with TestClient(main.app) as c:
        yield c


def parse_sse(text):
    events = []
    for frame in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in frame.splitlines())
        events.append((lines["event"], json.loads(lines["data"])))
    return events


@pytest.mark.parametrize("prefix", ["", "/api"])
def test_stream_event_order_and_payload(client, prefix):
    r = client.post(f"{prefix}/ask/stream", json={"question": "hi"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(r.text)
    assert [e for e, _ in events] == ["sources", "token", "token", "done"]
    done = events[-1][1]
    assert done["query_id"].startswith("1111") and done["cited"] == [1] and done["found"]


def test_validation(client):
    assert client.post("/ask/stream", json={"question": ""}).status_code == 422
    assert client.post("/feedback", json={"query_id": "1111", "rating": 5}).status_code == 422


def test_feedback(client):
    assert client.post("/api/feedback", json={"query_id": "1111-x", "rating": -1,
                                              "comment": "wrong page"}).json() == {"status": "saved"}
    assert client.post("/api/feedback", json={"query_id": "nope", "rating": 1}).status_code == 404


def test_rate_limit_per_ip(client, monkeypatch):
    monkeypatch.setattr(main, "RATE_LIMIT_PER_10MIN", 2)
    h = {"x-forwarded-for": "9.9.9.9"}
    codes = [client.post("/ask/stream", json={"question": "q"}, headers=h).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    assert client.post("/ask/stream", json={"question": "q"},
                       headers={"x-forwarded-for": "8.8.8.8"}).status_code == 200


def test_cloudfront_viewer_address_beats_spoofed_forwarded_for(client, monkeypatch):
    monkeypatch.setattr(main, "RATE_LIMIT_PER_10MIN", 1)
    viewer = {"cloudfront-viewer-address": "203.0.113.7:51000"}
    assert client.post("/ask/stream", json={"question": "q"},
                       headers={**viewer, "x-forwarded-for": "1.1.1.1"}).status_code == 200
    # Same viewer with a different forged X-Forwarded-For is still the same visitor.
    assert client.post("/ask/stream", json={"question": "q"},
                       headers={**viewer, "x-forwarded-for": "2.2.2.2"}).status_code == 429


def test_admin_requires_token(client):
    assert client.get("/api/admin/stats").status_code == 404
    assert client.get("/api/admin/stats", headers={"X-Admin-Token": "wrong"}).status_code == 404
    r = client.get("/api/admin/stats?days=30", headers={"X-Admin-Token": "test-admin"})
    assert r.status_code == 200 and r.json()["days"] == 30


def test_health(client):
    assert client.get("/api/health").json() == {"status": "ok"}
