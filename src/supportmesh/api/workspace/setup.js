const $ = (selector) => document.querySelector(selector);
const steps = ["agent", "resources", "tools", "test"];
const tools = {lookup_order: "Order lookup", get_shipment_status: "Shipment tracking"};
const api = "/v1/drafts";
const storageKey = "supportmesh-draft-key";
let accessKey = sessionStorage.getItem(storageKey) || "";
let workspace;
let busy = false;
let editing = null;
let retryAt = 0;
let cooldown;

async function request(path, {method = "GET", body, key = accessKey} = {}) {
  const headers = key ? {Authorization: "Bearer " + key} : {};
  if (body) headers["Content-Type"] = "application/json";
  const response = await fetch(api + path, {method, headers, body: body && JSON.stringify(body)});
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(typeof data.detail === "string" ? data.detail : "Check your input and try again.");
    error.status = response.status;
    error.retryAfter = Number(response.headers.get("Retry-After")) || 60;
    if (!data.detail) error.message = "The workspace service is unavailable. Try again shortly.";
    throw error;
  }
  return data;
}

function showStatus(message = "", error = false) {
  const element = workspace ? $("#notice") : $("#access-status");
  element.textContent = message;
  element.hidden = !message;
  element.classList.toggle("error", error);
}

function showPage() {
  const hash = location.hash.slice(1);
  const step = steps.includes(hash) ? hash : "agent";
  const signIn = hash === "sign-in";
  $("#access").hidden = Boolean(workspace);
  $("#studio").hidden = !workspace;
  $("#sign-out").hidden = !workspace;
  $("#signup-form").hidden = signIn;
  $("#signin-form").hidden = !signIn;
  $("#access-title").textContent = signIn ? "Open your workspace" : "Create a workspace";
  $("#access-copy").textContent = signIn ? "Sign in with the key you saved when you created your workspace."
    : "Set up and test your own support agent with fictional data.";
  $("#access-switch").href = signIn ? "#sign-up" : "#sign-in";
  $("#access-switch").textContent = signIn ? "Create a workspace" : "Already have a workspace key? Sign in";
  for (const id of steps) {
    $("#" + id).hidden = id !== step;
    const link = $('[data-step="' + id + '"]');
    if (id === step) link.setAttribute("aria-current", "step");
    else link.removeAttribute("aria-current");
  }
}

function button(label, onClick, className = "button secondary") {
  const element = document.createElement("button");
  element.type = "button";
  element.className = className;
  element.textContent = label;
  element.addEventListener("click", onClick);
  return element;
}

function resetResource() {
  editing = null;
  $("#resource-form").reset();
  $("#save-resource").textContent = "Add resource";
  $("#cancel-edit").hidden = true;
  $("#save-resource").disabled = workspace.draft.resources.length >= 12;
}

function renderDraft() {
  const draft = workspace.draft;
  $("#studio-name").textContent = workspace.workspace_name;
  $("#agent-name").value = draft.agent_name;
  $("#agent-tone").value = draft.tone;
  for (const checkbox of document.querySelectorAll('[name="tool"]')) {
    checkbox.checked = draft.tools.includes(checkbox.value);
  }
  const items = draft.resources.map((resource, index) => {
    const row = document.createElement("li");
    const title = document.createElement("strong");
    title.textContent = resource.question;
    const answer = document.createElement("p");
    answer.textContent = resource.answer;
    const actions = document.createElement("div");
    actions.className = "form-actions";
    actions.append(button("Edit", () => {
      if (busy) return;
      editing = index;
      $("#resource-question").value = resource.question;
      $("#resource-answer").value = resource.answer;
      $("#save-resource").textContent = "Save resource";
      $("#save-resource").disabled = false;
      $("#cancel-edit").hidden = false;
      $("#resource-question").focus();
    }), button("Remove", () => action(async () => {
      await save({resources: draft.resources.filter((_, position) => index !== position)});
      resetResource();
      showStatus("Resource removed.");
    })));
    row.append(title, answer, actions);
    return row;
  });
  $("#resource-list").replaceChildren(...items);
  $("#test-limit").textContent = workspace.tests_per_minute;
  $("#need-resource").hidden = draft.resources.length > 0;
  $("#test-form").hidden = draft.resources.length === 0;
  const prompts = [];
  if (draft.resources.length) prompts.push(["Try first FAQ", draft.resources[0].question]);
  if (draft.tools.includes("lookup_order")) prompts.push(["Look up sample order", "What is in order DEMO-1001?"]);
  if (draft.tools.includes("get_shipment_status")) prompts.push(["Track sample order", "Track DEMO-1001"]);
  $("#test-examples").replaceChildren(...prompts.map(([label, question]) =>
    button(label, () => {
      $("#test-question").value = question;
      $("#test-question").focus();
    })
  ));
  updateTestButton();
}

function updateTestButton() {
  const seconds = Math.max(0, Math.ceil((retryAt - Date.now()) / 1000));
  $("#run-test").disabled = seconds > 0 || busy;
  $("#run-test").textContent = seconds ? "Retry in " + seconds + "s" : "Run test";
  if (!seconds) {
    clearInterval(cooldown);
    cooldown = undefined;
  }
}

function enter(data, key, newlyCreated) {
  workspace = data;
  accessKey = key;
  sessionStorage.setItem(storageKey, key);
  $("#access-status").hidden = true;
  $("#signin-form").reset();
  $("#signup-form").reset();
  $("#key-panel").hidden = !newlyCreated;
  $("#new-key").value = newlyCreated ? key : "";
  $("#test-result").hidden = true;
  $("#reload-draft").hidden = true;
  resetResource();
  renderDraft();
  if (newlyCreated || !steps.includes(location.hash.slice(1))) {
    history.replaceState(null, "", "#agent");
  }
  showPage();
}

async function save(fields) {
  workspace = await request("/current", {method: "PUT", body: {...workspace.draft, ...fields}});
  $("#test-result").hidden = true;
  renderDraft();
}

async function action(task, form) {
  if (busy) return;
  busy = true;
  $("#sign-out").disabled = true;
  const submit = form?.querySelector('[type="submit"]');
  if (submit) submit.disabled = true;
  showStatus();
  $("#reload-draft").hidden = true;
  try {
    await task();
  } catch (error) {
    if (workspace && error.status === 409 && error.message.includes("Reload")) {
      $("#reload-draft").hidden = false;
    }
    showStatus(error.message, true);
  } finally {
    busy = false;
    $("#sign-out").disabled = false;
    if (submit) submit.disabled = false;
    if (workspace) $("#save-resource").disabled = editing === null && workspace.draft.resources.length >= 12;
    updateTestButton();
  }
}

function submit(selector, handler) {
  const form = $(selector);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    action(handler, form);
  });
}

submit("#signup-form", async () => {
  const data = await request("", {method: "POST", body: {workspace_name: $("#workspace-name").value}});
  const {access_key, ...created} = data;
  enter(created, access_key, true);
});
submit("#signin-form", async () => {
  const key = $("#workspace-key").value.trim();
  enter(await request("/current", {key}), key, false);
});
submit("#agent-form", async () => {
  await save({agent_name: $("#agent-name").value, tone: $("#agent-tone").value});
  location.hash = "resources";
  showStatus("Agent settings saved.");
});
submit("#resource-form", async () => {
  const resources = workspace.draft.resources.slice();
  const entry = {question: $("#resource-question").value, answer: $("#resource-answer").value};
  resources[editing ?? resources.length] = entry;
  await save({resources});
  resetResource();
  showStatus("Knowledge resource saved.");
});
submit("#tools-form", async () => {
  await save({tools: Array.from(document.querySelectorAll('[name="tool"]:checked'), (input) => input.value)});
  location.hash = "test";
  showStatus("Tool settings saved.");
});
submit("#test-form", async () => {
  showStatus("Running test…");
  try {
    const result = await request("/current/test", {method: "POST", body: {question: $("#test-question").value}});
    $("#reply-title").textContent = workspace.draft.agent_name;
    $("#test-mode").textContent = result.mode === "local_model" ? "Local model" : "Offline preview";
    $("#reply-text").textContent = result.reply;
    const evidence = [
      ...result.sources.map((source) => "Knowledge · " + source),
      ...result.tools_used.map((used) => "Tool · " + tools[used]),
    ];
    $("#test-evidence").replaceChildren(...(evidence.length ? evidence : ["No relevant evidence"]).map((value) => {
      const item = document.createElement("li");
      item.textContent = value;
      return item;
    }));
    $("#test-result").hidden = false;
    showStatus();
  } catch (error) {
    if (error.status === 429) {
      retryAt = Date.now() + error.retryAfter * 1000;
      clearInterval(cooldown);
      cooldown = setInterval(updateTestButton, 1000);
    }
    throw error;
  }
});

$("#cancel-edit").addEventListener("click", resetResource);
$("#example-resource").addEventListener("click", () => {
  $("#resource-question").value = "What is your return window?";
  $("#resource-answer").value = "Unused items can be returned within 45 days of delivery.";
  $("#resource-question").focus();
});
$("#close-key").addEventListener("click", () => {
  $("#new-key").value = "";
  $("#key-panel").hidden = true;
  $('[data-step="agent"]').focus();
});
$("#copy-key").addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText($("#new-key").value);
    showStatus("Workspace key copied.");
  } catch {
    $("#new-key").select();
    showStatus("Copy the selected key to save it.");
  }
});
$("#reload-draft").addEventListener("click", () => action(async () => {
  workspace = await request("/current");
  resetResource();
  renderDraft();
  showStatus("Latest draft loaded.");
}));
$("#sign-out").addEventListener("click", () => {
  showStatus();
  workspace = undefined;
  accessKey = "";
  sessionStorage.removeItem(storageKey);
  $("#key-panel").hidden = true;
  $("#new-key").value = "";
  $("#agent-form").reset();
  $("#resource-form").reset();
  $("#tools-form").reset();
  $("#test-form").reset();
  $("#resource-list").replaceChildren();
  $("#test-examples").replaceChildren();
  $("#reply-title").textContent = "";
  $("#reply-text").textContent = "";
  $("#test-evidence").replaceChildren();
  retryAt = 0;
  updateTestButton();
  location.hash = "sign-in";
  showPage();
});
window.addEventListener("hashchange", showPage);

if (accessKey) {
  try {
    enter(await request("/current"), accessKey, false);
  } catch (error) {
    if (error.status === 401) sessionStorage.removeItem(storageKey);
    accessKey = "";
    showPage();
    showStatus(error.message, true);
  }
} else {
  showPage();
  showStatus();
}
