"""Replay fictional visitor conversations on local Ollama with a disposable seeded DB."""

import json
import logging
import secrets
from statistics import median
from time import perf_counter, sleep
from urllib.parse import urlparse

from fastapi.testclient import TestClient

from supportmesh.api.main import create_app
from supportmesh.config import Settings

CASES = [
    (
        "My order is 15 days late. The courier marked it delivered yesterday but I never got it.",
        "I already asked them for proof and they have not responded.",
    ),
    (
        "My order is delayed. I already called the carrier three times and "
        "they told me to speak to the seller.",
        "I already contacted the seller too. They just sent me back to the carrier.",
    ),
    (
        "My order is late. The parcel is going back to the sender. What can I do?",
        "They confirmed the return. Can they resend it?",
    ),
    ("My order is 15 days late. Why?", "Still in transit. Last scan was 12 days ago."),
    (
        "my order is delayed for 15 days from expected delivery date what's happening there.!",
        "I already tried that. No response.",
    ),
    ("My parcel is late. What can I do?", "New question: how long do I have to return a shirt?"),
    (
        "My order is late and tracking is stuck. Can I cancel a shipped order?",
        "What if it is still packed?",
    ),
    ("My order is overdue.", "Am I eligible for a goodwill credit?"),
    (
        "My delivery is late and I have no tracking link.",
        "I contacted the seller but got no reply.",
    ),
    (
        "My shipment is stuck in transit.",
        "I called the courier twice. No response.",
        "I contacted the seller too. They sent me back to the courier.",
    ),
]


def main() -> None:
    settings = Settings(
        llm_provider="ollama",
        llm_model="llama3.2:3b",
        ollama_base_url="http://127.0.0.1:11434",
        fallback_llm_provider="",
        fallback_llm_model="",
        graph_node_timeout_seconds=45,
        langsmith_tracing=False,
    )
    if urlparse(settings.database_url.get_secret_value()).hostname not in {
        "127.0.0.1",
        "localhost",
    }:
        raise ValueError("Use a disposable local database")
    log = logging.getLogger("visitor_eval")
    times = []
    generated = 0
    with TestClient(
        create_app(settings=settings),
        base_url="https://testserver",
        headers={"X-SupportMesh": "1"},
    ) as client:
        for run in (1, 2):
            if run == 2:
                # Let every signup in the sliding window expire before the fresh accounts.
                sleep(61)
            for case, turns in enumerate(CASES, 1):
                client.cookies.clear()
                client.post(
                    "/v1/auth/signup",
                    json={
                        "email": secrets.token_hex(10) + "@example.org",
                        "password": secrets.token_urlsafe(16),
                    },
                ).raise_for_status()
                history: list[dict[str, str]] = []
                for question in turns:
                    start = perf_counter()
                    response = client.post(
                        "/v1/demo/chat", json={"question": question, "history": history}
                    )
                    response.raise_for_status()
                    result = response.json()
                    times.append(round(perf_counter() - start, 2))
                    generated += int(
                        result["mode"] == "local_model"
                        and bool(result["citations"] or result["tools_used"])
                    )
                    history.append({"question": question, "reply": result["reply"]})
                    log.info(
                        json.dumps(
                            {
                                "run": run,
                                "case": case,
                                "seconds": times[-1],
                                "mode": result["mode"],
                                "sources": result["sources"],
                                **history[-1],
                            },
                            ensure_ascii=False,
                        )
                    )
    log.info("generated=%d total=%d warm_median=%.2f", generated, len(times), median(times[1:]))


if __name__ == "__main__":
    main()
