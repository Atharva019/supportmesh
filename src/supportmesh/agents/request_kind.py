"""Recognize explicit customer requests. Unrecognized prose can ask for confirmation."""

import re
from typing import Literal

from supportmesh.state import Intent

ActionType = Literal["issue_refund", "cancel_order", "issue_credit"]

_ORDER = r"(?:order\s+)?o-\d+"
_TARGET = rf"(?:(?:my|this|the|that)\s+)?(?:{_ORDER}|order|purchase|it)"
_REFUND_TARGET = rf"(?:{_TARGET}|(?:the|my) (?:[\w-]+ ){{1,7}}(?:on|in|from) {_ORDER})"
_POLITE = r"(?:(?:could|can|would) you (?:please )?|please |kindly )?"
_AMOUNT = r"(?: for (?:₹|rs\.?\s*|inr\s*)\d+(?:,\d{3})*(?:\.\d{1,2})?)?"
_REFUND = re.compile(
    rf"{_POLITE}(?:refund(?: (?:me|{_REFUND_TARGET}))?|(?:issue|process|give me|send me|request)"
    r" (?:a |the |my |a full |its full )?refund"
    r"|i (?:want|would like|need) (?:a |my |a full )?refund"
    rf"|i(?:'d like| want) my money back)"
    rf"(?: (?:on|for) {_TARGET})?{_AMOUNT}(?:, delivered \d+ days? ago)?"
)
_CANCEL = re.compile(rf"{_POLITE}(?:cancel|call off) {_TARGET}(?: before it ships)?")
_CREDIT = re.compile(
    rf"{_POLITE}(?:can i get|apply|add|issue|give me|i would like|i want) "
    rf"(?:a |the |my )?(?:late[- ]delivery |shipping[- ]delay |goodwill )*(?:credit)"
    rf"(?: (?:for|to) {_TARGET})?"
)
# Accept a descriptive lead-in only if it is itself a plain statement about the item.
_ITEM_FACT = re.compile(
    rf"(?:my |the )?(?:[\w-]+ ){{0,5}}(?:(?:from|in|on) )?(?:{_ORDER} )?"
    r"(?:(?:arrived|was|is|came) (?:damaged|broken|cracked|defective|(?:a week |very )?late)"
    r"|(?:turned up|arrived|came) in pieces)"
)
_ELIGIBILITY = re.compile(
    r"(?:can i|could i|am i (?:still )?(?:able|eligible) to|is it (?:still )?possible to) "
    r"(?:still )?(cancel|return|get a refund for|get (?:a |the )?(?:goodwill )?credit for)"
    rf"(?: {_TARGET})?"
)
_TRACKING = re.compile(
    rf"(?:what(?:'s| is) (?:the )?(?:delivery |shipping )?status (?:of|for)|where(?:'s| is)|"
    rf"(?:please )?track) {_TARGET}"
)
_STANDARD_WINDOW = re.compile(
    r"(?:what(?:'s| is) (?:your |the |shopnest's )?(?:standard |regular )?return (?:window|period)"
    r"|how (?:many days|long) do i have to return (?:a |an |my )?(?:regular |standard )?"
    r"(?:delivered )?(?:item|order|purchase))"
)


def _plain(text: str) -> str:
    return " ".join(text.casefold().replace("\u2019", "'").split()).strip().rstrip(".?!")


def requested_action(text: str) -> ActionType | None:
    """Only complete affirmative requests can authorize an action."""
    normalized = _plain(text)
    if re.search(
        r"\b(if|unless|maybe|pretend|suppose|never|not|don't|example|instead)\b", normalized
    ):
        return None
    normalized = normalized.removeprefix("i lost my order id. ").removeprefix("yes, ")
    parts = re.split(r"[.!?]\s+", normalized)
    if len(parts) == 2 and _ITEM_FACT.fullmatch(parts[0]):
        normalized = parts[1]
    normalized = normalized.removesuffix(" please").removesuffix(",")
    if _CANCEL.fullmatch(normalized):
        return "cancel_order"
    if _CREDIT.fullmatch(normalized):
        return "issue_credit"
    if _REFUND.fullmatch(normalized):
        return "issue_refund"
    return None


def eligibility_question_intent(text: str) -> Intent | None:
    normalized = _plain(text)
    if re.fullmatch(
        rf"if i cancel {_TARGET},? (?:would|will) i get (?:a refund|my money back)"
        r"(?:\? i have not decided yet)?",
        normalized,
    ):
        return Intent.CANCEL_ORDER
    match = _ELIGIBILITY.fullmatch(normalized)
    if not match:
        return None
    verb = match[1]
    if verb == "cancel":
        return Intent.CANCEL_ORDER
    if "credit" in verb:
        return Intent.SHIPPING_DELAY
    return Intent.REFUND_REQUEST


def eligibility_question(text: str) -> bool:
    return eligibility_question_intent(text) is not None


def standard_window_question(text: str) -> bool:
    return _STANDARD_WINDOW.fullmatch(_plain(text)) is not None


def tracking_question(text: str) -> bool:
    return _TRACKING.fullmatch(_plain(text)) is not None
