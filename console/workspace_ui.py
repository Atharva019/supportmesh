"""Shared Streamlit sign-in, API access, and ticket display."""

from __future__ import annotations

from contextlib import suppress
from typing import Any

import httpx
import streamlit as st

from supportmesh.config import ConsoleSettings

settings = ConsoleSettings()
API_URL = settings.console_api_url.rstrip("/")
HANDOFF_STATUSES = {"escalated", "failed"}

_STATUS_LABELS = {
    "queued": "Queued",
    "processing": "Agent working",
    "pending_approval": "Waiting for approval",
    "escalated": "Waiting for IT support",
    "failed": "Waiting for IT support",
    "resolved": "Resolved",
}


def api_request(
    method: str,
    path: str,
    headers: dict[str, str],
    *,
    params: dict[str, str | int] | None = None,
    body: dict[str, Any] | None = None,
    timeout: float = 15.0,
) -> dict[str, Any] | None:
    try:
        response = httpx.request(
            method,
            f"{API_URL}/v1{path}",
            headers=headers,
            params=params,
            json=body,
            timeout=timeout,
        )
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 429:
            st.warning("Too many requests. Try again shortly.")
            return None
        detail = "The API rejected the request."
        with suppress(ValueError, AttributeError):
            detail = str(exc.response.json().get("detail", detail))
        st.error(detail)
    except httpx.TimeoutException:
        st.warning("The API took too long to respond. Refresh the ticket before retrying.")
    except httpx.HTTPError:
        st.error("Could not reach the SupportMesh API.")
    return None


def sign_in(header_name: str, label: str, list_path: str) -> dict[str, str]:
    if not st.session_state.get("credential"):
        with st.form("sign-in", clear_on_submit=True):
            credential = st.text_input(label, type="password")
            submitted = st.form_submit_button("Sign in", type="primary")
        if submitted:
            if not credential:
                st.error(f"Enter your {label.lower()}.")
            elif api_request("GET", list_path, {header_name: credential}, params={"limit": 1}):
                st.session_state.credential = credential
                st.rerun()
        st.stop()

    if st.sidebar.button("Sign out"):
        st.session_state.clear()
        st.query_params.clear()
        st.rerun()
    return {header_name: st.session_state.credential}


def status_label(ticket: dict[str, Any]) -> str:
    status = ticket["status"]
    if status == "resolved" and ticket.get("conversation", {}).get("reply_to"):
        return "Waiting for your reply"
    return _STATUS_LABELS.get(status, status.replace("_", " ").capitalize())


def render_conversation(ticket: dict[str, Any]) -> None:
    for message in ticket["conversation"]["messages"]:
        role = message["role"]
        with st.chat_message("user" if role == "customer" else "assistant"):
            st.caption(
                {"customer": "Customer", "assistant": "SupportMesh", "staff": "IT support"}[role]
            )
            st.text(message["text"])


def pick_ticket(page: dict[str, Any], *, offset_key: str) -> str | None:
    tickets = {ticket["ticket_id"]: ticket for ticket in page["tickets"]}
    offset = st.session_state.get(offset_key, 0)
    next_offset = page["next_offset"]
    previous, following = st.columns(2)
    if previous.button("Previous", disabled=offset == 0, key=f"{offset_key}-prev"):
        st.session_state[offset_key] = max(0, offset - 25)
        st.rerun()
    if following.button("Next", disabled=next_offset is None, key=f"{offset_key}-next"):
        st.session_state[offset_key] = next_offset
        st.rerun()
    if not tickets:
        st.info("No tickets found.")
        return None

    requested = st.session_state.pop("open_ticket", None)
    if requested in tickets:
        st.session_state.selected_ticket = requested
    return st.selectbox(
        "Open ticket",
        list(tickets),
        key="selected_ticket",
        format_func=lambda ticket_id: f"{ticket_id} · {tickets[ticket_id]['subject']}",
    )
