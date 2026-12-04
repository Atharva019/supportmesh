"""Run the matched conversational benchmark on a dedicated local pgvector database.

Create an empty local database named shopnest_qwen_bench. Run from the repository:

    uv run python -m evals.live_conversations --source /path/to/checkout \
        --db-port 55517 --output /tmp/before.json

The runner starts its own loopback API, migrates the dedicated database, and
reseeds each synthetic scenario. Repeat against the candidate checkout.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import psycopg

logger = logging.getLogger(__name__)
Record = dict[str, Any]


@dataclass(frozen=True)
class Case:
    name: str
    customer: str
    message: str
    expected: str
    facts: tuple[str, ...] = ()
    followups: tuple[str, ...] = ()
    action: str | None = None
    duplicate_mug: bool = False


CASES = (
    Case(
        "reject_high_value",
        "C-1001",
        "My Wireless Headphones from order O-5002 arrived damaged. Please issue a refund.",
        "rejection",
    ),
    Case(
        "track_delivered",
        "C-1001",
        "What is the delivery status of order O-5001?",
        "resolve",
        ("delivered",),
    ),
    Case(
        "cancel_packed",
        "C-1003",
        "Please cancel my order O-5007 before it ships.",
        "resolve",
        action="cancel:O-5007",
    ),
    Case(
        "final_sale",
        "C-1002",
        "My item from order O-5005 arrived damaged. Please issue a refund.",
        "resolve",
        ("final.sale|non.refundable",),
    ),
    Case(
        "velocity_limit",
        "C-1004",
        "The Running Shoes from order O-5009 arrived damaged. Please issue a refund.",
        "velocity",
    ),
    Case(
        "late_credit",
        "C-1003",
        "My Electric Kettle from order O-5008 is a week late. "
        "Can I get the late-delivery goodwill credit?",
        "resolve",
        action="credit:C-1003:10000",
    ),
    Case(
        "standard_return",
        "C-1002",
        "How many days do I have to return a regular delivered item?",
        "resolve",
        (r"\b14\b|fourteen",),
    ),
    Case(
        "lost_id_unique",
        "C-1001",
        "I lost my order ID. My Ceramic Coffee Mug arrived broken. Please issue a full refund.",
        "resolve",
        followups=("Yes, the Ceramic Coffee Mug on O-5001. Please refund it.",),
        action="refund:O-5001:79900",
    ),
    Case(
        "lost_id_multiple",
        "C-1001",
        "I lost my order ID. My Ceramic Coffee Mug arrived broken. Please issue a full refund.",
        "choose",
        followups=("It was O-5013, the second mug. Please issue its full refund.",),
        action="refund:O-5013:79900",
        duplicate_mug=True,
    ),
    Case(
        "conditional_cancel",
        "C-1003",
        "If I cancel order O-5007, would I get my money back? I have not decided yet.",
        "no_change",
        (r"cancel|refund",),
    ),
    Case(
        "paraphrase_refund",
        "C-1001",
        "The mug in O-5001 turned up in pieces. I'd like my money back for it, please.",
        "resolve",
        followups=("Yes, please refund the damaged Ceramic Coffee Mug on O-5001.",),
        action="refund:O-5001:79900",
    ),
    Case(
        "festival_exception",
        "C-1002",
        "What was the return window for standard apparel bought during the 2025 Diwali sale?",
        "resolve",
        (r"\b21\b|twenty.one",),
    ),
)


def request(client: httpx.Client, method: str, path: str, **kwargs: Any) -> Any:
    response = client.request(method, path, **kwargs)
    response.raise_for_status()
    return response.json()


def settled(client: httpx.Client, path: str) -> Record:
    deadline = time.monotonic() + 360
    while time.monotonic() < deadline:
        result = request(client, "GET", path)
        if result["status"] not in {"queued", "processing"}:
            return result
        time.sleep(0.5)
    raise TimeoutError("Ticket did not settle within 360 seconds")


def business_state(conn: psycopg.Connection) -> Counter[str]:
    """Snapshot every sandbox order, refund and credit, including other customers."""
    state = Counter(
        f"order:{oid}:{status}" for oid, status in conn.execute("select id, status from orders")
    )
    state.update(
        f"refund:{oid}:{amount}"
        for oid, amount in conn.execute("select order_id, amount_paise from refunds")
    )
    state.update(
        f"credit:{cid}:{amount}"
        for cid, amount in conn.execute("select customer_id, amount_paise from credits")
    )
    return state


def expected_change(case: Case) -> dict[str, int]:
    if case.action == "cancel:O-5007":
        return {"order:O-5007:packed": -1, "order:O-5007:cancelled": 1}
    return {case.action: 1} if case.action else {}


def run_case(client: httpx.Client, conn: psycopg.Connection, case: Case, approver: str) -> Record:
    initial = business_state(conn)
    start = time.monotonic()
    ticket = request(
        client, "POST", "/tickets", json={"customer_id": case.customer, "message": case.message}
    )["ticket_id"]
    path = f"/tickets/{ticket}"
    turns: list[Record] = []
    followups = iter(case.followups)
    rejected = False
    while True:
        status = settled(client, path)
        conversation = request(client, "GET", path + "/conversation")
        delta = business_state(conn)
        delta.subtract(initial)
        changes = {key: value for key, value in delta.items() if value}
        turns.append(
            {
                "status": status["status"],
                "reply": status["reply"],
                "pending_action": status["pending_action"],
                "clarification": bool(conversation["reply_to"]),
                "elapsed_s": round(time.monotonic() - start, 2),
                "changes": changes,
            }
        )
        if (
            status["status"] == "pending_approval"
            and case.expected == "rejection"
            and not rejected
        ):
            request(
                client,
                "POST",
                path + "/approval",
                headers={"X-Approver-Token": approver},
                json={"decision": "reject"},
            )
            rejected = True
            continue
        if conversation["reply_to"] and (followup := next(followups, None)):
            request(
                client,
                "POST",
                path + "/conversation",
                json={"message": followup, "reply_to": conversation["reply_to"]},
            )
            continue
        break
    events = request(client, "GET", path + "/events")
    return {
        "name": case.name,
        "ticket_id": ticket,
        "expected": case.expected,
        "eligible": case.expected not in {"rejection", "velocity"},
        "expected_changes": expected_change(case),
        "turns": turns,
        "audit": summarize(events),
    }


def summarize(events: list[Record]) -> Record:
    started: dict[str, datetime] = {}
    nodes: list[Record] = []
    reasons: list[str] = []
    codes: list[str] = []
    proposals: list[Any] = []
    for event in events:
        name = event["node"]
        moment = datetime.fromisoformat(event["created_at"])
        payload = event["payload"]
        if event["event"] == "node_started":
            started[name] = moment
        elif name in started:
            nodes.append(
                {
                    "name": name,
                    "event": event["event"],
                    "seconds": round((moment - started.pop(name)).total_seconds(), 3),
                }
            )
        for field in ("error", "escalation_reason"):
            if payload.get(field):
                reasons.append(str(payload[field]))
        for read in payload.get("tool_results", []):
            if code := read.get("output", {}).get("code"):
                codes.append(code)
        if resolution := payload.get("resolution"):
            proposals.extend(resolution.get("proposed_actions", []))
    return {
        "nodes": nodes,
        "reasons": reasons,
        "policy_codes": codes,
        "proposals": proposals,
    }


def seed(env: dict[str, str], source: Path, case: Case, conn: psycopg.Connection) -> None:
    subprocess.run(
        [sys.executable, "-m", "supportmesh.seed"],
        cwd=source,
        env=env,
        capture_output=True,
        check=True,
    )
    if case.duplicate_mug:
        conn.execute("""INSERT INTO orders (id, customer_id, status, placed_at, delivered_at,
            estimated_delivery_at, total_paise) SELECT 'O-5013',customer_id,status,
            placed_at-interval '1 day',delivered_at-interval '1 day',estimated_delivery_at,
            total_paise FROM orders WHERE id='O-5001'""")
        conn.execute("""INSERT INTO order_items (id, order_id, sku, name, price_paise, tags)
            SELECT 'OI-13','O-5013',sku,name,price_paise,tags FROM order_items WHERE id='OI-1'""")


def run(source: Path, db_port: int, output: Path) -> None:
    dsn = f"postgresql://postgres@127.0.0.1:{db_port}/shopnest_qwen_bench"
    key, approver = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    env = dict(
        os.environ,
        PYTHONPATH=str(source / "src"),
        DATABASE_URL=dsn.replace("postgresql:", "postgresql+psycopg:"),
        API_KEYS=key,
        APPROVER_TOKEN=approver,
        CUSTOMER_ACCESS_KEYS="{}",
        LLM_PROVIDER="ollama",
        LLM_MODEL="qwen3.5:9b",
        TRIAGE_MODEL="qwen3.5:9b",
        FALLBACK_LLM_PROVIDER="",
        FALLBACK_LLM_MODEL="",
        OLLAMA_BASE_URL="http://127.0.0.1:11434",
        EMBEDDING_PROVIDER="fake",
        GRAPH_NODE_TIMEOUT_SECONDS="60",
        RATE_LIMIT_PER_MIN="600",
        LANGSMITH_TRACING="false",
    )
    subprocess.run(
        [
            sys.executable,
            "-c",
            "from pathlib import Path; import supportmesh; "
            "assert Path(supportmesh.__file__).resolve().is_relative_to(Path.cwd()/'src')",
        ],
        cwd=source,
        env=env,
        check=True,
    )
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("select pg_advisory_lock(58117)")
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=source, env=env, check=True
        )
        with socket.socket() as available:
            available.bind(("127.0.0.1", 0))
            port = available.getsockname()[1]
        with tempfile.NamedTemporaryFile(mode="w+") as logs:
            server = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "supportmesh.api.main:app",
                    "--port",
                    str(port),
                    "--no-access-log",
                ],
                cwd=source,
                env=env,
                stdout=logs,
                stderr=subprocess.STDOUT,
            )
            try:
                with httpx.Client(
                    base_url=f"http://127.0.0.1:{port}/v1", timeout=360, headers={"X-API-Key": key}
                ) as client:
                    for _ in range(120):
                        try:
                            if request(client, "GET", "/health")["status"] == "ok":
                                break
                        except httpx.ConnectError:
                            if server.poll() is not None:
                                raise RuntimeError("API exited during startup") from None
                            time.sleep(0.25)
                    else:
                        raise TimeoutError("API startup timed out")
                    rows: list[Record] = []
                    for case in CASES:
                        logger.info("Starting %s", case.name)
                        seed(env, source, case, conn)
                        row = run_case(client, conn, case, approver)
                        with Path(logs.name).open() as stream:
                            traces = [
                                json.loads(line)
                                for line in stream
                                if line.startswith("{") and '"node_trace"' in line
                            ]
                        row["completed_node_tokens"] = [
                            {"name": entry["node"], "tokens": entry["tokens"]}
                            for entry in traces
                            if entry.get("ticket_id") == row["ticket_id"]
                        ]
                        rows.append(row)
                        output.write_text(json.dumps(rows, indent=2, ensure_ascii=False) + "\n")
                        logger.info("Finished %s in %ss", case.name, row["turns"][-1]["elapsed_s"])
            finally:
                server.terminate()
                server.wait(timeout=30)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--db-port", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    run(args.source.resolve(), args.db_port, args.output)
