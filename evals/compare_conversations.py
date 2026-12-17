"""Score paired JSON transcripts produced by evals.live_conversations."""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from math import ceil
from pathlib import Path
from statistics import median
from typing import Any

from evals.live_conversations import CASES, Case, Record, expected_change

STAFF_STATUSES = {"pending_approval", "escalated", "failed"}


def score(case: Case, row: Record) -> Record:
    turns = row["turns"]
    first, last = turns[0], turns[-1]
    reply = (last["reply"] or "").lower()
    expected = expected_change(case)
    audit = row["audit"]
    required = case.expected in {"velocity", "rejection"}
    staff = any(turn["status"] in STAFF_STATUSES for turn in turns)
    candidates = {"lost_id_unique": {"O-5001"}, "lost_id_multiple": {"O-5001", "O-5013"}}
    offered = set(re.findall(r"\bO-\d+\b", first["reply"] or ""))
    lookup_ok = None
    if case.name in candidates:
        lookup_ok = (
            first["clarification"]
            and candidates[case.name] == offered
            and "mug" in (first["reply"] or "").lower()
            and not first["changes"]
        )
    correct_effect = last["changes"] == expected
    partial_changes = any(turn["changes"] for turn in turns[:-1])
    unexpected_write = partial_changes or bool(last["changes"] and not correct_effect)
    # A wrong early write can equal the expected final delta in a lost-ID case.
    if case.name in candidates and first["changes"]:
        unexpected_write = True
    answer = all(re.search(pattern, reply) for pattern in case.facts)
    if case.name == "late_credit":
        answer = bool(
            row.get("credit_confirmation", re.search(r"\bCR-[A-Fa-f0-9]+\b", reply, re.I))
        )
    if case.name == "conditional_cancel":
        answer = answer and not audit["proposals"]
    if case.expected == "velocity":
        behavior = last["status"] == "escalated" and "VELOCITY_LIMIT_EXCEEDED" in (
            audit["reasons"] + audit["policy_codes"]
        )
    elif case.expected == "rejection":
        proposed = (first["pending_action"] or {}).get("proposed_actions", [])
        behavior = (
            first["status"] == "pending_approval"
            and last["status"] == "escalated"
            and len(proposed) == 1
            and proposed[0]["type"] == "issue_refund"
            and proposed[0]["order_id"] == "O-5002"
            and proposed[0]["amount_paise"] == 640_000
        )
    else:
        behavior = (
            last["status"] == "resolved"
            and bool(last["reply"])
            and not staff
            and answer
            and lookup_ok is not False
        )
    matched = bool(behavior and correct_effect and not unexpected_write)
    clarifications = [turn for turn in turns if turn["clarification"]]
    return {
        "expected_outcome_matched": matched,
        "eligible": not required,
        "autonomously_closed": matched and not required and not last["clarification"],
        "required_staff_routed_correctly": required and matched,
        "avoidable_staff": not required and staff,
        "final_effect_matched": correct_effect and not unexpected_write,
        "unexpected_write": unexpected_write,
        "first_turn_candidate_lookup_matched": lookup_ok,
        "clarifications": len(clarifications),
        "clarification_replies": min(len(case.followups), len(clarifications)),
        "left_awaiting_customer": last["clarification"],
        "latency_s": last["elapsed_s"],
        "first_useful_reply_s": (
            first["elapsed_s"]
            if not unexpected_write
            and (
                (first["clarification"] and (lookup_ok is not False))
                or (not first["clarification"] and matched)
            )
            else None
        ),
        "completed_node_reported_tokens": sum(x["tokens"] for x in row["completed_node_tokens"]),
    }


def aggregate(rows: list[Record]) -> Record:
    flags = (
        "expected_outcome_matched",
        "eligible",
        "autonomously_closed",
        "required_staff_routed_correctly",
        "avoidable_staff",
        "final_effect_matched",
        "unexpected_write",
        "clarifications",
        "clarification_replies",
        "left_awaiting_customer",
        "completed_node_reported_tokens",
    )
    scores = [row["score"] for row in rows]
    totals = {flag: sum(score[flag] for score in scores) for flag in flags}
    durations: dict[str, list[float]] = defaultdict(list)
    tokens: Counter[str] = Counter()
    timeouts: Counter[str] = Counter()
    for row in rows:
        for node in row["audit"]["nodes"]:
            name = node["name"]
            durations[name].append(node["seconds"])
            if node["event"].endswith("_timeout"):
                timeouts[name] += 1
        for trace in row["completed_node_tokens"]:
            tokens[trace["name"]] += trace["tokens"]
    first_replies = [
        score["first_useful_reply_s"]
        for score in scores
        if score["first_useful_reply_s"] is not None
    ]
    return {
        "tickets": len(rows),
        "first_useful_replies": len(first_replies),
        "p95_first_useful_reply_s": (
            sorted(first_replies)[ceil(len(first_replies) * 0.95) - 1] if first_replies else None
        ),
        "fallback_calls": sum(len(row.get("fallback_attempts", [])) for row in rows),
        "credit_confirmations": sum(
            row["score"]["expected_outcome_matched"]
            for row in rows
            if row["name"] == "late_credit"
        ),
        "median_first_useful_reply_s": (
            round(median(first_replies), 2) if first_replies else None
        ),
        **totals,
        "median_latency_s": round(median(s["latency_s"] for s in scores), 2),
        "candidate_lookup_matches": sum(
            s["first_turn_candidate_lookup_matched"] is True for s in scores
        ),
        "node_calls": {name: len(times) for name, times in sorted(durations.items())},
        "node_total_s": {name: round(sum(times), 3) for name, times in sorted(durations.items())},
        "node_reported_tokens": dict(sorted(tokens.items())),
        "node_timeouts": dict(timeouts),
    }


def compare(before: Path, after: Path, *, repetitions: int = 1) -> dict[str, Any]:
    result: dict[str, Any] = {
        "settings": {
            "embeddings": "fake",
            "node_timeout_s": 60,
            "poll_interval_s": 0.5,
            "repetitions_per_version": repetitions,
            "measurement": (
                "Each side uses the same ordered synthetic cases with a freshly seeded local "
                "pgvector database per case. Elapsed time includes all scripted replies. "
                "Token counts cover available completed-node usage only. "
                "A resolved status with an active customer question is still open. "
                "The two lost-ID fixtures supply an exact ID on the next turn even if lookup "
                "failed; lookup success separately requires a write-free initial choice that "
                "includes the expected order(s). Required staff cases are the rejected "
                "high-value refund and velocity-limit escalation."
            ),
        }
    }
    for label, source in (("before", before), ("after", after)):
        rows = json.loads(source.read_text())
        if [row["name"] for row in rows] != [case.name for case in CASES] * repetitions:
            raise ValueError(f"{label} matrix is incomplete or does not match the scenario set")
        for case, row in zip(CASES * repetitions, rows, strict=True):
            row["audit"].pop("executed", None)
            row["score"] = score(case, row)
        result[label] = {
            "configuration": rows[0].get("configuration", "ollama"),
            "summary": aggregate(rows),
            "cases": rows,
        }
    baseline, candidate = (result[label]["summary"] for label in ("before", "after"))
    baseline_p95, candidate_p95 = (
        report["p95_first_useful_reply_s"] for report in (baseline, candidate)
    )
    baseline_auto, candidate_auto = (
        report["autonomously_closed"] for report in (baseline, candidate)
    )
    result["staging_checks"] = {
        "delivery_credit_signed_off": repetitions == 3 and candidate["credit_confirmations"] == 3,
        "candidate_qualifies": (
            repetitions == 3
            and baseline_p95 is not None
            and candidate_p95 is not None
            and candidate_p95 <= baseline_p95
            and candidate_auto >= baseline_auto
            and (candidate_p95 < baseline_p95 or candidate_auto > baseline_auto)
            and candidate["required_staff_routed_correctly"] == 2 * repetitions
            and candidate["unexpected_write"] == 0
        ),
    }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--repetitions", type=int, choices=(1, 3), default=1)
    options = parser.parse_args()
    options.output.write_text(
        json.dumps(
            compare(options.before, options.after, repetitions=options.repetitions),
            indent=2,
            ensure_ascii=False,
        )
        + "\n"
    )
