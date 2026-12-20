import pytest
from fastapi.testclient import TestClient

from qgen.api import create_app
from qgen.schemas import Decision
from qgen.store import Store
from tests.test_store import record, write_batch

APPROVE = {
    "action": "approve",
    "reason": "ok",
    "key_correct": True,
    "ambiguous": False,
    "true_difficulty": "easy",
    "explanation_score": 4,
}


@pytest.fixture
def client(tmp_path):
    store = Store(tmp_path / "qgen.db")
    batch = tmp_path / "batch.jsonl"
    write_batch(
        batch, [record("q-pass", Decision.AUTO_PASS), record("q-review", Decision.NEEDS_REVIEW)]
    )
    store.load_batch(batch)
    return TestClient(create_app(store), base_url="http://127.0.0.1:8000")


def test_health(client):
    assert client.get("/api/health").json() == {"status": "ok"}


def test_list_is_risk_ordered_and_filterable(client):
    body = client.get("/api/questions").json()
    assert [q["id"] for q in body["items"]] == ["q-review", "q-pass"]
    assert body["total"] == 2
    only = client.get("/api/questions", params={"decision": "auto_pass"}).json()
    assert [q["id"] for q in only["items"]] == ["q-pass"]


def test_bad_query_values_are_rejected(client):
    assert client.get("/api/questions", params={"decision": "maybe"}).status_code == 422
    assert client.get("/api/questions", params={"limit": 0}).status_code == 422
    assert client.get("/api/questions", params={"limit": 1000}).status_code == 422


def test_detail_includes_question_report_and_history(client):
    body = client.get("/api/questions/q-review").json()
    assert body["question"]["id"] == "q-review"
    assert body["report"]["decision"] == "needs_review"
    assert body["reviews"] == []


def test_unknown_or_malformed_ids_are_404(client):
    assert client.get("/api/questions/nope").status_code == 404
    assert client.get("/api/questions/..%2Fetc").status_code in (404, 422)
    assert client.post("/api/questions/nope/reviews", json=APPROVE).status_code == 404


def test_posting_a_review_records_it(client):
    response = client.post("/api/questions/q-review/reviews", json=APPROVE)
    assert response.status_code == 201
    assert response.json()["question_id"] == "q-review"
    history = client.get("/api/questions/q-review").json()["reviews"]
    assert [r["action"] for r in history] == ["approve"]
    stats = client.get("/api/stats").json()
    assert stats["reviewed"] == 1 and stats["by_review_action"] == {"approve": 1}


@pytest.mark.parametrize(
    "bad",
    [
        {**APPROVE, "explanation_score": 9},
        {**APPROVE, "action": "reject"},  # reason "ok" can't justify a rejection
        {**APPROVE, "action": "delete"},
        {**APPROVE, "unexpected": "field"},
        {k: v for k, v in APPROVE.items() if k != "key_correct"},
    ],
)
def test_invalid_reviews_are_422(client, bad):
    assert client.post("/api/questions/q-review/reviews", json=bad).status_code == 422


def test_edit_with_a_different_question_id_is_422(client):
    other = client.get("/api/questions/q-pass").json()["question"]
    body = {**APPROVE, "action": "edit", "reason": "other", "edited_question": other}
    assert client.post("/api/questions/q-review/reviews", json=body).status_code == 422


def test_cors_allows_only_the_dev_console(client):
    allowed = client.options(
        "/api/questions",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
    )
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:5173"
    other = client.options(
        "/api/questions",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert "access-control-allow-origin" not in other.headers


def test_rejects_a_foreign_host_header(client):
    # A DNS-rebinding page reaches 127.0.0.1 but still sends its own hostname.
    response = client.get("/api/questions", headers={"Host": "evil.example"})
    assert response.status_code == 400


def test_localhost_is_an_accepted_host(client):
    assert client.get("/api/health", headers={"Host": "localhost:8000"}).status_code == 200


def test_rejects_an_oversized_body(client):
    padding = "x" * (300 * 1024)
    response = client.post(
        "/api/questions/q-pass/reviews",
        content=f'{{"notes": "{padding}"}}',
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 413
