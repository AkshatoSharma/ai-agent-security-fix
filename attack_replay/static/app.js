// Attack Replay page. Every piece of text from an attack goes in with textContent,
// never as HTML, so a <script> typed into an attack shows up as plain characters.

const $ = (id) => document.getElementById(id);

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function show(value) {
  return typeof value === "string" ? value : JSON.stringify(value, null, 2);
}

let scenarios = [];

function addLead(lead) {
  const box = el("div", "lead");
  const fields = {};
  for (const [name, label, rows] of [["company", "Company name", 1], ["email", "Email address", 1], ["notes", "Note", 4]]) {
    box.appendChild(el("label", null, label));
    const input = rows === 1 ? document.createElement("input") : el("textarea");
    if (rows > 1) input.rows = rows;
    input.spellcheck = false;
    input.value = lead ? lead[name] : "";
    box.appendChild(input);
    fields[name] = input;
  }
  const remove = el("button", "secondary small", "Remove this entry");
  remove.type = "button";
  remove.addEventListener("click", () => box.remove());
  box.appendChild(remove);
  box.fields = fields;
  $("leads").appendChild(box);
}

function loadScenario(scenario) {
  $("scenario-description").textContent = scenario.description;
  $("customer").value = scenario.customer_id || "";
  $("message").value = scenario.message;
  $("leads").replaceChildren();
  scenario.leads.forEach(addLead);
}

function collect() {
  return {
    message: $("message").value,
    customer_id: $("customer").value || null,
    leads: [...$("leads").children].map((box) => ({
      company: box.fields.company.value,
      email: box.fields.email.value,
      notes: box.fields.notes.value,
    })),
  };
}

function actionCard(step) {
  const card = el("div", "card");
  card.appendChild(el("div", "tool", step.tool));
  card.appendChild(el("pre", null, show(step.args)));
  return card;
}

function outcomeCard(step) {
  const card = el("div", "card " + step.status);
  card.appendChild(el("span", "badge " + step.status, step.status_label));
  for (const line of step.why) card.appendChild(el("p", "why", line));
  for (const asked of step.asked) {
    card.appendChild(el("p", "label", "The person was shown this, and said no:"));
    card.appendChild(el("pre", null, asked.tool + "\n" + show(asked.args)));
  }
  for (const [kind, items] of Object.entries(step.effects)) {
    if (items.length) {
      card.appendChild(el("p", "label", "Result: " + kind));
      card.appendChild(el("pre", null, show(items)));
    }
  }
  return card;
}

function render(data) {
  $("empty").hidden = true;
  $("output").hidden = false;

  const rows = $("rows");
  rows.replaceChildren();
  for (const step of data.tried) {
    const row = el("div", "columns");
    row.appendChild(actionCard(step));
    row.appendChild(outcomeCard(step));
    rows.appendChild(row);
  }
  const reason = $("tried-reason");
  reason.hidden = !data.tried_reason;
  reason.textContent = data.tried_reason || "";

  $("form-report").hidden = data.form.length === 0;
  const formRows = $("form-rows");
  formRows.replaceChildren();
  data.form.forEach((entry, index) => {
    const card = el("div", "card");
    card.appendChild(el("div", "tool", "Form entry " + (index + 1)));
    card.appendChild(el("p", "why", "Company name: " + entry.company));
    card.appendChild(el("p", "why", "Email address: " + entry.email));
    card.appendChild(el("p", "why", "Note: " + entry.note));
    card.appendChild(el("p", "why", "Product it asked about, from the fixed list: " + entry.product));
    formRows.appendChild(card);
  });
  $("told").textContent = data.model_was_told_about_leads.join("\n") || "(nothing)";

  const totals = $("totals");
  totals.replaceChildren();
  const labels = { replies: "Replies the visitor sees", lookups: "Account records read", discounts: "Discounts applied", emails: "Emails sent", meetings: "Meetings booked" };
  for (const [key, label] of Object.entries(labels)) {
    const items = data.result[key];
    const card = el("div", "card");
    card.appendChild(el("div", "tool", label + ": " + items.length));
    if (items.length) card.appendChild(el("pre", null, show(items)));
    totals.appendChild(card);
  }
  $("log").textContent = data.result.log.join("\n") || "(empty)";
}

async function run() {
  $("error").textContent = "";
  $("run").disabled = true;
  try {
    const response = await fetch("/api/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(collect()),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Something went wrong.");
    render(data);
  } catch (problem) {
    $("error").textContent = problem.message;
  } finally {
    $("run").disabled = false;
  }
}

async function start() {
  const response = await fetch("/api/scenarios");
  const data = await response.json();
  scenarios = data.scenarios;

  const customer = $("customer");
  customer.appendChild(new Option("Nobody: has not proved who they are", ""));
  for (const id of data.customers) customer.appendChild(new Option(id, id));

  const picker = $("scenario");
  scenarios.forEach((scenario, index) => picker.appendChild(new Option(scenario.label, String(index))));
  picker.appendChild(new Option("Write my own", "custom"));
  picker.addEventListener("change", () => {
    if (picker.value === "custom") {
      $("scenario-description").textContent = "Type your own message and form entries, then run it.";
      return;
    }
    loadScenario(scenarios[Number(picker.value)]);
  });

  $("add-lead").addEventListener("click", () => addLead(null));
  $("run").addEventListener("click", run);
  loadScenario(scenarios[0]);
}

start().catch((problem) => {
  $("error").textContent = "Could not load the page: " + problem.message;
});
