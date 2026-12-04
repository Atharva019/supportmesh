"""Customer portal for the ShopNest support sandbox."""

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

CUSTOMER_TICKETS = "/customer/tickets"

st.set_page_config(page_title="ShopNest Support", layout="wide")
st.title("ShopNest Support")
st.caption("Customer portal · sandbox")

headers = sign_in("X-Customer-Key", "Customer access key", CUSTOMER_TICKETS)


@st.fragment(run_every="12s")
def render_ticket(ticket_id: str) -> None:
    path = f"{CUSTOMER_TICKETS}/{ticket_id}"
    ticket = api_request("GET", path, headers)
    if ticket is None:
        return
    st.subheader(ticket_id)
    st.write(status_label(ticket))
    render_conversation(ticket)

    reply_to = ticket["conversation"].get("reply_to")
    if reply_to is None:
        return
    recipient = "IT support" if ticket["status"] in HANDOFF_STATUSES else "SupportMesh"
    if (
        reply := st.chat_input(
            f"Reply to {recipient}",
            key=f"reply-{ticket_id}-{reply_to}",
            max_chars=settings.max_message_chars,
        )
    ) and api_request(
        "POST", f"{path}/conversation", headers, body={"message": reply, "reply_to": reply_to}
    ):
        st.rerun()


left, right = st.columns([1, 2], gap="large")
with left:
    with st.form("new-ticket", clear_on_submit=True):
        st.subheader("New support request")
        message = st.text_area("How can we help?", max_chars=settings.max_message_chars)
        submit = st.form_submit_button("Start conversation", type="primary")
    if submit:
        if not message.strip():
            st.warning("Enter a message first.")
        elif created := api_request("POST", CUSTOMER_TICKETS, headers, body={"message": message}):
            st.session_state.open_ticket = created["ticket_id"]
            st.session_state.customer_offset = 0

    st.subheader("Your tickets")
    page = api_request(
        "GET",
        CUSTOMER_TICKETS,
        headers,
        params={"offset": st.session_state.get("customer_offset", 0)},
    )
    selected = pick_ticket(page, offset_key="customer_offset") if page is not None else None

with right:
    if selected:
        render_ticket(selected)
