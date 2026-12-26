"""Resolve the active ShopNest topic from bounded, untrusted customer turns."""

import re
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Question = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=600, pattern=r"^[^\x00]+$"),
]


class Exchange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: Question
    reply: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=1500, pattern=r"^[^\x00]+$"
        ),
    ]


class Conversation(BaseModel):
    history: list[Exchange] = Field(default_factory=list, max_length=4)
    documents: set[str] = Field(default_factory=set)
    delivery: bool = False
    order: str = ""
    advice: str = ""


GREETING = re.compile(
    r"\W*(?:(?:hi|hello|hey)(?:\s+there)?|good\s+(?:morning|afternoon|evening))\W*", re.I
)
_ORDER = re.compile(r"\b(?:demo-\d+|o-\d+|order\s+#?\d+)\b", re.I)
_SENDER = re.compile(
    r"\b(?:back to (?:the )?sender|return(?:ing|ed)? to (?:the )?sender|rto|resend|reship\w*)\b",
    re.I,
)
_RESET = re.compile(
    r"\b(?:different order|another order|new question|unrelated|change the subject)\b", re.I
)


def _topics(text: str) -> tuple[bool, set[str]]:
    text = text.lower()
    sender = bool(_SENDER.search(text))
    delivery = sender or bool(
        re.search(
            r"\b(?:late|overdue|delay(?:ed|s)?|track(?:ing)?|shipment|in transit|courier|carrier|"
            r"missing (?:order|package|parcel)|not received|never (?:got|received)|"
            r"hasn.t arrived|where.s my order|"
            r"where is my (?:order|package|parcel)|delivery status|marked .{0,12}delivered|"
            r"not delivered|never arrived|hasn.t been delivered|says delivered|"
            r"out for delivery)\b",
            text,
        )
    )
    docs = set()
    if re.search(r"\b(cancel\w*|stop my order)\b", text):
        docs.add("policy-cancel")
    if re.search(r"\b(damaged?|broken|faulty|defective|wrong (?:product|item))\b", text):
        docs.add("policy-damaged")
    if re.search(r"\b(diwali|festival)\b", text):
        docs.update(("policy-returns", "policy-festival-2025"))
    if re.search(r"\b(velocity|approval|refund limit|threshold)\b", text):
        docs.add("policy-limits")
    if not sender and (
        re.search(
            r"\b(returns?|returning|send (?:it )?back|gift cards?|final.sale|non.refundable)\b",
            text,
        )
        or (not docs and re.search(r"\b(refunds?|reimbursement|money back)\b", text))
    ):
        docs.add("policy-returns")
    if (
        re.search(r"\b(credit|compensation|goodwill|compensated)\b", text)
        and not re.search(
            r"\b(no|don.t want|not interested in|instead of) (?:a )?(credit|compensation)\b", text
        )
    ) or (delivery and re.match(r"what (?:happens )?if\b", text)):
        docs.add("policy-shipping")
    return delivery, docs


def conversation(question: str, history: list[Exchange]) -> Conversation:
    active = Conversation()
    for index, text in enumerate([*(t.question for t in history), question]):
        if index < len(history) and GREETING.fullmatch(text):
            continue
        delivery, docs = _topics(text)
        ref = _ORDER.search(text)
        order = ref[0].upper() if ref else ""
        follow = bool(
            re.search(
                r"\b(it|that|they|still|already|then|again|same|tried|proof|scan|stuck|"
                r"contacted|called|responded|no|yes|seller|what now|how long|what about|what if|"
                r"why|how so|next|yesterday|today|last week|packed|shipped|placed|"
                r"how much|and|eligible|days?|sent back|unchanged|update)\b",
                text,
                re.I,
            )
        )
        if (
            _RESET.search(text)
            or (order and active.order and order != active.order)
            or (
                docs
                and not docs & active.documents
                and not (active.delivery and docs == {"policy-shipping"})
            )
            or (delivery and not active.delivery)
            or (not delivery and not docs and not follow and not order)
        ):
            active = Conversation()
        if docs or delivery:
            active.documents = docs
            active.delivery = delivery or (active.delivery and docs == {"policy-shipping"})
        if (
            active.documents
            and not delivery
            and re.search(r"\b(packed|placed|shipped|cancelled)\b", text, re.I)
        ):
            active.delivery = False
        if order:
            active.order = order
        if index < len(history):
            active.history.append(history[index])
    if active.delivery:
        active.advice = tracking_guidance(question, active.history)
    return active


def tracking_guidance(question: str, history: list[Exchange]) -> str:
    """Use reports to choose a next step, never as verified carrier data."""
    current = question.lower()
    text = " ".join([*(t.question.lower() for t in history), current])
    attempted = (
        r"\b(contacted|called|asked|no response|no reply|"
        r"tried that|already did|not responded|reached out)\b"
    )
    if re.search(attempted, current) and (
        re.search(r"(?:contacted|called|asked|emailed|spoke to) (?:the )?seller", text)
        or any(re.search(attempted, t.question, re.I) for t in history)
    ):
        return (
            "Request a supervisor review through the seller's support team. Include the "
            "history of failed attempts and ask for a written resolution timeline."
        )
    if _SENDER.search(text):
        if re.search(r"confirmed|resend|reship", current):
            return "Ask the seller about reshipment options and timing. Approval is uncertain."
        return "Ask the seller to confirm the return to sender and discuss reshipment options."
    if re.search(attempted, text):
        return (
            "Ask the seller to investigate with the carrier, including any existing case "
            "reference if available."
        )
    if re.search(
        r"\b(marked .{0,12}delivered|says delivered|"
        r"failed attempt|attempted delivery|proof of delivery)\b",
        text,
    ):
        return "Request proof of delivery or the attempted delivery from the carrier."
    if re.search(
        r"\b(no tracking|never received (?:a )?tracking|"
        r"don.t have (?:a )?tracking|without tracking)\b",
        text,
    ):
        return "Ask the seller to confirm dispatch and provide a tracking link."
    if re.search(
        r"\b(in transit|stuck|no (?:updates?|scans?)|unchanged|hasn.t moved|"
        r"last scan|out for delivery|at the hub)\b",
        text,
    ):
        return "Ask the carrier to trace the parcel and confirm a new delivery date."
    return ""
