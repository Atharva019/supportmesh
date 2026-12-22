const $ = (selector) => document.querySelector(selector);
const steps = ["agent", "resources", "tools", "test"];
const tools = {lookup_order: "Order lookup", get_shipment_status: "Shipment tracking"};
let documents = [];
let replacement;
let usage;
let resetTimer;
const sessions = new BroadcastChannel("supportmesh-visitors");
sessions.onmessage = () => location.reload();
const drafts = "/drafts/current";
const docs = drafts + "/documents";
let workspace;
let busy = false;
let editing = null;
let retryAt = 0;
let cooldown;

async function request(path, {method="GET",body,headers={}}={}) {
  const raw = headers["Content-Type"];
  if (body && !raw) headers["Content-Type"] = "application/json";
  headers["X-SupportMesh"] = "1";
  const response = await fetch("/v1"+path,{method,headers,cache:"no-store",
    body: raw ? body : JSON.stringify(body)});
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(typeof data.detail === "string" ? data.detail : "Check your input and try again.");
    error.status = response.status;
    error.retryAfter = Number(response.headers.get("Retry-After")) || 60;
    if (!data.detail) error.message = "The workspace service is unavailable. Try again shortly.";
    if (error.status === 401 && workspace) {
      history.replaceState(null,"","/demo#sign-in");
      location.reload();
    }
    throw error;
  }
  return data;
}

function showStatus(message = "", error = false) {
  const element = !workspace ? $("#access-status") : $("#demo").hidden ? $("#notice") : $("#chat-status");
  element.textContent = message;
  element.hidden = !message;
  element.classList.toggle("error", error);
}

function showPage() {
  const hash = location.hash.slice(1);
  const step = steps.includes(hash) ? hash : !hash && location.pathname === "/setup" ? "agent" : "demo";
  const signIn = hash === "sign-in";
  $("#access").hidden = Boolean(workspace);
  $("#studio").hidden = !workspace || step === "demo";
  $("#demo").hidden = !workspace || step !== "demo";
  $("#sign-out").hidden = $("#switch-view").hidden = $("#usage").hidden = !workspace;
  $("#switch-view").href = step === "demo" ? "#agent" : "#demo";
  $("#switch-view").textContent = step === "demo" ? "Build your own agent" : "Chat with ShopNest";
  $("#access-title").textContent = signIn ? "Welcome back" : "Try the agent";
  $("#access-copy").textContent = signIn ? "Sign in to chat or open your private agent."
    : "Create an account to ask ShopNest questions or build your own support agent.";
  $("#password").autocomplete = signIn ? "current-password" : "new-password";
  $("#access-submit").textContent = signIn ? "Sign in" : "Create account and chat";
  $("#access-switch").href = signIn ? "#sign-up" : "#sign-in";
  $("#access-switch").textContent = signIn ? "Create an account" : "Already have an account? Sign in";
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
  const ready = Boolean(draft.resources.length || documents.length || draft.tools.length);
  $("#need-resource").hidden = ready;
  $("#test-form").hidden = !ready;
  $("#import").hidden = Boolean(draft.revision || documents.length);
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
  const seconds = Math.max(0,Math.ceil((retryAt-Date.now())/1000));
  const blocked = seconds > 0 || busy || !usage || !usage.remaining || !usage.shared_remaining;
  $("#run-test").disabled = $("#send").disabled = blocked;
  for (const choice of document.querySelectorAll("[data-ask]")) choice.disabled = blocked;
  $("#run-test").textContent = seconds ? "Retry in " + seconds + "s" : "Run test";
  $("#send").textContent = seconds ? seconds + "s" : "Send";
  if (!seconds && cooldown) {
    clearInterval(cooldown);
    cooldown = undefined;
    retryAt = 0;
    if (!busy) showStatus();
  }
}

function displayBalance() {
  const seconds = Math.ceil((Date.parse(usage.resets_at)-Date.now())/1000);
  $("#balance").textContent = usage.remaining + " of " + usage.limit + " questions remaining today";
  const reason = !usage.shared_remaining ? "Shared demo limit reached" : !usage.remaining ? "Daily limit reached" : "";
  const duration = [Math.floor(seconds/3600), Math.floor(seconds/60)%60, seconds%60]
    .map(n=>String(n).padStart(2,"0")).join(":");
  $("#reset-time").textContent = reason ? reason + " · Resets in " + duration : "Resets at midnight IST";
  if (seconds <= 0) {
    clearInterval(resetTimer);
    refreshUsage().catch(error=>showStatus(error.message,true));
  }
  updateTestButton();
}

async function refreshUsage() {
  usage = await request("/usage");
  clearInterval(resetTimer);
  resetTimer = setInterval(displayBalance,1000);
  displayBalance();
}

async function enter() {
  const [saved,files] = await Promise.all([request(drafts),request(docs),refreshUsage()]);
  workspace = saved;
  documents = files;
  $("#access-status").hidden = true;
  $("#signup-form").reset();
  $("#test-result").hidden = true;
  resetResource();
  renderDocuments();
  renderDraft();
  showPage();
}

async function save(fields) {
  workspace = await request(drafts, {method: "PUT", body: {...workspace.draft, ...fields}});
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

submit("#signup-form",async()=>{
  const signIn = location.hash === "#sign-in";
  await request(signIn ? "/auth/login" : "/auth/signup",{method:"POST",
    body:{email:$("#email").value.trim(), password:$("#password").value}});
  sessions.postMessage("signed-in");
  history.replaceState(null,"","#demo");
  await enter();
});
submit("#import-form",async()=>{
  await request("/drafts/claim",{method:"POST",body:{key:$("#legacy").value.trim()}});
  sessionStorage.removeItem("supportmesh-draft-key");
  $("#import-form").reset();
  await enter();
  showStatus("Workspace imported.");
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
async function ask(path,question) {
  try {
    return await request(path,{method:"POST",body:{question}});
  } catch (error) {
    if (error.status === 429 && error.retryAfter <= 60) {
      retryAt = Date.now()+error.retryAfter*1000;
      clearInterval(cooldown);
      cooldown = setInterval(updateTestButton,1000);
    }
    throw error;
  } finally {
    await refreshUsage().catch(error=>showStatus(error.message,true));
  }
}

function evidence(result) {
  return [
    ...result.citations.map(c=>"Knowledge · "+c.title+(c.page ? " · Page "+c.page : "")+" — "+c.excerpt),
    ...result.tools_used.map(used=>"Tool · "+tools[used]),
  ];
}

function node(tag,text,style="") {
  const element = document.createElement(tag);
  element.textContent = text;
  element.className = style;
  return element;
}

submit("#test-form",async()=>{
  showStatus("Checking your knowledge base…");
  $("#test-result").hidden = true;
  const result = await ask(drafts+"/test",$("#test-question").value);
  $("#reply-title").textContent = workspace.draft.agent_name;
  $("#test-mode").textContent = {local_model:"Local model",hosted_model:"Hosted model",offline:"Evidence lookup"}[result.mode];
  $("#reply-text").textContent = result.reply;
  const sources = evidence(result);
  $("#test-evidence").replaceChildren(...(sources.length ? sources : ["No relevant evidence"]).map(value=>node("li",value)));
  $("#test-result").hidden = false;
  showStatus();
});

// Keep only the topic in this tab. Never replay a transcript into policy search.
let delayedShipment = false;
submit("#chat-form",async()=>{
  if (retryAt>Date.now() || !usage?.remaining || !usage.shared_remaining) return;
  const question = $("#question").value.trim();
  if (!question) return;
  const log = $("#messages");
  log.append(node("article",question,"question"));
  log.scrollTop = log.scrollHeight;
  $("#question").value = "";
  showStatus("Checking ShopNest policies and order details…");
  const followUp = delayedShipment && /\b(demo-1001|transit|stuck|tracking|scans?|out for delivery|at the hub|unchanged|no updates?|hasn.t moved|credit|compensation)\b/i.test(question);
  const context = "Delayed delivery follow-up: ";
  const query = followUp && context.length + question.length <= 600 ? context + question : question;
  const result = await ask("/demo/chat",query);
  delayedShipment = /\b(late|delayed|delay|overdue)\b/i.test(query)
    && /\b(order|shipment|delivery|package|parcel|shipping|demo-1001)\b/i.test(query);
  const reply = node("article",result.reply,"answer");
  const sources = evidence(result);
  if (sources.length) {
    const details = node("details","");
    details.append(node("summary","View sources ("+sources.length+")"),...sources.map(value=>node("p",value)));
    reply.append(details);
  }
  log.append(reply);
  log.scrollTop = log.scrollHeight;
  showStatus();
  $("#question").focus();
});
for (const choice of document.querySelectorAll("[data-ask]")) {
  choice.onclick = ()=>{
    $("#question").value = choice.dataset.ask;
    $("#chat-form").requestSubmit();
  };
}

function resetDocument() {
  replacement = undefined;
  $("#document-form").reset();
  $("#save-doc").textContent = "Add policy";
  $("#cancel-doc").hidden = true;
}
function renderDocuments() {
  $("#documents").replaceChildren(...documents.map(doc=>{
    const row = node("li","");
    const actions = node("div","","form-actions");
    const content = node("pre","");
    content.hidden = true;
    actions.append(button("View",()=>action(async()=>{
      if (content.hidden) content.textContent = (await request(docs+"/"+doc.id)).body;
      content.hidden = !content.hidden;
    })),button("Replace",()=>{
      if (busy) return;
      resetDocument();
      replacement = doc.id;
      $("#doc-title").value = doc.title;
      $("#save-doc").textContent = "Replace policy";
      $("#cancel-doc").hidden = false;
      $("#doc-text").focus();
    }),button("Delete",()=>action(async()=>{
      if (!confirm("Delete “"+doc.title+"” and its searchable passages?")) return;
      await request(docs+"/"+doc.id,{method:"DELETE"});
      await reloadDocuments();
      showStatus("Policy removed.");
    })));
    row.append(node("strong",doc.title),node("small","Indexed · "+doc.passages+(doc.passages === 1 ? " passage" : " passages")),actions,content);
    return row;
  }));
}
async function reloadDocuments() {
  documents = await request(docs);
  resetDocument();
  $("#test-result").hidden = true;
  renderDocuments();
  renderDraft();
}
$("#cancel-doc").onclick = resetDocument;
$("#doc-file").onchange = ()=>{
  const file = $("#doc-file").files[0];
  if (file && !$("#doc-title").value) $("#doc-title").value = file.name.slice(0,120);
};
submit("#document-form",async()=>{
  const file = $("#doc-file").files[0];
  const text = $("#doc-text").value.trim();
  if (Boolean(text)===Boolean(file)) throw new Error("Paste text or select one file.");
  if (file && !/\.(txt|markdown|md|pdf)$/i.test(file.name)) throw new Error("Choose TXT, Markdown or PDF.");
  const type = file?.name.toLowerCase().endsWith(".pdf") ? "application/pdf" : "text/plain";
  showStatus("Indexing your policy…");
  await request(docs+(replacement ? "/"+replacement : ""),{method:replacement ? "PUT" : "POST",
    headers:{"Content-Type":type,"X-Document-Title":encodeURIComponent($("#doc-title").value)},body:file || text});
  await reloadDocuments();
  showStatus("Policy indexed. You can test it now.");
});

$("#cancel-edit").addEventListener("click", resetResource);
$("#example-resource").addEventListener("click", () => {
  $("#resource-question").value = "What is your return window?";
  $("#resource-answer").value = "Unused items can be returned within 45 days of delivery.";
  $("#resource-question").focus();
});
$("#reload-draft").addEventListener("click", () => action(async () => {
  workspace = await request(drafts);
  resetResource();
  renderDraft();
  showStatus("Latest draft loaded.");
}));
$("#sign-out").addEventListener("click",()=>action(async()=>{
  await request("/auth/logout",{method:"POST"});
  sessions.postMessage("signed-out");
  history.replaceState(null,"","/demo#sign-in");
  location.reload();
}));
window.addEventListener("hashchange",showPage);
window.addEventListener("pageshow",event=>{ if (event.persisted) location.reload(); });
window.addEventListener("focus",()=>{
  if (workspace && !busy) refreshUsage().catch(error=>showStatus(error.message,true));
});
try {
  await enter();
} catch (error) {
  showPage();
  showStatus(error.status===401 ? "" : error.message,true);
}
