// The browser keeps the cases; the server only calculates.
const $ = (selector) => document.querySelector(selector);
const KEY = "paisawapas-cases";
const STAMPS = { confirm: "PLEASE CONFIRM", manual_review: "NEEDS REVIEW",
  potential_compensation: "POSSIBLE COMPENSATION", stuck: "NOT REFUNDED",
  compensation_recorded: "CHECK CREDIT", on_time: "ON TIME", waiting: "WAITING",
  not_failed: "NOT A FAILURE" };
const TYPES = { "": "Choose type", upi_p2p: "UPI to a person", upi_merchant: "UPI to a shop",
  imps: "IMPS", atm: "ATM, no cash", card: "Card payment" };
let cases = [];
const INCIDENTS = {
  atm_cash_not_dispensed: "ATM debit, cash not dispensed",
  card_to_card_beneficiary_not_credited: "Card transfer, recipient card not credited",
  pos_confirmation_missing: "Card at shop, confirmation missing",
  imps_beneficiary_not_credited: "IMPS debit, recipient not credited",
  upi_transfer_beneficiary_not_credited: "UPI to person, recipient not credited",
  upi_merchant_confirmation_missing: "UPI merchant payment, confirmation missing"
};
let draftFor = null;
let pendingFile = null;
let lastDateMapping = null;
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
  const claimable = ["potential_compensation", "stuck"].includes(c.state);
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
    <div class="dates"><span>Transaction ${niceDate(c.transaction_date) || "needs review"}</span>
      <span>Due ${niceDate(c.deadline)}</span>
      <span>${c.relationship_kind === "reversal" ? "Reversed" : c.relationship_kind === "refund" ? "Possible refund" : c.reversal_date ? "Credit candidate" : "Still waiting,"} ${end}</span></div>
    <p class="hint">Bank value date: ${niceDate(c.value_date) || "not available"} · Date source: ${escapeHtml(c.transaction_date_source || "manual entry")} (${escapeHtml(c.transaction_date_mapping_confidence || "not verified")})</p>
    <p><b>${c.days_late ?? 0} day(s) late · ${rupees(c.owed)} preliminary estimate</b>
      <br><small>${escapeHtml(c.match_status || c.match_classification || c.match || "manual")} (${Math.round((c.match_confidence || 0) * 100)}%):
      ${escapeHtml([...(c.match_evidence || []), ...(c.conflicting_evidence || [])].join("; ") || "not available")}</small></p>
    ${c.confirmed_failed === null ? `<div class="question">
      <p>Did this payment actually fail? A returned order does not count.</p>
      <div class="row"><button class="btn primary" data-failed="true">Yes, it failed</button>
      <button class="btn" data-failed="false">No</button></div></div>`
    : `<button class="link" data-failed="null">Change my answer</button>`}
    <details ${openCards.has(c.id) || !c.type ? "open" : ""}>
    <summary>Payment details and bank follow-up</summary>
    <div class="fields">
      <label>Payment type <select data-field="type">${options.join("")}</select></label>
      <label class="check"><input type="checkbox" data-field="transaction_date_verified" ${c.transaction_date_verified ? "checked" : ""}>
        I verified this is the transaction date used for the RBI deadline</label>
      <label>What exactly happened? <select data-field="incident">
        <option value="">Choose only what you verified</option>
        ${Object.entries(INCIDENTS).map(([value, label]) =>
          `<option value="${value}" ${value === c.incident ? "selected" : ""}>${label}</option>`).join("")}
      </select></label>
      ${["weak_amount", "ambiguous", "suggested"].includes(c.match) ||
        ["STRONG_COMPOSITE_MATCH", "WEAK_AMOUNT_MATCH", "AMBIGUOUS_MATCH", "PARTIAL_REVERSAL"].includes(c.match_classification) ||
        ["probable_match", "ambiguous_match", "partial_reversal", "possible_refund", "insufficient_evidence"].includes(c.match_status) ?
        `<label class="check"><input type="checkbox" data-field="match_verified" ${c.match_verified ? "checked" : ""}>
        I checked that this credit belongs to this debit</label>` : ""}
      <label class="check"><input type="checkbox" data-field="domestic_transaction" ${c.domestic_transaction ? "checked" : ""}>
        Both sending and receiving sides were in India</label>
      <label>Compensation already received (₹)
        <input type="number" min="0" data-field="compensation_received" value="${c.compensation_received}"></label>
      <label>Date bank received your complaint
        <input type="date" data-field="complaint_date" value="${c.complaint_date || ""}"></label>
      <label class="check"><input type="checkbox" data-field="complaint_acknowledged" ${c.complaint_acknowledged ? "checked" : ""}>
        I have proof the bank received it</label>
      <label>Bank / payment-system response period (days; check official guidance)
        <input type="number" min="30" max="365" data-field="ombudsman_wait_days" value="${c.ombudsman_wait_days ?? ""}"></label>
      <label>Bank's reply <select data-field="bank_reply">
        <option value="none">No response</option>
        <option value="unsatisfactory" ${["unsatisfactory", "rejected"].includes(c.bank_reply) ? "selected" : ""}>Reply rejected / not satisfactory</option>
        <option value="accepted" ${c.bank_reply === "accepted" ? "selected" : ""}>Resolved and accepted</option>
      </select></label>
    </div>
    </details>
    ${c.state === "manual_review" ? `<p class="hint">No compensation estimate yet. ${escapeHtml((c.missing_evidence || []).join("; "))}</p>` : ""}
    ${c.rule ? `<p class="hint">Preliminary RBI rule: ${escapeHtml(c.rule.paragraph)}; verified ${escapeHtml(c.rule.last_verified)}.</p>` : ""}
    ${esc ? `<p class="hint">Ombudsman timing is preliminary: ${esc.expired ? "the filing window may have closed."
      : esc.eligible ? `you can file until ${niceDate(esc.closes_on)}.`
      : esc.opens_on ? `opens on ${niceDate(esc.opens_on)}.` : "manual review needed."}</p>` : ""}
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
    lastDateMapping = data.date_mapping || null;
    const needsDateReview = data.date_mapping?.requires_user_confirmation;
    if (needsDateReview) askDateMapping(data.date_mapping);
    else $("#mapping").hidden = true;
    await refresh(data.transactions_read);
    const report = data.processing_report;
    const ingestionStatus = report
      ? `${report.rows_accepted} rows read; ${report.rows_ignored} ignored; ${report.rows_requiring_review} need review; ${report.possible_duplicate_rows} possible duplicates.`
      : cases.length ? "" : "No candidate debit and reversal pairs found in this statement.";
    if (!needsDateReview) $("#status").textContent = ingestionStatus;
  } catch (error) {
    if (error.detail?.error === "columns") return askColumns(error.detail.headers);
    $("#status").textContent = error.message;
  }
}

function askColumns(headers) {
  $("#status").textContent = "I couldn't recognise the columns.";
  const options = `<option value="">Automatic</option>` + headers.map((h) => `<option value="${escapeHtml(h)}">${escapeHtml(h)}</option>`).join("");
  document.querySelectorAll("#mapping select").forEach((s) => { s.innerHTML = options; });
  $("#mapping").hidden = false;
}

function askDateMapping(info) {
  const choices = info.date_headers || [];
  const options = `<option value="">Not present / automatic</option>` + choices.map((item) =>
    `<option value="@index:${item.column_index}">${escapeHtml(item.header)} (column ${item.column_index + 1})</option>`).join("");
  $("#mapping").querySelectorAll("select").forEach((s) => { s.innerHTML = options; });
  const tx = info.transaction_date || {};
  const value = info.value_date || {};
  $("#mapping [name=transaction_date]").value = tx.column_index == null ? "" : `@index:${tx.column_index}`;
  $("#mapping [name=value_date]").value = value.column_index == null ? "" : `@index:${value.column_index}`;
  $("#mapping [name=transaction_date_confirmed]").checked = false;
  $("#mapping").hidden = false;
  $("#status").textContent = "Confirm which source column is the transaction date before using a deadline. Value Date is kept separately.";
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
  const mapping = Object.fromEntries(new FormData(e.target));
  for (const field of ["transaction_date", "value_date"]) {
    if (mapping[field]?.startsWith("@index:")) {
      mapping[`${field}_index`] = mapping[field].slice(7);
      delete mapping[field];
    }
  }
  Object.keys(mapping).forEach((key) => { if (!mapping[key]) delete mapping[key]; });
  if (pendingFile) return upload(mapping);
  const currentHeader = lastDateMapping?.transaction_date?.source_header || "";
  const selectedHeader = mapping.transaction_date_index !== undefined
    ? (lastDateMapping?.date_headers || []).find((item) => String(item.column_index) === mapping.transaction_date_index)?.header
    : mapping.transaction_date;
  if (selectedHeader !== currentHeader || mapping.value_date_index !== undefined || mapping.value_date) {
    $("#status").textContent = "Re-upload the statement to apply a different date-column mapping.";
    return;
  }
  cases.forEach((c) => {
    c.transaction_date_verified = Boolean(mapping.transaction_date_confirmed);
    c.transaction_date_mapping_confidence = c.transaction_date_verified ? "user_confirmed" : "requires_user_confirmation";
  });
  $("#mapping").hidden = true;
  refresh().catch((error) => { $("#status").textContent = error.message; });
});
$("#sample").addEventListener("click", () => { pendingFile = null; load(api("/api/sample")); });

$("#manual").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target));
  cases.push({ ...f, transaction_date: f.debit_date, transaction_date_verified: true,
    transaction_date_mapping_confidence: "user_entered", amount: Number(f.amount), id: "manual-" + Date.now(), match: "manual",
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
  c[field] = field === "compensation_received" ? Math.max(0, Number(value) || 0)
    : ["domestic_transaction", "complaint_acknowledged", "match_verified", "transaction_date_verified"].includes(field) ? e.target.checked
    : ["ombudsman_wait_days"].includes(field) ? (value ? Number(value) : null) : value || null;
  if (field === "bank_reply") c.reply_date = ["unsatisfactory", "rejected", "accepted"].includes(value)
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
