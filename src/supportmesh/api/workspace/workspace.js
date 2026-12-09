const $ = (selector, root = document) => root.querySelector(selector);
const pages = ["playground", "overview", "conversations"];
const standalone = new URLSearchParams(location.search).get("view") === "chat";
const customerPath = "/customer/tickets";
const staffPath = "/staff/tickets";
const dashboardPath = "/staff/dashboard";
const activeStatuses = ["queued", "processing"];
const handoffStatuses = ["escalated", "failed"];
const statusNames = {
  queued: "In queue", processing: "Agent working", pending_approval: "Awaiting lead approval",
  escalated: "With support", failed: "Needs staff review", resolved: "Resolved",
};
const actionNames = {issue_refund: "Refund", issue_credit: "Goodwill credit", cancel_order: "Cancel order"};
const customer = {headers: null, id: null, ticket: null, sending: false, refreshing: false, next: null};
const staff = {headers: null, dashboard: null, id: null, offset: 0, next: null};
let accessMode;
let section = "playground";
let listRequest = 0;
let detailRequest = 0;

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function button(text, onClick, style = "secondary") {
  const node = element("button", text, "button " + style);
  node.type = "button";
  node.addEventListener("click", onClick);
  return node;
}

function message(role, text, staffView = false) {
  const labels = {assistant: "ShopNest Support", staff: "Support specialist", customer: staffView ? "Customer" : "You"};
  const node = element("article", undefined, "message " + role);
  const body = element("p");
  if (role === "assistant") {
    // Render emphasis from the agent without interpreting any message as HTML.
    const parts = text.split(/(\*\*[^*\n]+\*\*)/g);
    for (const part of parts) {
      body.append(part.startsWith("**") && part.endsWith("**") && part.length > 4
        ? element("strong", part.slice(2, -2)) : part);
    }
  } else {
    body.textContent = text;
  }
  node.append(element("span", labels[role]), body);
  return node;
}

function status(ticket, staffView = false) {
  if (ticket.status === "resolved" && ticket.conversation?.reply_to) {
    return staffView ? "Waiting for customer" : "Waiting for your reply";
  }
  return statusNames[ticket.status] || ticket.status;
}

async function api(path, headers, method = "GET", body) {
  const response = await fetch("/v1" + path, {
    method,
    headers: body ? {...headers, "Content-Type": "application/json"} : headers,
    body: body ? JSON.stringify(body) : undefined,
    cache: "no-store",
    credentials: "omit",
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(typeof data.detail === "string" ? data.detail : "Request failed (" + response.status + ").");
  }
  return data;
}

function showError(selector, error) {
  const node = $(selector);
  node.hidden = !error;
  node.textContent = error ? (error.message || String(error)) : "";
}

async function readiness() {
  const indicator = $("#api-state");
  let ready = false;
  try {
    ready = (await api("/ready")).status === "ready";
  } catch {
    // A running HTTP process alone does not establish database readiness.
  }
  indicator.textContent = ready ? "API ready" : "API unavailable";
  indicator.dataset.ready = String(ready);
  return ready;
}

const dialog = $("#access-dialog");
const accessSecret = $("#access-secret");

function openAccess(mode) {
  accessMode = mode;
  const staffMode = mode === "staff";
  $("#access-title").textContent = staffMode ? "Connect staff access" : "Connect a sandbox customer";
  $("#access-description").textContent = staffMode
    ? "Use a configured worker or lead credential."
    : "Use a sandbox customer key to open your test conversations.";
  $("#access-type").hidden = !staffMode;
  $("#access-type-label").hidden = !staffMode;
  accessSecret.value = "";
  showError("#access-error");
  dialog.showModal();
  accessSecret.focus();
}

$("#cancel-access").addEventListener("click", () => dialog.close());
dialog.addEventListener("close", () => { accessSecret.value = ""; });

$("#access-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const mode = accessMode;
  const submit = $("button[type=submit], .primary", event.currentTarget);
  const header = mode === "staff" ? $("#access-type").value : "X-Customer-Key";
  const headers = {[header]: accessSecret.value.trim()};
  submit.disabled = true;
  $("#cancel-access").disabled = true;
  showError("#access-error");
  try {
    if (mode === "staff") {
      staff.dashboard = await api(dashboardPath, headers);
      staff.headers = headers;
      $("#staff-access").textContent = staff.dashboard.staff_id + " · Sign out";
    } else {
      const history = await api(customerPath, headers);
      customer.headers = headers;
      populateHistory(history);
      $("#chat-access").textContent = "Disconnect";
      renderChat();
    }
    dialog.close();
    if (mode === "staff") showPage();
    if (mode === "customer") $("#chat-input").focus();
  } catch (error) {
    showError("#access-error", error);
  } finally {
    submit.disabled = false;
    $("#cancel-access").disabled = false;
  }
});

dialog.addEventListener("cancel", (event) => {
  if ($("#cancel-access").disabled) event.preventDefault();
});

$("#chat-access").addEventListener("click", () => {
  if (!customer.headers) {
    openAccess("customer");
    return;
  }
  customer.headers = null;
  customer.next = null;
  $("#chat-access").textContent = "Connect";
  $("#customer-history").replaceChildren(new Option("Connect to see conversations", ""));
  $("#customer-history").disabled = true;
  newTest();
});

$("#staff-access").addEventListener("click", () => {
  if (!staff.headers) {
    openAccess("staff");
    return;
  }
  Object.assign(staff, {headers: null, dashboard: null, id: null, offset: 0, next: null});
  $("#staff-access").textContent = "Staff sign in";
  $("#ticket-query").value = "";
  $("#ticket-list").replaceChildren();
  renderTicketDetail();
  showPage();
});

function populateHistory(page, append = false) {
  const selector = $("#customer-history");
  if (!append) selector.replaceChildren(new Option("Select a conversation", ""));
  const known = new Set(Array.from(selector.options, (option) => option.value));
  for (const item of page.tickets) {
    if (!known.has(item.ticket_id)) {
      selector.add(new Option(item.subject + " · " + item.ticket_id, item.ticket_id));
    }
  }
  customer.next = page.next_offset;
  $("#older-conversations").hidden = customer.next === null;
  selector.value = customer.id || "";
  selector.disabled = customer.sending;
}

function renderChat(error, optimistic) {
  const transcript = $("#transcript");
  const ticket = customer.ticket;
  const sending = customer.sending;
  const keepPosition = transcript.scrollHeight - transcript.scrollTop - transcript.clientHeight > 60;
  const previousPosition = transcript.scrollTop;
  transcript.replaceChildren(message("assistant", "Hi! How can I help with your order?"));
  for (const entry of ticket?.conversation.messages || []) {
    transcript.append(message(entry.role, entry.text));
  }
  if (optimistic) transcript.append(message("customer", optimistic));
  transcript.scrollTop = keepPosition && !optimistic ? previousPosition : transcript.scrollHeight;
  const indicator = $("#chat-state");
  indicator.textContent = error || (sending ? "Sending…" : ticket ? status(ticket) + " · " + ticket.ticket_id
    : customer.id ? "Opening conversation…" : customer.headers ? "Ready for your message." : "Connect a sandbox customer to start.");
  indicator.dataset.error = String(Boolean(error));
  const waiting = customer.id && !ticket;
  const closed = ticket && !ticket.conversation.reply_to;
  const working = ticket && (activeStatuses.includes(ticket.status) || ticket.status === "pending_approval");
  const locked = Boolean(sending || waiting || closed);
  $("#chat-input").disabled = locked;
  $("#chat-input").placeholder = working ? "Waiting for a reply…"
    : closed ? "Start a new chat to continue" : "Write a message…";
  $(".send").disabled = locked;
  $("#chat-access").disabled = sending;
  $("#new-test").disabled = sending;
  $("#customer-history").disabled = sending || !customer.headers;
  $("#older-conversations").hidden = customer.next === null;
  $("#chat-prompts").hidden = !standalone || Boolean(customer.id) || sending;
}

function newTest() {
  customer.id = null;
  customer.ticket = null;
  $("#customer-history").value = "";
  $("#chat-input").value = "";
  renderChat();
}

async function refreshChat() {
  const {headers, id} = customer;
  if (!headers || !id || customer.refreshing || customer.sending) return;
  customer.refreshing = true;
  try {
    const ticket = await api(customerPath + "/" + encodeURIComponent(id), headers);
    if (customer.headers === headers && customer.id === id && !customer.sending) {
      if (JSON.stringify(ticket) !== JSON.stringify(customer.ticket)) {
        customer.ticket = ticket;
        renderChat();
      } else if ($("#chat-state").dataset.error === "true") {
        renderChat();
      }
    }
  } catch (error) {
    if (customer.headers === headers && customer.id === id && !customer.sending) renderChat(error.message);
  } finally {
    customer.refreshing = false;
  }
}

$("#new-test").addEventListener("click", () => {
  newTest();
  $("#chat-input").focus();
});

for (const scenario of document.querySelectorAll("[data-prompt]")) {
  const fillPrompt = () => {
    if ($("#chat-input").disabled && !customer.sending) newTest();
    if (!customer.sending) {
      $("#chat-input").value = scenario.dataset.prompt;
      $("#chat-input").focus();
    }
  };
  scenario.addEventListener("click", fillPrompt);
  if (standalone) $("#chat-prompts").append(button($("strong", scenario).textContent, fillPrompt));
}

$("#customer-history").addEventListener("change", (event) => {
  customer.id = event.target.value || null;
  customer.ticket = null;
  $("#chat-input").value = "";
  renderChat();
  refreshChat();
});

$("#older-conversations").addEventListener("click", async (event) => {
  const {headers, next} = customer;
  if (!headers || next === null) return;
  const control = event.currentTarget;
  control.disabled = true;
  try {
    const page = await api(customerPath + "?offset=" + next, headers);
    if (customer.headers === headers && customer.next === next) populateHistory(page, true);
  } catch (error) {
    if (customer.headers === headers) renderChat(error.message);
  } finally {
    control.disabled = false;
  }
});

$("#chat-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const input = $("#chat-input");
  const text = input.value.trim();
  if (!text || customer.sending || input.disabled) return;
  if (!customer.headers) {
    openAccess("customer");
    return;
  }
  const headers = customer.headers;
  const ticket = customer.ticket;
  const ticketURL = ticket ? customerPath + "/" + encodeURIComponent(ticket.ticket_id) : customerPath;
  const body = ticket ? {message: text, reply_to: ticket.conversation.reply_to} : {message: text};
  customer.sending = true;
  renderChat(null, text);
  let errorText;
  try {
    const result = await api(ticket ? ticketURL + "/conversation" : ticketURL, headers, "POST", body);
    customer.id = result.ticket_id;
    customer.ticket = {
      status: result.status,
      ticket_id: result.ticket_id,
      conversation: {messages: [...(ticket?.conversation.messages || []), {role: "customer", text}], reply_to: null},
    };
    input.value = "";
    if (!ticket) {
      api(customerPath, headers).then((history) => {
        if (customer.headers === headers) populateHistory(history);
      }).catch(() => {});
    }
  } catch (error) {
    errorText = error.message;
  } finally {
    customer.sending = false;
    renderChat(errorText);
    if (!errorText) refreshChat();
  }
});

function renderOverview(dashboard, ready, recent) {
  const container = $("#overview-body");
  container.replaceChildren(element("h2", "Support operations"));
  const metrics = element("div", undefined, "metrics");
  const figures = [["Service", ready ? "Ready" : "Unavailable"]];
  if (dashboard) {
    figures.push(["Open assigned handoffs", dashboard.workers.reduce((sum, worker) => sum + worker.open_tickets, 0)]);
    if (dashboard.role === "lead") figures.push(["Unassigned handoffs", dashboard.unassigned], ["Pending approvals", dashboard.pending_approvals]);
  }
  for (const [label, value] of figures) {
    const metric = element("div", undefined, "metric");
    metric.append(element("strong", String(value ?? "—")), element("span", label));
    metrics.append(metric);
  }
  container.append(metrics);
  if (!dashboard) {
    container.append(button("Staff sign in", () => openAccess("staff"), "primary"));
    return;
  }
  container.append(element("h3", dashboard.role === "lead" ? "Worker availability" : "Your availability"));
  const list = element("ul", undefined, "workers");
  for (const worker of dashboard.workers) {
    const row = element("li", worker.id + " · " + (worker.available ? "Available" : "Away") + " · " + worker.open_tickets + " open");
    if (worker.oldest_at) row.append(element("div", "Oldest open ticket " + date(worker.oldest_at), "meta"));
    list.append(row);
  }
  if (!dashboard.workers.length) list.append(element("li", "No workers configured."));
  container.append(list);
  if (dashboard.role === "worker" && dashboard.workers.length) {
    const available = dashboard.workers[0].available;
    container.append(button(available ? "Pause new handoffs" : "Accept new handoffs", (event) =>
      staffMutation(event.currentTarget, "/staff/availability", "PUT", {available: !available}, loadOverview)));
  }
  const activity = element("div", undefined, "recent-activity");
  activity.append(element("h3", "Recent conversations"));
  for (const ticket of recent.tickets) {
    const row = button(ticket.subject, () => {
      staff.id = ticket.ticket_id;
      location.hash = "conversations";
    }, "quiet");
    row.append(element("small", status(ticket, true) + " · " + date(ticket.created_at), "meta"));
    activity.append(row);
  }
  if (!recent.tickets.length) activity.append(element("p", "No conversations to show.", "meta"));
  container.append(activity);
}

async function loadOverview() {
  const headers = staff.headers;
  try {
    const [ready, dashboard, recent] = await Promise.all([
      readiness(), headers ? api(dashboardPath, headers) : null,
      headers ? api(staffPath + "?view=all&limit=6", headers) : null,
    ]);
    if (headers === staff.headers && section === "overview") {
      staff.dashboard = dashboard;
      renderOverview(dashboard, ready, recent);
    }
  } catch (error) {
    if (headers === staff.headers && section === "overview") showError("#workspace-error", error);
  }
}

function date(value) {
  return new Date(value).toLocaleString(undefined, {dateStyle: "medium", timeStyle: "short"});
}

async function loadQueue() {
  const headers = staff.headers;
  if (!headers) return;
  const request = ++listRequest;
  const view = $("#queue-filter").value;
  const query = $("#ticket-query").value.trim();
  const params = new URLSearchParams({view, offset: staff.offset, limit: 20});
  if (query) params.set("ticket_id", query);
  try {
    const data = await api(staffPath + "?" + params, headers);
    if (request !== listRequest || headers !== staff.headers) return;
    staff.next = data.next_offset;
    $("#previous-page").disabled = staff.offset === 0;
    $("#next-page").disabled = staff.next === null;
    const list = $("#ticket-list");
    list.replaceChildren();
    for (const item of data.tickets) {
      const row = element("button", undefined, "ticket-row");
      row.type = "button";
      row.dataset.ticket = item.ticket_id;
      if (item.ticket_id === staff.id) row.setAttribute("aria-current", "true");
      row.append(element("strong", item.subject), element("small",
        item.ticket_id + " · " + status(item) + " · " + (item.assignee_id || "Unassigned"), "meta"));
      row.addEventListener("click", () => loadTicket(item.ticket_id));
      list.append(row);
    }
    if (!data.tickets.length) list.append(element("p", "No conversations in this view.", "empty"));
  } catch (error) {
    if (request === listRequest && headers === staff.headers) showError("#workspace-error", error);
  }
}

function labeledControl(form, name, control) {
  const label = element("label", name, "meta");
  control.id = name.toLowerCase().replaceAll(" ", "-");
  label.htmlFor = control.id;
  form.append(label, control);
}

async function staffMutation(target, path, method, body, update) {
  const headers = staff.headers;
  if (!headers) return;
  const controls = target.elements ? Array.from(target.elements) : [target];
  const disabled = controls.filter((control) => !control.disabled);
  disabled.forEach((control) => { control.disabled = true; });
  showError("#workspace-error");
  try {
    await api(path, headers, method, body);
    if (headers === staff.headers) await update();
  } catch (error) {
    if (headers === staff.headers) showError("#workspace-error", error);
  } finally {
    disabled.forEach((control) => { control.disabled = false; });
  }
}

function renderTicketDetail(ticket) {
  const panel = $("#ticket-detail");
  panel.replaceChildren();
  if (!ticket) {
    panel.append(element("p", "Select a ticket to open the conversation."));
    return;
  }
  const details = element("div", undefined, "detail-stack");
  const title = element("div");
  title.append(element("h2", ticket.subject), element("p",
    ticket.ticket_id + " · " + status(ticket, true) + " · " + ticket.customer_id, "meta"));
  details.append(title, button("Refresh ticket", () => loadTicket(ticket.ticket_id)));
  if (ticket.escalation_reason && handoffStatuses.includes(ticket.status)) {
    details.append(element("p", ticket.escalation_reason));
  }
  const transcript = element("div", undefined, "transcript");
  transcript.tabIndex = 0;
  transcript.setAttribute("aria-label", "Ticket transcript");
  transcript.setAttribute("role", "region");
  for (const entry of ticket.conversation.messages) transcript.append(message(entry.role, entry.text, true));
  details.append(transcript);
  const path = staffPath + "/" + encodeURIComponent(ticket.ticket_id);
  const reload = async () => {
    await loadQueue();
    if (staff.id === ticket.ticket_id && section === "conversations") await loadTicket(ticket.ticket_id);
  };
  if (handoffStatuses.includes(ticket.status) && staff.dashboard.role === "lead") {
    const form = element("form", undefined, "control-form");
    const select = element("select");
    select.add(new Option("Unassigned", ""));
    for (const worker of staff.dashboard.workers) select.add(new Option(worker.id, worker.id));
    select.value = ticket.assignee_id || "";
    labeledControl(form, "Assigned worker", select);
    form.append(element("button", "Save assignment", "button secondary"));
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      staffMutation(form, path + "/assignment", "PUT", {assignee_id: select.value || null}, reload);
    });
    details.append(form);
  }
  if (handoffStatuses.includes(ticket.status) && ticket.conversation.reply_to) {
    const form = element("form", undefined, "control-form");
    const reply = element("textarea");
    reply.required = true;
    reply.maxLength = 2000;
    reply.rows = 3;
    labeledControl(form, "Reply to customer", reply);
    const actions = element("div", undefined, "actions");
    const send = element("button", "Send reply", "button primary");
    const resolve = element("button", "Reply and resolve", "button secondary");
    actions.append(send, resolve);
    form.append(actions);
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      staffMutation(form, path + "/conversation", "POST",
        {message: reply.value.trim(), reply_to: ticket.conversation.reply_to, resolve: event.submitter === resolve}, reload);
    });
    details.append(form);
  }
  if (ticket.status === "pending_approval" && staff.dashboard.role === "lead") {
    details.append(approvalForm(ticket, reload));
  }
  if (ticket.records.length) {
    const history = element("details");
    history.append(element("summary", "Decision and action history"));
    const entries = element("ul", undefined, "records");
    for (const record of ticket.records) {
      const entry = element("li", record.event.replaceAll("_", " ") + " · " + date(record.created_at), "meta");
      const payload = record.payload;
      if (Object.keys(payload).length) {
        const recordDetails = element("details");
        recordDetails.append(element("summary", "Details"), element("pre", JSON.stringify(payload, null, 2)));
        entry.append(recordDetails);
      }
      entries.append(entry);
    }
    history.append(entries);
    details.append(history);
  }
  panel.append(details);
}

function approvalForm(ticket, reload) {
  const form = element("form", undefined, "control-form");
  form.append(element("h3", "Review proposed action"));
  const request = ticket.approval_request;
  const proposed = request?.payload?.pending_action;
  const actions = proposed?.proposed_actions || [];
  if (!actions.length) {
    form.append(element("p", "The proposed action is unavailable. Refresh the ticket to check again."));
    return form;
  }
  for (const action of actions) {
    const amount = Number.isInteger(action.amount_paise) && action.amount_paise > 0
      ? " · " + new Intl.NumberFormat("en-IN", {style: "currency", currency: "INR"}).format(action.amount_paise / 100)
      : "";
    const order = action.order_id ? " · Order " + action.order_id : "";
    form.append(element("strong", (actionNames[action.type] || "Proposed action") + amount + order));
    if (action.reason) form.append(element("p", action.reason, "meta"));
  }
  const policyDocuments = proposed.evidence?.policy_documents;
  if (policyDocuments?.length) {
    form.append(element("p", "Policy documents · " + policyDocuments.join(", "), "meta"));
  }
  if (proposed.evidence && Object.keys(proposed.evidence).length) {
    const evidence = element("details");
    evidence.append(element("summary", "Approval evidence"), element("pre", JSON.stringify(proposed.evidence, null, 2)));
    form.append(evidence);
  }
  const note = element("input");
  note.maxLength = 1000;
  labeledControl(form, "Internal decision note", note);
  const controls = element("div", undefined, "actions");
  for (const [label, decision, style] of [
    ["Approve and continue", "approve", "primary"], ["Reject and escalate", "reject", "secondary"],
  ]) {
    const control = button(label, () => {
      staffMutation(form, "/tickets/" + encodeURIComponent(ticket.ticket_id) + "/approval",
        "POST", {decision, note: note.value, request_id: request.id}, reload);
    }, style);
    controls.append(control);
  }
  form.append(controls);
  form.addEventListener("submit", (event) => event.preventDefault());
  return form;
}

async function loadTicket(id) {
  const headers = staff.headers;
  const request = ++detailRequest;
  staff.id = id;
  showError("#workspace-error");
  $("#ticket-detail").replaceChildren(element("p", "Opening conversation…"));
  for (const row of document.querySelectorAll("[data-ticket]")) {
    if (row.dataset.ticket === id) row.setAttribute("aria-current", "true");
    else row.removeAttribute("aria-current");
  }
  try {
    const ticket = await api(staffPath + "/" + encodeURIComponent(id), headers);
    if (request === detailRequest && headers === staff.headers) renderTicketDetail(ticket);
  } catch (error) {
    if (request === detailRequest && headers === staff.headers) {
      renderTicketDetail();
      showError("#workspace-error", error);
    }
  }
}

function showPage() {
  const anchor = location.hash.slice(1);
  section = !standalone && pages.includes(anchor) ? anchor : "playground";
  for (const page of pages) $("#" + page).hidden = page !== section;
  for (const link of document.querySelectorAll("[data-page]")) {
    if (link.dataset.page === section) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  showError("#workspace-error");
  if (section === "overview") loadOverview();
  if (section === "playground") refreshChat();
  if (section === "conversations") {
    $("#queue-gate").hidden = Boolean(staff.headers);
    $("#queue").hidden = !staff.headers;
    $("#refresh-queue").hidden = !staff.headers;
    if (staff.headers) {
      const unassigned = $('#queue-filter option[value="unassigned"]');
      unassigned.hidden = staff.dashboard.role !== "lead";
      if (unassigned.hidden && $("#queue-filter").value === "unassigned") $("#queue-filter").value = "attention";
      loadQueue();
      if (staff.id) loadTicket(staff.id);
    } else {
      $("#queue-gate").replaceChildren(element("p", "Connect a staff account to review conversations."),
        button("Staff sign in", () => openAccess("staff"), "primary"));
    }
  }
}

$("#refresh-overview").addEventListener("click", () => {
  showError("#workspace-error");
  loadOverview();
});
$("#refresh-queue").addEventListener("click", () => {
  showError("#workspace-error");
  loadQueue();
});
$("#queue-filter").addEventListener("change", () => {
  staff.offset = 0;
  $("#ticket-query").value = "";
  showError("#workspace-error");
  loadQueue();
});
$("#ticket-search").addEventListener("submit", (event) => {
  event.preventDefault();
  staff.offset = 0;
  showError("#workspace-error");
  loadQueue();
});
$("#previous-page").addEventListener("click", () => {
  staff.offset = Math.max(0, staff.offset - 20);
  loadQueue();
});
$("#next-page").addEventListener("click", () => {
  if (staff.next !== null) {
    staff.offset = staff.next;
    loadQueue();
  }
});
window.addEventListener("hashchange", showPage);
$(".skip").addEventListener("click", (event) => {
  event.preventDefault();
  $("#main").focus();
});
document.body.classList.toggle("standalone", standalone);
if (standalone) {
  $(".page-heading h1").textContent = "ShopNest chat";
  $(".page-heading p").hidden = true;
  $("#new-test").textContent = "＋ New chat";
  $(".session h2").textContent = "Your conversations";
  $(".session p").hidden = true;
}
showPage();
renderChat();
if (!standalone) readiness();
setInterval(() => {
  if (document.hidden) return;
  if (section === "playground" && customer.ticket
      && (activeStatuses.includes(customer.ticket.status)
        || customer.ticket.status === "pending_approval"
        || handoffStatuses.includes(customer.ticket.status))) refreshChat();
  if (section === "playground" && customer.id && !customer.ticket) refreshChat();
}, 4000);
setInterval(() => {
  if (document.hidden || standalone) return;
  if (section === "overview") loadOverview();
  else readiness();
}, 20000);
