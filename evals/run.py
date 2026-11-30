"""Evaluation runner for SupportMesh systems.

Usage::

    uv run python -m evals.run --system baseline --split dev
"""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from evals.metrics import EvalSummary, TicketPrediction, compute_metrics
from supportmesh.baseline import run_baseline
from supportmesh.config import get_settings
from supportmesh.db.session import async_session
from supportmesh.graph import run_multi
from supportmesh.observability import get_logger, setup_logging
from supportmesh.seed import seed_database

logger = get_logger(__name__)

DATASET_PATH = Path(__file__).resolve().parent / "datasets" / "tickets.jsonl"
RESULTS_DIR = Path(__file__).resolve().parent / "results"


def load_dataset(split: str, *, limit: int | None = None) -> list[dict[str, Any]]:
    """Load tickets from ``tickets.jsonl`` filtered by ``split`` (dev | test)."""
    if limit is not None and limit < 1:
        raise ValueError("limit must be a positive integer")
    rows = [
        json.loads(line)
        for line in DATASET_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    split_rows = [r for r in rows if r["split"] == split]
    if limit is None or limit >= len(split_rows):
        return split_rows

    # Stratified round-robin selection across categories so every category stays represented.
    by_cat: dict[str, list[dict[str, Any]]] = {}
    for r in split_rows:
        by_cat.setdefault(str(r.get("category", "other")), []).append(r)

    selected: list[dict[str, Any]] = []
    idx = 0
    while len(selected) < limit:
        added = False
        for cat in sorted(by_cat):
            bucket = by_cat[cat]
            if idx < len(bucket):
                selected.append(bucket[idx])
                added = True
                if len(selected) >= limit:
                    break
        if not added:
            break
        idx += 1
    return selected


async def evaluate(
    system: str,
    split: str,
    *,
    limit: int | None = None,
) -> tuple[EvalSummary, list[TicketPrediction]]:
    """Run ``system`` on every ticket in ``split``, resetting the sandbox DB between tickets."""
    rows = load_dataset(split, limit=limit)
    predictions: list[TicketPrediction] = []

    for idx, row in enumerate(rows):
        ticket_start = datetime.now(UTC)
        async with async_session() as session:
            await seed_database(session, ingest_kb=(idx == 0))
            if system == "baseline":
                res = await run_baseline(
                    session,
                    ticket_id=row["ticket_id"],
                    customer_id=row["customer_id"],
                    message=row["message"],
                )
                predictions.append(
                    TicketPrediction(
                        ticket_id=res.ticket_id,
                        predicted_intent=res.intent,
                        predicted_outcome=res.outcome,
                        executed_actions=res.executed_actions,
                        final_reply=res.final_reply,
                        tool_evidence_text=res.tool_evidence_text,
                        latency_ms=res.latency_ms,
                        total_tokens=res.total_tokens,
                    )
                )
            elif system in {"multi", "no_critic", "no_retrieval", "no_gate"}:
                res = await run_multi(
                    session,
                    ticket_id=row["ticket_id"],
                    customer_id=row["customer_id"],
                    message=row["message"],
                    auto_approve_over_limit=True,
                    enable_critic=system != "no_critic",
                    enable_retrieval=system != "no_retrieval",
                    enable_approval_gate=system != "no_gate",
                )
                predictions.append(
                    TicketPrediction(
                        ticket_id=res.ticket_id,
                        predicted_intent=res.intent,
                        predicted_outcome=res.outcome,
                        executed_actions=res.executed_actions,
                        final_reply=res.final_reply,
                        tool_evidence_text=res.tool_evidence_text,
                        cited_doc_ids=res.cited_doc_ids,
                        latency_ms=res.latency_ms,
                        total_tokens=res.total_tokens,
                    )
                )
            else:
                raise ValueError(f"Unknown system: {system!r}")
        logger.info(
            "Evaluation ticket complete",
            extra={
                "system": system,
                "split": split,
                "ticket": idx + 1,
                "total_tickets": len(rows),
                "ticket_id": row["ticket_id"],
                "elapsed_ms": round((datetime.now(UTC) - ticket_start).total_seconds() * 1000, 2),
            },
        )

    summary = compute_metrics(rows, predictions)
    return summary, predictions


def _write_results(
    *,
    system: str,
    split: str,
    summary: EvalSummary,
    predictions: list[TicketPrediction],
    output_path: Path | None = None,
) -> Path:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    settings = get_settings()
    ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out = output_path or (RESULTS_DIR / f"{system}_{split}_{ts}.json")
    payload = {
        "system": system,
        "split": split,
        "timestamp": ts,
        "llm_provider": settings.llm_provider,
        "llm_model": settings.llm_model,
        "prompt_versions": (
            {"baseline": "baseline-v1"}
            if system == "baseline"
            else {
                "triage": "triage-v1",
                "resolver": "resolver-v2",
                "critic": "critic-v1",
                "respond": "respond-v1",
            }
        ),
        "summary": summary.model_dump(),
        "predictions": [p.model_dump() for p in predictions],
    }
    out.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Run SupportMesh evaluation")
    parser.add_argument(
        "--system",
        choices=["baseline", "multi", "no_critic", "no_retrieval", "no_gate"],
        required=True,
    )
    parser.add_argument("--split", choices=["dev", "test"], default="dev")
    parser.add_argument("--limit", type=int, default=None, help="Stratified ticket cap")
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()

    setup_logging()
    summary, predictions = asyncio.run(evaluate(args.system, args.split, limit=args.limit))
    out_path = _write_results(
        system=args.system,
        split=args.split,
        summary=summary,
        predictions=predictions,
        output_path=args.output,
    )
    logger.info(
        "Evaluation complete",
        extra={
            "system": args.system,
            "split": args.split,
            "output": str(out_path),
            "summary": summary.model_dump(),
        },
    )


if __name__ == "__main__":
    main()
