"""Private draft setup and sandbox preview through the public API."""

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from supportmesh.api.main import create_app
from supportmesh.config import Settings


def test_draft_isolation_and_rate_limited_preview() -> None:
    settings = Settings(llm_provider="fake", llm_model="fake", agent_test_rate_per_min=2)
    engine = create_engine(settings.database_url.get_secret_value())
    with engine.connect() as db, TestClient(create_app(settings=settings)) as client:
        tables = ("tickets", "refunds", "action_receipts")

        def ledger() -> list[int]:
            return [
                db.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() for table in tables
            ]

        before = ledger()
        assert client.get("/v1/drafts/current").status_code == 401
        first = client.post("/v1/drafts", json={"workspace_name": "Paper Trail"})
        assert first.status_code == 201
        assert first.headers["cache-control"] == "no-store"
        second = client.post("/v1/drafts", json={"workspace_name": "Other Workspace"})
        auth = {"Authorization": "Bearer " + first.json()["access_key"]}
        other_auth = {"Authorization": "Bearer " + second.json()["access_key"]}
        route = "/v1/drafts/current"
        draft = client.get(route, headers=auth).json()["draft"]
        preview = route + "/test"
        assert (
            client.post(
                preview, headers=auth, json={"question": "What is your return window?"}
            ).status_code
            == 409
        )
        draft["resources"] = [
            {
                "question": "What is your return window?",
                "answer": "Returns are accepted within 45 days.",
            }
        ]
        draft["tools"] = ["get_shipment_status"]
        assert (
            client.put(route, headers=auth, json={**draft, "tools": ["issue_refund"]}).status_code
            == 422
        )
        saved = client.put(route, headers=auth, json=draft)
        assert saved.status_code == 200
        assert client.put(route, headers=auth, json=draft).status_code == 409
        assert client.get(route, headers=other_auth).json()["draft"]["resources"] == []
        answer = client.post(
            preview, headers=auth, json={"question": draft["resources"][0]["question"]}
        )
        assert answer.json()["reply"] == draft["resources"][0]["answer"]
        assert answer.json()["sources"] == [draft["resources"][0]["question"]]
        shipment = client.post(preview, headers=auth, json={"question": "Track DEMO-1001"})
        assert shipment.json()["tools_used"] == ["get_shipment_status"]
        assert "in transit" in shipment.json()["reply"]
        limited = client.post(preview, headers=auth, json={"question": "Track DEMO-1001"})
        assert limited.status_code == 429
        assert limited.headers["retry-after"] == "60"
        assert ledger() == before
    engine.dispose()
