// The browser keeps the cases; the server only calculates.
const $ = (selector) => document.querySelector(selector);
const KEY = "paisawapas-cases";
const STAMPS = { confirm: "PLEASE CONFIRM", owed: "OWED", stuck: "NOT REFUNDED", paid: "PAID",
  on_time: "ON TIME", waiting: "WAITING", not_failed: "NOT A FAILURE" };
const TYPES = { "": "Choose type", upi_p2p: "UPI to a person", upi_merchant: "UPI to a shop",
  imps: "IMPS", atm: "ATM, no cash" };
let cases = [];
let draftFor = null;
let pendingFile = null;
const openCards = new Set(); // keeps "details" open across redraws

// Statement text is untrusted, so escape it before putting it in the page.
const escapeHtml = (s) => String(s ?? "").replace(/[&<>"']/g,
  (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const rupees = (n) => "₹" + Number(n).toLocaleString("en-IN");
const niceDate = (iso) => iso
  ? new Date(iso + "T00:00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short" }) : "";

function save() {
  try { localStorage.setItem(KEY, JSON.stringify(cases)); } catch { /* private mode */ }
}

async function api(path, body) {
  const options = body instanceof FormData ? { method: "POST", body }
    : body ? { method: "POST", headers: { "Content-Type": "application/json" },
               body: JSON.stringify(body) } : {};
  const response = await fetch(path, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw Object.assign(new Error(typeof data.detail === "string" ? data.detail
      : "Something went wrong. Please try again."), { detail: data.detail });
  }
  return data;
}

function showTotals(totals, read) {
  $("#total").textContent = rupees(totals.owed);
  const parts = [];
  if (totals.to_confirm) parts.push(`${rupees(totals.to_confirm)} more if you confirm`);
  if (totals.stuck_principal) parts.push(`${rupees(totals.stuck_principal)} not yet refunded`);
  if (read !== undefined) parts.push(`${read} transactions checked`);
  $("#subtotal").textContent = parts.join(" · ") || (cases.length
    ? "Nothing else to confirm." : "Upload a statement to find late refunds.");
}

function card(c) {
  const end = c.reversal_date ? niceDate(c.reversal_date) : "today";
  const total = Math.max(c.days_allowed + c.days_late, 1);
  const options = Object.entries(TYPES).map(([value, label]) =>
    `<option value="${value}" ${value === (c.type || "") ? "selected" : ""}>${label}</option>`);
  const claimable = ["owed", "stuck"].includes(c.state);
  const esc = c.escalation;
  return `<article class="case" data-id="${escapeHtml(c.id)}">
    <div class="case-head">
      <div>
        <p class="case-amount">${rupees(c.amount)}</p>
        <p class="narration">${escapeHtml(c.debit_narration || "Added by you")}</p>
      </div>
      <span class="stamp ${c.state}">${STAMPS[c.state]}</span>
    </div>
    <div class="bar" aria-hidden="true">
      <i class="allowed" style="width:${(c.days_allowed / total) * 100}%"></i>
      <i class="late" style="width:${(c.days_late / total) * 100}%"></i>
    </div>
    <div class="dates"><span>Paid ${niceDate(c.debit_date)}</span>
      <span>Due ${niceDate(c.deadline)}</span>
      <span>${c.reversal_date ? "Refunded" : "Still waiting,"} ${end}</span></div>
    <p><b>${c.days_late} day(s) late · ${rupees(c.owed)} ${c.state === "confirm" ? "possible" : "owed"}</b>
      ${c.match === "suggested" ? "<br><small>Matched by amount only. Check this pair.</small>" : ""}</p>
    ${c.confirmed_failed === null ? `<div class="question">
      <p>Did this payment actually fail? A returned order does not count.</p>
      <div class="row"><button class="btn primary" data-failed="true">Yes, it failed</button>
      <button class="btn" data-failed="false">No</button></div></div>`
    : `<button class="link" data-failed="null">Change my answer</button>`}
    <details ${openCards.has(c.id) || !c.type ? "open" : ""}>
    <summary>Payment details and bank follow-up</summary>
    <div class="fields">
      <label>Payment type <select data-field="type">${options.join("")}</select></label>
      <label>Compensation already received (₹)
        <input type="number" min="0" data-field="compensation_received" value="${c.compensation_received}"></label>
      <label>Date you complained to the bank
        <input type="date" data-field="complaint_date" value="${c.complaint_date || ""}"></label>
      <label>Bank's reply <select data-field="bank_reply">
        <option value="none">No final reply</option>
        <option value="unsatisfactory" ${c.bank_reply === "unsatisfactory" ? "selected" : ""}>I'm not satisfied</option>
      </select></label>
    </div>
    </details>
    ${esc ? `<p class="hint">Ombudsman: ${esc.expired ? "the filing window has closed."
      : esc.eligible ? `you can file until ${niceDate(esc.closes_on)}.`
      : `opens on ${niceDate(esc.opens_on)}.`}</p>` : ""}
    <div class="row">
      ${claimable ? `<button class="btn primary" data-draft="bank">Write complaint</button>` : ""}
      ${esc?.eligible ? `<button class="btn" data-draft="ombudsman">Ombudsman draft</button>` : ""}
      <button class="btn" data-draft="evidence">Evidence sheet</button>
      ${claimable ? `<button class="btn" data-draft="reminder">Calendar reminder</button>` : ""}
    </div>
  </article>`;
}

function render(totals, read) {
  $("#cases").innerHTML = cases.map(card).join(""); // fixed order: cards don't jump
  showTotals(totals, read);
}

async function refresh(read) {
  save();
  if (!cases.length) { render({ owed: 0 }, read); $("#agent").hidden = true; return; }
  const data = await api("/api/assess", { cases });
  cases = data.cases;
  save();
  render(data.totals, read);
  await runAgent();
}

async function runAgent() {
  const result = await api("/api/agent", { cases });
  $("#agent").hidden = false;
  $("#mode").textContent = result.mode;
  const verbs = { ask_user: "Needs your answer", prepare_draft: "Ready to draft",
                  set_reminder: "Follow up" };
  $("#steps").innerHTML = result.actions.map((a) => {
    const c = cases.find((item) => item.id === a.case_id);
    const what = { confirm_failed: "did it fail?", type: "payment type?", bank: "bank complaint",
                   ombudsman: "Ombudsman complaint" }[a.detail] || "with your bank";
    return c ? `<li>${verbs[a.tool]}: ${rupees(c.amount)} on ${niceDate(c.debit_date)}, ${what}</li>` : "";
  }).join("") || "<li>Nothing to do right now.</li>";
}

async function load(promise) {
  $("#status").textContent = "Reading…";
  try {
    const data = await promise;
    cases = data.cases;
    $("#mapping").hidden = true;
    await refresh(data.transactions_read);
    $("#status").textContent = cases.length ? "" : "No reversed payments found in this statement.";
  } catch (error) {
    if (error.detail?.error === "columns") return askColumns(error.detail.headers);
    $("#status").textContent = error.message;
  }
}

function askColumns(headers) {
  $("#status").textContent = "I couldn't recognise the columns.";
  const options = headers.map((h) => `<option>${escapeHtml(h)}</option>`).join("");
  document.querySelectorAll("#mapping select").forEach((s) => { s.innerHTML = options; });
  $("#mapping").hidden = false;
}

function upload(mapping) {
  const form = new FormData();
  form.append("file", pendingFile);
  if (mapping) form.append("mapping", JSON.stringify(mapping));
  return load(api("/api/audit", form));
}

$("#file").addEventListener("change", (e) => {
  pendingFile = e.target.files[0];
  if (pendingFile) upload();
  e.target.value = "";
});
$("#mapping").addEventListener("submit", (e) => {
  e.preventDefault();
  upload(Object.fromEntries(new FormData(e.target)));
});
$("#sample").addEventListener("click", () => load(api("/api/sample")));

$("#manual").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target));
  cases.push({ ...f, amount: Number(f.amount), id: "manual-" + Date.now(), match: "manual",
    confirmed_failed: true, compensation_received: 0, bank_reply: "none" });
  e.target.reset();
  try { await refresh(); } catch (error) { cases.pop(); save(); $("#status").textContent = error.message; }
});

$("#cases").addEventListener("toggle", (e) => {
  const id = e.target.closest(".case").dataset.id;
  if (e.target.open) openCards.add(id); else openCards.delete(id);
}, true);

$("#cases").addEventListener("change", async (e) => {
  const field = e.target.dataset.field;
  if (!field) return;
  const c = cases.find((item) => item.id === e.target.closest(".case").dataset.id);
  const value = e.target.value;
  c[field] = field === "compensation_received" ? Math.max(0, Number(value) || 0) : value || null;
  if (field === "bank_reply") c.reply_date = value === "unsatisfactory"
    ? new Date().toLocaleDateString("en-CA") : null;
  await refresh().catch((error) => { $("#status").textContent = error.message; });
});

$("#cases").addEventListener("click", async (e) => {
  const button = e.target.closest("button");
  if (!button) return;
  const c = cases.find((item) => item.id === button.closest(".case").dataset.id);
  if (button.dataset.failed) {
    c.confirmed_failed = JSON.parse(button.dataset.failed);
    await refresh().catch((error) => { $("#status").textContent = error.message; });
  } else if (button.dataset.draft) {
    draftFor = { case: c, kind: button.dataset.draft };
    await showDraft("en");
  }
});

function download(name, text) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
  link.download = name;
  link.click();
  URL.revokeObjectURL(link.href);
}

async function showDraft(language) {
  try {
    const { text } = await api("/api/draft", { ...draftFor, language });
    if (draftFor.kind === "reminder") return download("paisawapas-reminder.ics", text);
    $("#draft-text").value = text;
    $("#languages").hidden = draftFor.kind !== "bank";
    document.querySelectorAll("#languages button").forEach((b) =>
      b.setAttribute("aria-pressed", b.dataset.lang === language));
    if (!$("#draft").open) $("#draft").showModal();
  } catch (error) { $("#status").textContent = error.message; }
}

$("#languages").addEventListener("click", (e) => {
  if (e.target.dataset.lang) showDraft(e.target.dataset.lang);
});
$("#copy").addEventListener("click", async () => {
  try { await navigator.clipboard.writeText($("#draft-text").value); $("#copy").textContent = "Copied"; }
  catch { $("#draft-text").select(); }
  setTimeout(() => { $("#copy").textContent = "Copy"; }, 1500);
});
$("#mail").addEventListener("click", () => {
  $("#mail").href = "mailto:?subject=" + encodeURIComponent("Failed transaction compensation")
    + "&body=" + encodeURIComponent($("#draft-text").value);
});
$("#close").addEventListener("click", () => $("#draft").close());
$("#clear").addEventListener("click", () => {
  if (!confirm("Delete all cases saved in this browser?")) return;
  cases = [];
  try { localStorage.removeItem(KEY); } catch { /* nothing saved */ }
  $("#status").textContent = "";
  refresh();
});

try { cases = JSON.parse(localStorage.getItem(KEY)) || []; } catch { cases = []; }
if (cases.length) refresh().catch(() => { cases = []; save(); });
