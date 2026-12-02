"""Streamlit console for submitting and reviewing SupportMesh tickets."""

from __future__ import annotations

import secrets
from contextlib import suppress
from typing import Any

import httpx
import streamlit as st

from supportmesh.config import get_settings

settings = get_settings()
API_URL = settings.console_api_url.rstrip("/")
API_KEY = next(iter(settings.api_key_set), "")
APPROVER_TOKEN = settings.approver_token.get_secret_value()

st.set_page_config(page_title="SupportMesh Console", page_icon="🧵", layout="wide")
st.title("SupportMesh Console")
st.caption("ShopNest support sandbox · simulated orders and refunds")

if not settings.console_access_key.get_secret_value():
    st.error("Set CONSOLE_ACCESS_KEY in the console environment before exposing it.")
    st.stop()

st.session_state.setdefault("console_authorized", False)
if not st.session_state.console_authorized:
    with st.form("console_login"):
        access_key = st.text_input("Console access key", type="password")
        login = st.form_submit_button("Unlock console")
    if login:
        st.session_state.console_authorized = secrets.compare_digest(
            access_key, settings.console_access_key.get_secret_value()
        )
        if not st.session_state.console_authorized:
            st.error("Invalid console access key.")
    if not st.session_state.console_authorized:
        st.stop()


def api_request(
    method: str,
    path: str,
    *,
    headers: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
    timeout: float = 15.0,
) -> Any:
    """Call the configured API and show a useful error without exposing secrets."""
    try:
        response = httpx.request(
            method,
            f"{API_URL}/v1{path}",
            headers=headers,
            json=body,
            timeout=timeout,
        )
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as exc:
        detail = "The API rejected the request."
        with suppress(ValueError, AttributeError):
            detail = str(exc.response.json().get("detail", detail))
        st.error(f"API request failed ({exc.response.status_code}): {detail}")
    except httpx.HTTPError as exc:
        st.error(f"Cannot reach the SupportMesh API: {type(exc).__name__}")
    return None


def money_from_paise(value: Any) -> str:
    """Format integer paise as Indian rupees for display."""
    if isinstance(value, int):
        return f"₹{value / 100:,.2f}"
    return "—"


@st.fragment(run_every="12s")
def render_ticket_details(ticket_id: str) -> None:
    """Refresh ticket status and conversation without rerunning the form."""
    ticket = api_request("GET", f"/tickets/{ticket_id}", headers=client_headers)
    if not isinstance(ticket, dict):
        return

    conversation = api_request("GET", f"/tickets/{ticket_id}/conversation", headers=client_headers)
    conversation = conversation if isinstance(conversation, dict) else {}
    reply_to = conversation.get("reply_to")
    status_value = str(ticket.get("status", "unknown"))
    displayed_status = "Waiting for your reply" if reply_to else status_value.replace("_", " ")
    st.markdown(
        f"**{ticket['ticket_id']}** · {displayed_status} · {ticket.get('customer_id', '—')}"
    )
    st.write(f"**Intent:** {ticket.get('intent') or 'pending'}")

    messages = conversation.get("messages") or []
    for message in messages:
        role = "user" if message["role"] == "customer" else "assistant"
        with st.chat_message(role):
            st.markdown(message["text"])

    if status_value in {"queued", "processing"}:
        st.info("SupportMesh is working on your ticket.")
    elif status_value == "resolved" and not reply_to:
        st.success("Ticket resolved")
    elif status_value in {"failed", "escalated"}:
        st.warning(f"Ticket {status_value}")

    if reply_to and (
        reply := st.chat_input(
            "Reply to SupportMesh",
            key=f"reply-{ticket_id}-{reply_to}",
            max_chars=settings.max_message_chars,
        )
    ):
        if not reply.strip():
            st.warning("Enter a message before sending.")
        elif api_request(
            "POST",
            f"/tickets/{ticket_id}/conversation",
            headers=client_headers,
            body={"message": reply, "reply_to": reply_to},
        ):
            st.rerun()

    if status_value == "pending_approval":
        st.subheader("Human approval required")
        pending_action = ticket.get("pending_action")
        if not pending_action:
            st.warning("The proposed action is unavailable for review. Check the API and refresh.")
            return
        st.json(pending_action)
        if not APPROVER_TOKEN:
            st.warning("Set the same APPROVER_TOKEN on the API and console to enable approval.")

        with st.form(f"approval-{ticket_id}"):
            approval_note = st.text_input(
                "Approval note (optional)", key=f"note-{ticket_id}", max_chars=1000
            )
            approve_col, reject_col = st.columns(2)
            with approve_col:
                approve = st.form_submit_button(
                    "Approve and continue", type="primary", disabled=not APPROVER_TOKEN
                )
            with reject_col:
                reject = st.form_submit_button("Reject and escalate", disabled=not APPROVER_TOKEN)
        if APPROVER_TOKEN and (approve or reject):
            with st.spinner("Resuming the support conversation..."):
                result = api_request(
                    "POST",
                    f"/tickets/{ticket_id}/approval",
                    headers={"X-Approver-Token": APPROVER_TOKEN},
                    body={"decision": "approve" if approve else "reject", "note": approval_note},
                    timeout=15.0 + 4 * settings.graph_node_timeout_seconds,
                )
            if result:
                st.rerun()


if not API_KEY:
    st.error("Set API_KEYS in the console environment before using the console.")
    st.stop()

client_headers = {"X-API-Key": API_KEY}
st.session_state.setdefault("ticket_ids", [])
linked_ticket = st.query_params.get("ticket")
if linked_ticket and linked_ticket not in st.session_state.ticket_ids:
    st.session_state.ticket_ids.insert(0, linked_ticket)

with st.form("new_ticket", clear_on_submit=True):
    st.subheader("New ticket")
    customer_id = st.selectbox("Customer", ["C-1001", "C-1002", "C-1003", "C-1004"])
    message = st.text_area("Customer message", max_chars=settings.max_message_chars)
    submitted = st.form_submit_button("Submit ticket", type="primary")

if submitted:
    if not message.strip():
        st.warning("Enter a ticket message first.")
    else:
        created = api_request(
            "POST",
            "/tickets",
            headers=client_headers,
            body={"customer_id": customer_id, "message": message.strip()},
        )
        if isinstance(created, dict) and created.get("ticket_id"):
            ticket_id = str(created["ticket_id"])
            st.session_state.ticket_ids.insert(0, ticket_id)
            st.session_state.selected_ticket = ticket_id
            st.success(f"Ticket {ticket_id} submitted ({created.get('status', 'queued')}).")

st.divider()
left, right = st.columns([1, 2], gap="large")
with left:
    st.subheader("Tickets")
    ticket_ids = st.session_state.ticket_ids
    if ticket_ids:
        selected_id = st.radio(
            "Tickets in this console session",
            ticket_ids,
            key="selected_ticket",
            label_visibility="collapsed",
        )
        if selected_id != linked_ticket:
            st.query_params["ticket"] = selected_id
    else:
        selected_id = None
        st.info("Submitted tickets will appear here.")

with right:
    st.subheader("Ticket details")
    if selected_id:
        render_ticket_details(selected_id)

st.caption(f"API: {API_URL} · Demo data is fictional; no real payments are processed.")
