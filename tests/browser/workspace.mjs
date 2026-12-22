import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {mkdtemp, readFile, rm, writeFile} from "node:fs/promises";
import {setTimeout as delay} from "node:timers/promises";

const origin = "http://127.0.0.1:18083";
const profile = await mkdtemp("/tmp/supportmesh-chrome-");
const chrome = spawn("google-chrome", [
  "--headless=new", "--no-sandbox", "--remote-debugging-port=0", "--disable-dev-shm-usage",
  "--disable-background-networking", "--no-first-run", "--no-default-browser-check",
  "--user-data-dir=" + profile, "about:blank",
], {stdio: "ignore"});
let chromeError;
chrome.on("error", (error) => { chromeError = error; });
const chromeClosed = new Promise((resolve) => chrome.once("close", resolve));
let ws;
try {
  let pages;
  for (let i = 0; i < 70; i++) {
    if (chromeError) throw chromeError;
    try {
      const [port] = (await readFile(profile + "/DevToolsActivePort", "utf8")).split("\n");
      pages = await (await fetch("http://127.0.0.1:" + port + "/json/list")).json();
      break;
    } catch { await delay(150); }
  }
  assert(pages?.length, "Chrome did not start");
  ws = new WebSocket(pages.find((page) => page.type === "page").webSocketDebuggerUrl);
  const pending = new Map();
  let sequence = 0;
  const exceptions = [];
  ws.addEventListener("message", (event) => {
    const data = JSON.parse(event.data);
    if (data.method === "Runtime.exceptionThrown") exceptions.push(data.params.exceptionDetails.text);
    if (!pending.has(data.id)) return;
    const {resolve, reject} = pending.get(data.id);
    pending.delete(data.id);
    if (data.error) reject(new Error(data.error.message));
    else resolve(data.result);
  });
  await new Promise((resolve, reject) => {
    ws.addEventListener("open", resolve, {once: true});
    ws.addEventListener("error", reject, {once: true});
  });
  function cdp(method, params = {}) {
    const id = ++sequence;
    return new Promise((resolve, reject) => {
      pending.set(id, {resolve, reject});
      ws.send(JSON.stringify({method, params, id}));
    });
  }
  async function run(fn, ...args) {
    const evaluation = await cdp("Runtime.evaluate", {
      expression: "(" + fn + ")(..." + JSON.stringify(args) + ")",
      returnByValue: true, awaitPromise: true,
    });
    if (evaluation.exceptionDetails) throw new Error(evaluation.exceptionDetails.exception?.description || evaluation.exceptionDetails.text);
    return evaluation.result.value;
  }
  async function until(fn, ...args) {
    for (let attempt = 0; attempt < 100; attempt++) {
      const result = await run(fn, ...args);
      if (result) return result;
      await delay(150);
    }
    const visible = await run(() => document.body.innerText);
    throw new Error("Timed out waiting for " + fn + " with " + JSON.stringify(args) + "\n" + visible);
  }
  const click = (selector) => run((s) => document.querySelector(s).click(), selector);
  async function signIn(selector, key) {
    await click(selector);
    await run((secret) => {
      document.querySelector("#access-secret").value = secret;
      document.querySelector("#access-form .primary").click();
    }, key);
    await until(() => !document.querySelector("#access-dialog").open);
  }
  async function send(text) {
    await run((message) => {
      document.querySelector("#chat-input").value = message;
      document.querySelector(".send").click();
    }, text);
  }
  await cdp("Runtime.enable");
  await cdp("Emulation.setDeviceMetricsOverride", {width: 1440, height: 920, deviceScaleFactor: 1, mobile: false});
  await cdp("Page.navigate", {url: origin + "/"});
  await until(() => document.querySelector("#hero-title"));
  assert.equal(await run(() => document.querySelector("#how-it-works li:last-child h3").textContent), "Test a reply");
  assert.equal(await run(() => document.querySelector("#about h2").textContent), "About SupportMesh");
  await click(".hero-actions .primary");
  await until(() => document.querySelector("#signup-form") && !document.querySelector("#access").hidden);
  async function submitText(field, value, form) {
    await run((selector, text, formSelector) => {
      document.querySelector(selector).value = text;
      document.querySelector(formSelector).requestSubmit();
    }, field, value, form);
  }
  const email = crypto.randomUUID()+"@example.org";
  const password = crypto.randomUUID();
  async function login(address = email) {
    await run((address,pw)=>{
      document.querySelector("#email").value = address;
      document.querySelector("#password").value = pw;
      document.querySelector("#signup-form").requestSubmit();
    },address,password);
    await until(()=> !document.querySelector("#demo")?.hidden && document.querySelector("#balance")?.textContent);
  }
  async function capture(name) {
    if (!process.env.SM_SCREENSHOTS) return;
    const shot = await cdp("Page.captureScreenshot",{format:"png",captureBeyondViewport:true});
    await writeFile("/tmp/sm-"+name+".png",Buffer.from(shot.data,"base64"));
  }
  await login(crypto.randomUUID()+"@example.org");
  await submitText("#question", "My order is 15 days late. What happened?", "#chat-form");
  await until(()=>document.querySelector("#messages .answer:last-child")?.textContent.includes("latest tracking"));
  await submitText("#question", "Still in transit", "#chat-form");
  await until(()=>document.querySelector("#messages .answer:last-child")?.textContent.includes("trace the parcel"));
  await submitText("#question", "I already tried that. No response.", "#chat-form");
  await until(()=>document.querySelector("#messages .answer:last-child")?.textContent.includes("seller to investigate"));
  await submitText("#question", "DEMO-1001", "#chat-form");
  await until(()=>document.querySelector("#messages .answer:last-child")?.textContent.includes("Parcel Post"));
  await click("#new-chat");
  assert.equal(await run(()=>document.querySelectorAll("#messages article").length),1);
  await submitText("#question", "What now?", "#chat-form");
  await until(()=>document.querySelector("#messages .answer:last-child")?.textContent.includes("enough information"));
  await click("#sign-out");
  await until(()=>document.querySelector("#access") && !document.querySelector("#access").hidden);
  await cdp("Page.navigate", {url: origin + "/demo"});
  await until(()=>location.hash !== "#sign-in" && document.querySelector("#signup-form") && !document.querySelector("#access").hidden);
  await login();
  await capture("desktop");
  assert.match(await run(()=>document.querySelector("#balance").textContent),/10 of 10/);
  await click("[data-ask]");
  await until(()=>document.querySelector("#messages details")?.textContent.includes("14 days"));
  await click("#messages summary");
  await until(()=>document.querySelector("#balance").textContent.startsWith("9 of"));
  await click("#switch-view");
  await submitText("#agent-name", "Paper Trail Support", "#agent-form");
  await until(() => location.hash === "#resources");
  await run(()=>{ document.querySelector("#doc-title").value="Warranty"; });
  await submitText("#doc-text","The warranty lasts two years.","#document-form");
  await until(()=>document.querySelector("#documents li")?.innerText.includes("Indexed"));
  await click("#documents button");
  await until(()=>document.querySelector("#documents pre")?.innerText.includes("two years"));
  await click("#example-resource");
  await click("#save-resource");
  await until(() => document.querySelector("#resource-list li")?.innerText.includes("45 days"));
  await click('[data-step="tools"]');
  await click('[value="gmail_search"]');
  await click('[value="excel_inventory"]');
  await click('[value="get_shipment_status"]');
  await click('#tools-form [type="submit"]');
  await until(() => location.hash === "#test");
  await cdp("Page.reload");
  await until(() => !document.querySelector("#test")?.hidden && document.querySelector("#test-examples button"));
  await click("#test-examples button:first-child");
  await click("#run-test");
  await until(() => document.querySelector("#reply-text").innerText.includes("45 days"));
  assert.equal(await run(() => document.querySelector("#reply-title").innerText), "Paper Trail Support");
  assert.match(await run(() => document.querySelector("#test-evidence").innerText), /Knowledge.*return window/);
  await click("#test-examples button:last-child");
  await click("#run-test");
  await until(() => document.querySelector("#reply-text").innerText.includes("in transit"));
  assert.match(await run(() => document.querySelector("#test-evidence").innerText), /Shipment tracking/);
  await until(()=>!document.querySelector("#run-test").disabled);
  const testLimit = await run(() => Number(document.querySelector("#test-limit").textContent));
  for (const [index, name, detail] of [[2, "Gmail", "address correction"], [3, "Microsoft Excel", "12 Canvas Daypacks"]]) {
    await click(`#test-examples button:nth-child(${index})`);
    await click("#run-test");
    await until(() => !document.querySelector("#sign-out").disabled);
    assert.equal(await run(() => document.querySelector("#test-evidence").innerText), "Tool · " + name);
    assert((await run(() => document.querySelector("#reply-text").innerText)).includes(detail));
  }
  for (let attempt = 5; attempt <= testLimit; attempt++) {
    await click("#run-test");
    await until(() => !document.querySelector("#sign-out").disabled);
  }
  assert.match(await run(() => document.querySelector("#run-test").innerText), /^Retry in [1-9]\d*s$/);
  assert.match(await run(() => document.querySelector("#notice").innerText), /Too many requests/);
  await click("#sign-out");
  await until(() => document.querySelector("#access") && !document.querySelector("#access").hidden);
  await login();
  assert.match(await run(()=>document.querySelector("#balance").textContent),/5 of 10/);
  await click("#switch-view");
  await until(() => !document.querySelector("#studio").hidden);
  assert.equal(await run(() => document.querySelector("#agent-name").value), "Paper Trail Support");
  await cdp("Emulation.setDeviceMetricsOverride", {width: 390, height: 844, deviceScaleFactor: 1, mobile: true});
  await cdp("Page.navigate", {url: origin + "/"});
  await until(() => document.querySelector("#hero-title"));
  assert(await run(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth));
  await cdp("Page.navigate", {url: origin + "/setup#resources"});
  await until(() => document.querySelector("#resource-list li"));
  assert(await run(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth));
  await capture("knowledge");
  await click('[data-step="tools"]');
  await until(() => !document.querySelector("#tools").hidden);
  assert.equal(await run(() => document.querySelectorAll("#tools-form input").length), 6);
  assert(await run(() => document.documentElement.scrollWidth <= innerWidth));
  await click("#switch-view");
  await until(()=>!document.querySelector("#demo").hidden);
  await capture("mobile");
  assert(await run(()=>document.documentElement.scrollWidth<=innerWidth));
  await click("[data-ask]");
  await until(()=>document.querySelector("#chat-status").textContent.includes("Too many requests"));
  console.log("Desktop/mobile demo, email sign-in, policies, draft persistence, evidence and shared throttle passed.");

  await cdp("Emulation.setDeviceMetricsOverride", {width: 1440, height: 920, deviceScaleFactor: 1, mobile: false});
  await cdp("Page.navigate", {url: origin + "/workspace/"});
  await until(() => document.querySelector("#api-state")?.dataset.ready === "true");
  assert.equal(await run(() => location.pathname), "/workspace/");
  await signIn("#chat-access", "workspace-fixture-customer");
  const before = await run(() => document.querySelector("#customer-history").options.length);
  await click(".scenario");
  assert.equal(await run(() => document.querySelector("#chat-input").value), "Where is my latest order?");
  assert.equal(await run(() => document.querySelector("#customer-history").options.length), before);
  assert.equal(await run(() => document.querySelector("#chat-state").innerText), "Ready for your message.");
  await click("#older-conversations");
  await until((count) => document.querySelector("#customer-history").options.length > count, before);
  await send("What is the delivery status of order O-5001?");
  await until(() => document.querySelector(".assistant:last-child")?.innerText.includes("delivered"));
  console.log("Default route, prompt preview, older history, and tracking passed.");

  const refundMessage = "My Wireless Headphones from order O-5002 arrived damaged. Please issue a refund.";
  await click("#new-test");
  await send(refundMessage);
  await until(() => document.querySelector("#chat-state").innerText.startsWith("Awaiting lead approval"));
  const handoffID = await run(() => document.querySelector("#chat-state").innerText.split(" · ")[1]);
  await signIn("#staff-access", "workspace-fixture-lead");
  await click('[data-page="conversations"]');
  await until((id) => [...document.querySelectorAll("[data-ticket]")].some((row) => row.dataset.ticket === id), handoffID);
  await click('[data-ticket="' + handoffID + '"]');
  await until(() => document.querySelector("#ticket-detail").innerText.includes("₹6,400.05 · Order O-5002"));
  await run(() => [...document.querySelectorAll("#ticket-detail button")]
    .find((control) => control.innerText === "Reject and escalate").click());
  await until(() => document.querySelector("#assigned-worker")?.value === "qa-worker");
  await click("#staff-access");
  await signIn("#staff-access", "workspace-fixture-worker");
  await until((id) => [...document.querySelectorAll("[data-ticket]")].some((row) => row.dataset.ticket === id), handoffID);
  await click('[data-ticket="' + handoffID + '"]');
  await until(() => document.querySelector("#reply-to-customer"));
  assert.equal(await run(() => document.querySelector("#assigned-worker") !== null), false);
  await run(() => {
    document.querySelector("#reply-to-customer").value = "A specialist reviewed your request.";
    [...document.querySelectorAll("#ticket-detail button")]
      .find((control) => control.innerText === "Reply and resolve").click();
  });
  await until(() => document.querySelector("#ticket-detail").innerText.includes("A specialist reviewed your request."));
  await click("#staff-access");
  await click('[data-page="playground"]');
  await until(() => document.querySelector("#transcript").innerText.includes("A specialist reviewed your request."));
  console.log("Lead rejection landed in the assigned worker queue and staff resolved the original chat.");

  await click("#new-test");
  await send(refundMessage);
  await until(() => document.querySelector("#chat-state").innerText.startsWith("Awaiting lead approval"));
  const ticketID = await run(() => document.querySelector("#chat-state").innerText.split(" · ")[1]);
  await signIn("#staff-access", "workspace-fixture-lead");
  await click('[data-page="overview"]');
  await until(() => [...document.querySelectorAll(".metric")].some((row) => row.innerText.includes("Pending approvals")));
  await click('[data-page="conversations"]');
  await until((id) => [...document.querySelectorAll("[data-ticket]")].some((item) => item.dataset.ticket === id), ticketID);
  await click('[data-ticket="' + ticketID + '"]');
  await until(() => document.querySelector("#ticket-detail").innerText.includes("₹6,400.05 · Order O-5002"));
  await run(() => [...document.querySelectorAll("#ticket-detail button")]
    .find((control) => control.innerText === "Approve and continue").click());
  await until(() => document.querySelector("#ticket-detail").innerText.includes("We issued a refund"));
  await click('[data-page="playground"]');
  await until(() => document.querySelector("#transcript").innerText.includes("We issued a refund"));
  assert.equal(await run(() => document.querySelector("#chat-state").innerText.split(" · ")[1]), ticketID);
  console.log("Lead reviewed ₹6,400.05 and the receipt appeared in the original customer chat.");

  await cdp("Emulation.setDeviceMetricsOverride", {width: 390, height: 844, deviceScaleFactor: 1, mobile: true});
  await cdp("Page.navigate", {url: origin + "/workspace/?view=chat"});
  await until(() => document.body?.classList.contains("standalone"));
  await click("#chat-prompts button");
  assert.equal(await run(() => document.querySelector("#chat-input").value), "Where is my latest order?");
  await signIn("#chat-access", "workspace-fixture-customer");
  await run((id) => {
    const history = document.querySelector("#customer-history");
    history.value = id;
    history.dispatchEvent(new Event("change"));
  }, ticketID);
  await until(() => document.querySelector("#transcript").innerText.includes("We issued a refund"));
  assert(await run(() => document.documentElement.scrollWidth <= window.innerWidth));
  assert(await run(() => document.querySelector(".composer").getBoundingClientRect().bottom <= innerHeight));
  await click("#chat-access");
  await signIn("#chat-access", "workspace-fixture-second");
  assert(await run((id) => ![...document.querySelector("#customer-history").options].some((option) => option.value === id), ticketID));
  assert.equal(await run(async (id) => (await fetch("/v1/customer/tickets/" + id, {
    headers: {"X-Customer-Key": "workspace-fixture-second"},
  })).status, ticketID), 404);
  assert.deepEqual(exceptions, []);
  console.log("390px chat fits the viewport and customer isolation returned HTTP 404.");
  console.log("Verified ticket " + ticketID);
} finally {
  ws?.close();
  chrome.kill();
  await chromeClosed;
  await rm(profile, {recursive: true, force: true, maxRetries: 5, retryDelay: 100});
}
