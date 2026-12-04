"""IT support workspace for escalations, approvals, and ticket records."""

from typing import Any

import streamlit as st
from workspace_ui import (
    HANDOFF_STATUSES,
    api_request,
    pick_ticket,
    render_conversation,
    settings,
    sign_in,
    status_label,
)

STAFF_TICKETS = "/staff/tickets"
_QUEUE_VIEWS = {
    "attention": "Needs attention",
    "approvals": "Pending approvals",
    "escalated": "IT support handoffs",
    "resolved": "Resolved",
    "all": "All tickets",
}


def render_approval(ticket: dict[str, Any], headers: dict[str, str]) -> None:
    st.subheader("Approval required")
    request = ticket.get("approval_request")
    proposed = request["payload"].get("pending_action") if request else None
    if not proposed:
        st.warning("The proposed action is unavailable. Refresh the ticket to check again.")
        return
    st.json(proposed, expanded=True)
    ticket_id = ticket["ticket_id"]
    with st.form(f"approval-{request['id']}"):
        note = st.text_input("Internal decision note", max_chars=1000)
        accept, decline = st.columns(2)
        approve = accept.form_submit_button("Approve and continue", type="primary")
        reject = decline.form_submit_button("Reject and escalate")
    if approve or reject:
        with st.spinner("Applying decision…"):
            result = api_request(
                "POST",
                f"/tickets/{ticket_id}/approval",
                headers,
                body={
                    "decision": "approve" if approve else "reject",
                    "note": note,
                    "request_id": request["id"],
                },
                timeout=15.0 + 4 * settings.graph_node_timeout_seconds,
            )
        if result:
            st.session_state.open_ticket = ticket_id
            st.session_state.follow_ticket = ticket_id
            st.rerun()


def render_handoff(ticket: dict[str, Any], headers: dict[str, str]) -> None:
    ticket_id = ticket["ticket_id"]
    version = ticket["conversation"]["reply_to"]
    with st.form(f"handoff-{ticket_id}-{version}"):
        message = st.text_area("Reply to customer", max_chars=settings.max_message_chars)
        reply, close = st.columns(2)
        send = reply.form_submit_button("Send reply", type="primary")
        resolve = close.form_submit_button("Reply and resolve")
    if send or resolve:
        if not message.strip():
            st.warning("Enter a reply before sending.")
            return
        if api_request(
            "POST",
            f"{STAFF_TICKETS}/{ticket_id}/conversation",
            headers,
            body={
                "message": message,
                "reply_to": version,
                "resolve": resolve,
            },
        ):
            if resolve:
                st.session_state.open_ticket = ticket_id
                st.session_state.follow_ticket = ticket_id
            st.rerun()


def render_records(records: list[dict[str, Any]]) -> None:
    labels = {
        "approval_requested": "Approval requested",
        "approval_resume_failed": "Approval workflow failed",
        "escalate_completed": "Escalated to IT support",
        "recursion_limit_exceeded": "Agent step limit reached",
        "staff_resolved": "Resolved by IT support",
        "ticket_completed": "Agent workflow finished",
        "ticket_failed": "Agent workflow failed",
    }
    if not records:
        st.info("No records available.")
        return
    human_approval = False
    for record in records:
        event = record["event"]
        payload = record["payload"]
        label = labels.get(event, "Ticket record")
        if event == "approval_requested":
            human_approval = False
        elif event == "approval_decision":
            human_approval = payload.get("decision") == "approved"
            label = "Approved by staff" if human_approval else "Rejected by staff"
        elif event == "executor_completed":
            if not payload.get("executed"):
                continue
            label = (
                "Execution after staff approval"
                if human_approval
                else "Agent-authorized execution"
            )
        with st.expander(f"{label} · {record['created_at']}"):
            if payload:
                st.json(payload, expanded=True)
            else:
                st.caption("No additional details.")


st.set_page_config(page_title="SupportMesh IT Support", layout="wide")
st.title("IT Support")
st.caption("SupportMesh · sandbox tickets")
headers = sign_in("X-Approver-Token", "Staff access token", STAFF_TICKETS)

if follow_ticket := st.session_state.pop("follow_ticket", None):
    st.session_state.ticket_lookup = follow_ticket

left, right = st.columns([1, 2], gap="large")
with left:
    st.subheader("Ticket queue")
    view = st.selectbox("Show", list(_QUEUE_VIEWS), format_func=_QUEUE_VIEWS.__getitem__)
    lookup = st.text_input("Find ticket by ID", key="ticket_lookup", max_chars=64).strip()
    st.button("Refresh queue")
    scope = (view, lookup)
    if scope != st.session_state.get("queue_scope"):
        st.session_state.queue_scope = scope
        st.session_state.staff_offset = 0
    params: dict[str, str | int] = {"view": view, "offset": st.session_state.staff_offset}
    if lookup:
        params["ticket_id"] = lookup
    page = api_request("GET", STAFF_TICKETS, headers, params=params)
    selected = pick_ticket(page, offset_key="staff_offset") if page is not None else None

with right:
    if selected and (ticket := api_request("GET", f"{STAFF_TICKETS}/{selected}", headers)):
        st.subheader(selected)
        st.write(f"{status_label(ticket)} · {ticket['customer_id']}")
        if reason := ticket["escalation_reason"]:
            st.caption("Escalation reason")
            st.text(reason)
        conversation_tab, records_tab = st.tabs(["Conversation", "Records"])
        with conversation_tab:
            render_conversation(ticket)
            if ticket["status"] == "pending_approval":
                render_approval(ticket, headers)
            elif ticket["status"] in HANDOFF_STATUSES:
                render_handoff(ticket, headers)
        with records_tab:
            render_records(ticket["records"])
