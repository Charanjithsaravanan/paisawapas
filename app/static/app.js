/* PaisaWapas UI. Financial assessments always come from the backend rules API. */
(() => {
  "use strict";
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const CASE_KEY = "paisawapas-cases";
  const THEME_KEY = "paisawapas-theme";
  const titles = { overview: "Start here", statements: "Add statement", transactions: "Parsed rows",
    investigations: "Possible matches", cases: "Review cases", documents: "Documents",
    privacy: "Privacy & settings", help: "Help" };
  const labels = { confirm: "Needs confirmation", manual_review: "Manual review",
    potential_compensation: "Potential estimate", stuck: "Reversal not seen",
    compensation_recorded: "Compensation recorded", on_time: "Within deadline",
    waiting: "Within deadline", not_failed: "Marked successful" };
  const paymentTypes = { upi_p2p: "UPI transfer", upi_merchant: "UPI merchant",
    imps: "IMPS", atm: "ATM", card: "Card", unsure: "Unclear", "": "Not classified" };
  const incidents = { atm_cash_not_dispensed: "ATM: cash not dispensed",
    card_to_card_beneficiary_not_credited: "Card transfer: beneficiary not credited",
    pos_confirmation_missing: "Card at shop: confirmation missing",
    imps_beneficiary_not_credited: "IMPS: beneficiary not credited",
    upi_transfer_beneficiary_not_credited: "UPI transfer: beneficiary not credited",
    upi_merchant_confirmation_missing: "UPI merchant: confirmation missing" };
  const state = { cases: [], transactions: [], processing: null, reviewDiagnostics: null, mapping: null, headers: [],
    pendingFile: null, pendingMapping: null, route: "overview", caseFilter: "all", selectedDocumentCase: "",
    draft: null, agent: null, importedAt: null, busy: false, transactionSearch: "",
    directionFilter: "all", statusFilter: "all", typeFilter: "all", dateFrom: "", dateTo: "",
    transactionSort: "transaction_date", sortDirection: "desc", page: 0,
    plannerEnabled: false, aiAvailable: false };
  let toastTimer;

  const esc = (value) => String(value ?? "").replace(/[&<>"']/g,
    (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char]);
  const money = (value) => value == null || value === "" || !Number.isFinite(Number(value)) ? "—"
    : `₹${Number(value).toLocaleString("en-IN", { minimumFractionDigits: 0, maximumFractionDigits: 2 })}`;
  const dateText = (value) => {
    if (!value) return "Not recorded";
    const date = new Date(`${String(value).slice(0, 10)}T00:00:00`);
    return Number.isNaN(date.getTime()) ? "Needs review"
      : date.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
  };
  const pretty = (value) => String(value || "unknown").replaceAll("_", " ");
  const caseId = (item) => String(item.id || "");
  const hasCandidate = (item) => Boolean(item.reversal_date || item.reversal_record_id != null
    || item.candidate_credit_ids?.length || item.match_status && !["no_match"].includes(item.match_status));
  const isAttention = (item) => ["confirm", "manual_review"].includes(item.state)
    || item.manual_verification_required || ["probable_match", "ambiguous_match", "partial_reversal",
      "possible_refund", "insufficient_evidence"].includes(item.match_status);
  const save = () => { try { localStorage.setItem(CASE_KEY, JSON.stringify(state.cases)); updateStorageStatus(); } catch { notify("Browser storage is unavailable. Your current changes may not persist."); } };

  async function api(path, body) {
    const options = body instanceof FormData ? { method: "POST", body }
      : body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {};
    const response = await fetch(path, options);
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const detail = typeof data.detail === "string" ? data.detail
        : data.detail?.error === "columns" ? "Choose the statement columns before continuing."
          : "The request could not be completed. Check the file and try again.";
      throw Object.assign(new Error(detail), { detail: data.detail });
    }
    return data;
  }
  function notify(message) {
    const box = $("#toast"); box.textContent = message; box.hidden = false;
    clearTimeout(toastTimer); toastTimer = setTimeout(() => { box.hidden = true; }, 3400);
  }
  function setStatus(message, kind = "error") {
    const box = $("#status"); box.textContent = message || "";
    box.dataset.kind = kind;
  }
  function switchRoute(route, replace = false) {
    if (!titles[route]) route = "overview";
    state.route = route;
    if (location.hash !== `#${route}`) {
      if (replace) history.replaceState(null, "", `#${route}`);
      else location.hash = route;
    }
    $("#page-title").textContent = titles[route];
    $$(".view").forEach((view) => {
      const active = view.dataset.view === route;
      view.hidden = !active; view.classList.toggle("active-view", active);
    });
    $$(".nav-link[data-route]").forEach((link) => {
      const active = link.dataset.route === route && (!link.dataset.document || link.dataset.document === state.documentKind);
      link.classList.toggle("active", active);
      if (active) link.setAttribute("aria-current", "page"); else link.removeAttribute("aria-current");
    });
    closeMobileNav();
    render();
  }
  function navigate(route) { switchRoute(route); }
  function openMobileNav() {
    $("#sidebar").classList.add("open"); $("#mobile-scrim").hidden = false;
    $("#menu-toggle").setAttribute("aria-expanded", "true"); $("#menu-toggle").setAttribute("aria-label", "Close navigation");
    $("#sidebar a[href]")?.focus();
  }
  function closeMobileNav() {
    const wasOpen = $("#sidebar").classList.contains("open");
    $("#sidebar").classList.remove("open"); $("#mobile-scrim").hidden = true;
    $("#menu-toggle").setAttribute("aria-expanded", "false"); $("#menu-toggle").setAttribute("aria-label", "Open navigation");
    if (wasOpen) $("#menu-toggle").focus();
  }
  function setTheme(theme) {
    const value = theme === "dark" ? "dark" : "light";
    document.documentElement.dataset.theme = value;
    try { localStorage.setItem(THEME_KEY, value); } catch { /* Appearance can remain session-only. */ }
    const label = value === "dark" ? "Switch to light theme" : "Switch to dark theme";
    $("#theme-toggle").setAttribute("aria-label", label);
    $("#theme-setting").textContent = label;
  }
  function toggleTheme() { setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark"); }
  function setSidebarCollapsed(collapsed) {
    document.documentElement.classList.toggle("sidebar-collapsed", collapsed);
    const button = $("#sidebar-collapse");
    button.firstChild.textContent = collapsed ? "›" : "‹";
    button.setAttribute("aria-label", collapsed ? "Expand sidebar" : "Collapse sidebar");
    button.title = collapsed ? "Expand sidebar" : "Collapse sidebar";
    button.setAttribute("aria-expanded", String(!collapsed));
    try { localStorage.setItem("paisawapas-sidebar-collapsed", String(collapsed)); } catch { /* Session preference only. */ }
  }

  function statusClass(item) {
    if (["potential_compensation", "stuck"].includes(item.state)) return "warning";
    if (["on_time", "compensation_recorded", "not_failed"].includes(item.state)) return "success";
    return "";
  }
  function amountFor(item) { return item.amount ?? item.debit_amount ?? 0; }
  function outcomeOptions(item) {
    const current = item.outcome_status || (item.confirmed_failed === true ? "failed"
      : item.confirmed_failed === false ? "successful" : "unknown");
    return [["unknown", "Unknown / not verified"], ["successful", "Successful"], ["failed", "Failed"], ["pending", "Pending"]]
      .map(([value, label]) => `<option value="${value}" ${current === value ? "selected" : ""}>${label}</option>`).join("");
  }
  function evidenceOptions(item) {
    const selected = item.outcome_evidence_type || "none";
    return [["none", "No supporting record selected"], ["bank_response", "Bank response"],
      ["payment_app_record", "Payment app record"], ["other_documented_evidence", "Other documented evidence"]]
      .map(([value, label]) => `<option value="${value}" ${selected === value ? "selected" : ""}>${label}</option>`).join("");
  }
  function relationshipOptions(item) {
    const selected = item.relationship_kind || "unknown";
    return [["unknown", "Unknown / not verified"], ["reversal", "Possible reversal"],
      ["refund", "Refund"], ["chargeback", "Chargeback"]]
      .map(([value, label]) => `<option value="${value}" ${selected === value ? "selected" : ""}>${label}</option>`).join("");
  }
  function matchReviewOptions(item) {
    const selected = item.match_review_decision || "unreviewed";
    return [["unreviewed", "Not reviewed"], ["confirmed", "I confirmed this relationship"],
      ["rejected", "I rejected this candidate"], ["partial_reversal", "I confirmed a partial reversal"],
      ["needs_review", "Keep for further review"]]
      .map(([value, label]) => `<option value="${value}" ${selected === value ? "selected" : ""}>${label}</option>`).join("");
  }
  function matchSummary(item) {
    const evidence = [...(item.match_evidence || []), ...(item.conflicting_evidence || [])];
    return evidence.length ? evidence.map(esc).join(" · ") : "No matching evidence recorded";
  }
  function dateTimeline(item) {
    return `<div class="timeline" aria-label="Transaction, deadline, and credit dates">
      <div class="timeline-node"><span>Transaction</span><strong>${esc(dateText(item.transaction_date || item.debit_date))}</strong></div>
      <span class="timeline-line" aria-hidden="true"></span>
      <div class="timeline-node"><span>Rule deadline</span><strong>${esc(dateText(item.deadline))}</strong></div>
      <span class="timeline-line" aria-hidden="true"></span>
      <div class="timeline-node"><span>Credit date</span><strong>${esc(dateText(item.reversal_date))}</strong></div>
    </div>`;
  }
  function caseCard(item, investigation = false) {
    const id = esc(caseId(item));
    const stateLabel = labels[item.state] || pretty(item.state);
    const amount = amountFor(item);
    const relationship = item.relationship_kind && item.relationship_kind !== "unknown" ? pretty(item.relationship_kind) : "Relationship unconfirmed";
    const candidateAmount = item.reversal_amount != null ? money(item.reversal_amount) : "Not established";
    const estimate = item.state === "manual_review" || item.state === "confirm" ? "Not available yet" : money(item.owed ?? 0);
    const claimable = ["potential_compensation", "stuck"].includes(item.state);
    const escalation = item.escalation || {};
    const showMatchCheck = hasCandidate(item);
    const desc = item.debit_narration || "Description not available";
    const conflict = item.conflicting_evidence || [];
    const fields = `<div class="fields">
      <label>Payment type<select data-field="type"><option value="">Choose if known</option>${Object.entries(paymentTypes).filter(([key]) => key).map(([key, text]) => `<option value="${key}" ${key === item.type ? "selected" : ""}>${text}</option>`).join("")}</select></label>
      <label>Credit relationship<select data-field="relationship_kind">${relationshipOptions(item)}</select></label>
      <label>Verified incident<select data-field="incident"><option value="">Choose only what you verified</option>${Object.entries(incidents).map(([key, text]) => `<option value="${key}" ${key === item.incident ? "selected" : ""}>${text}</option>`).join("")}</select></label>
      <label>Evidence source<select data-field="outcome_evidence_type">${evidenceOptions(item)}</select></label>
      ${showMatchCheck ? `<label>Review this match<select data-field="match_review_decision">${matchReviewOptions(item)}</select></label>` : ""}
      <label class="check-field"><input type="checkbox" data-field="transaction_date_verified" ${item.transaction_date_verified ? "checked" : ""}> I verified the transaction date</label>
      <label class="check-field"><input type="checkbox" data-field="domestic_transaction" ${item.domestic_transaction ? "checked" : ""}> Both transaction sides were in India</label>
      ${showMatchCheck ? `<label class="check-field"><input type="checkbox" data-field="match_verified" ${item.match_verified ? "checked" : ""}> I checked this credit belongs to this debit</label>` : ""}
      <label>Compensation already received<input type="number" min="0" step="0.01" data-field="compensation_received" value="${esc(item.compensation_received ?? 0)}"></label>
        <label>Bank complaint date<input type="date" data-field="complaint_date" value="${esc(item.complaint_date || "")}"></label>
      <label class="check-field"><input type="checkbox" data-field="complaint_acknowledged" ${item.complaint_acknowledged ? "checked" : ""}> I have proof the bank received it</label>
      <label>Longer response period, if verified (days)<input type="number" min="30" max="365" data-field="ombudsman_wait_days" value="${esc(item.ombudsman_wait_days ?? "")}"></label>
      <label>Bank reply<select data-field="bank_reply"><option value="none" ${item.bank_reply === "none" ? "selected" : ""}>No response</option><option value="unsatisfactory" ${["unsatisfactory", "rejected"].includes(item.bank_reply) ? "selected" : ""}>Unsatisfactory / rejected</option><option value="accepted" ${item.bank_reply === "accepted" ? "selected" : ""}>Resolved and accepted</option></select></label>
    </div>`;
    const caseStatus = `<span class="badge ${statusClass(item)}">${esc(stateLabel)}</span>`;
    return `<article class="surface case-card" data-case-id="${id}">
      <div class="case-main"><div><div class="case-title-row"><h2>Transaction case</h2>${caseStatus}<span class="badge">${esc(pretty(item.match_status || item.match || "manual"))}</span></div>
        <p class="case-subtitle">Case ${esc(caseId(item))} · Date source: ${esc(item.transaction_date_source || "user entered or not recorded")} · Mapping: ${esc(item.transaction_date_mapping_confidence || "not verified")}</p>
        <p class="description">${esc(desc)}</p></div><div class="case-amount">${money(amount)}</div>
        ${dateTimeline(item)}
        <div class="case-evidence"><div class="evidence-item"><span>Candidate credit</span><strong>${candidateAmount}${item.reversal_complete ? " · full amount" : item.reversal_amount != null ? " · partial / review" : ""}</strong>${item.reversal_narration ? `<strong>${esc(item.reversal_narration)}</strong>` : ""}</div>
          <div class="evidence-item"><span>Bank value date</span><strong>${esc(dateText(item.reversal_value_date || item.value_date))}</strong></div>
          <div class="evidence-item"><span>Reference and type suggestions</span><strong>${esc((item.reference_extraction_evidence || []).map((entry) => entry.namespace).join(", ") || "Reference not identified")}</strong><strong>${esc(paymentTypes[item.type] || "Payment type unclear")} · classifier suggestion</strong></div>
          <div class="evidence-item"><span>Potential compensation</span><strong>${esc(estimate)}${item.state === "potential_compensation" || item.state === "stuck" ? " · preliminary" : ""}</strong></div></div>
      </div>
      <div class="case-body">
        ${investigation ? `<div class="evidence-item"><span>Relationship</span><strong>${esc(relationship)} · ${Math.round(Number(item.match_confidence || 0) * 100)}% matcher confidence (not a probability)</strong><strong>${matchSummary(item)}</strong>${conflict.length ? `<strong class="warning-text">Conflicts: ${conflict.map(esc).join(" · ")}</strong>` : ""}</div>` : ""}
        <details ${investigation ? "open" : ""}><summary>Outcome, evidence and assessment details</summary>
          <div class="fields"><label>What happened?<select data-field="outcome_status">${outcomeOptions(item)}</select></label></div>
          <p class="case-detail-note">Your selection is an attestation, not independent proof. A narration prediction or possible match alone does not establish failure. ${item.missing_evidence?.length ? `Still needed: ${item.missing_evidence.map(esc).join("; ")}.` : ""}</p>
          ${fields}
          ${item.rule ? `<div class="callout">${esc(item.rule.paragraph)} · ${esc(item.days_allowed)} calendar day(s) · ${money(item.rule.rate)} per late day. Formula: max(0, late days × rate − already received). The result is a preliminary estimate. <a href="${esc(item.rule.source_url)}" target="_blank" rel="noopener noreferrer">Official RBI source</a></div>` : `<div class="callout warning-callout">No estimate until the required incident and transaction-date evidence are confirmed by the backend rules engine.</div>`}
          ${item.escalation ? `<p class="case-detail-note">Ombudsman timing: ${esc(item.escalation.status || "review required")}${item.escalation.opens_on ? ` · opens ${esc(dateText(item.escalation.opens_on))}` : ""}${item.escalation.closes_on ? ` · closes ${esc(dateText(item.escalation.closes_on))}` : ""}. Check official requirements.</p>` : ""}
          <div class="case-actions"><span class="case-detail-note">Drafts are prepared for you; nothing is sent automatically.</span>
            ${claimable ? `<button class="button button-primary" data-case-draft="bank">Bank complaint</button>` : ""}
            ${escalation.eligible ? `<button class="button button-secondary" data-case-draft="ombudsman">Ombudsman draft</button>` : ""}
            <button class="button button-secondary" data-case-draft="evidence">Evidence sheet</button>
            ${claimable ? `<button class="button button-secondary" data-case-draft="reminder">Calendar reminder</button>` : ""}
          </div>
        </details>
      </div>
    </article>`;
  }
  function renderCases() {
    const cases = state.cases;
    const visible = state.caseFilter === "attention" ? cases.filter(isAttention)
      : state.caseFilter === "estimate" ? cases.filter((item) => ["potential_compensation", "stuck"].includes(item.state)) : cases;
    $("#cases-list").innerHTML = visible.map((item) => caseCard(item)).join("");
    $("#cases-empty").hidden = visible.length > 0;
    if (!visible.length) {
      $("#cases-empty h2").textContent = cases.length ? "No cases match this filter"
        : state.transactions.length ? "No possible matches found" : "No cases yet";
      $("#cases-empty p").textContent = cases.length ? "Choose another case filter to see your saved cases."
        : state.transactions.length ? "Automatic matching did not find a candidate. This does not prove that nothing went wrong. Check the parsed rows or add a failed payment you independently verified."
          : "Add a statement to see parsed transactions and possible matches.";
      const next = $("#cases-empty [data-go]");
      next.dataset.go = state.transactions.length ? "transactions" : "statements";
      next.textContent = state.transactions.length ? "Back to parsed rows" : "Add a statement";
    }
    $$("[data-case-filter]").forEach((button) => button.classList.toggle("active", button.dataset.caseFilter === state.caseFilter));
    $("#investigation-list").innerHTML = cases.filter(hasCandidate).map((item) => caseCard(item, true)).join("");
    $("#investigation-empty").hidden = cases.some(hasCandidate);
    if (!cases.some(hasCandidate)) {
      $("#investigation-empty h2").textContent = state.transactions.length ? "No possible matches found" : "No statement reviewed yet";
      $("#investigation-empty p").textContent = state.transactions.length
        ? "The automatic checks found no candidate debit-credit relationship. You can still review every parsed row."
        : "Add a statement to inspect transaction rows and possible relationships.";
      const next = $("#investigation-empty [data-go]");
      next.dataset.go = state.transactions.length ? "transactions" : "statements";
      next.textContent = state.transactions.length ? "Review parsed rows" : "Add a statement";
    }
  }
  function renderOverview() {
    $("#summary-transactions").textContent = state.transactions.length ? state.transactions.length.toLocaleString("en-IN") : "—";
    $("#summary-transactions-note").textContent = state.transactions.length ? "Rows from the current statement" : "Add a statement to begin";
    const haveAssessment = Boolean(state.importedAt || state.cases.length);
    $("#summary-attention").textContent = haveAssessment
      ? state.cases.filter(isAttention).length.toLocaleString("en-IN") : "—";
    $("#summary-matches").textContent = haveAssessment
      ? state.cases.filter(hasCandidate).length.toLocaleString("en-IN") : "—";
    const review = state.cases.filter(isAttention).slice(0, 3);
    $("#overview-review-list").classList.toggle("compact", !review.length);
    $("#overview-review-list").innerHTML = review.length ? review.map((item) => `<button class="activity-row" data-open-case="${esc(caseId(item))}"><span><strong>${money(amountFor(item))}</strong><small>${esc(labels[item.state] || pretty(item.match_status || item.state))}</small></span><span aria-hidden="true">›</span></button>`).join("")
      : `<span class="empty-icon" aria-hidden="true">✓</span><p>No cases need your attention yet.</p>`;
    if (state.importedAt) $("#recent-activity").innerHTML = `<div class="activity-row static"><span><strong>Statement reviewed</strong><small>${esc(state.importedAt.toLocaleString())} · ${state.transactions.length} parsed rows in this session</small></span><span class="badge">CURRENT SESSION</span></div>`;
    else $("#recent-activity").innerHTML = `<p class="empty-copy">Your statement review activity will appear here. No statement history is stored by the app.</p>`;
    const agent = state.agent;
    if (agent) $("#agent-summary").innerHTML = `<p class="eyebrow">OPTIONAL ACTION PLANNER · ${esc(agent.mode || "configured")}</p><ul>${(agent.actions || []).slice(0, 4).map((action) => `<li>${esc(action.detail || action.tool || "Review a case")}</li>`).join("") || "<li>No suggested next action.</li>"}</ul>`;
    else $("#agent-summary").innerHTML = `<p class="eyebrow">NEXT STEP</p><h2>Start with your statement</h2><p>Possible matches are leads. Your evidence and confirmation determine what to do next.</p>`;
  }
  function renderTransactions() {
    const query = state.transactionSearch.trim().toLowerCase();
    const diagnostic = state.reviewDiagnostics || {};
    const reviewRows = new Set([
      ...(diagnostic.unparsed_rows || []).map((item) => String(item.row)),
      ...(diagnostic.accepted_rows_with_issues || []).map((item) => String(item.row)),
      ...(diagnostic.balance_discrepancy_rows || []).map(String),
      ...(diagnostic.duplicate_groups || []).flatMap((group) => group.map(String)),
    ]);
    const caseRows = new Set(state.cases.flatMap((item) => {
      const idRow = String(item.id || "").match(/^txn-(\d+)$/)?.[1];
      return [idRow, ...(item.candidate_credit_ids || [])].filter((value) => value != null).map(String);
    }));
    const filtered = state.transactions.filter((item) => {
      const searchMatch = !query || `${item.description || ""} ${item.row || ""}`.toLowerCase().includes(query);
      const directionMatch = state.directionFilter === "all" || item.direction === state.directionFilter;
      const typeMatch = state.typeFilter === "all" || item.payment_type === state.typeFilter;
      const txDate = String(item.transaction_date || "").slice(0, 10);
      const dateMatch = (!state.dateFrom || (txDate && txDate >= state.dateFrom))
        && (!state.dateTo || (txDate && txDate <= state.dateTo));
      const reviewMatch = state.statusFilter === "all" || (state.statusFilter === "candidate" ? caseRows.has(String(item.row)) : item.reference_status === "reference identified");
      return searchMatch && directionMatch && typeMatch && dateMatch && reviewMatch;
    });
    filtered.sort((a, b) => {
      const first = a[state.transactionSort]; const second = b[state.transactionSort];
      const comparison = ["debit", "credit"].includes(state.transactionSort)
        ? Number(first || 0) - Number(second || 0) : String(first || "").localeCompare(String(second || ""));
      return state.sortDirection === "asc" ? comparison : -comparison;
    });
    const pageSize = 50; const pageCount = Math.max(1, Math.ceil(filtered.length / pageSize));
    state.page = Math.min(state.page, pageCount - 1);
    const pageRows = filtered.slice(state.page * pageSize, (state.page + 1) * pageSize);
    $("#transaction-count").textContent = state.transactions.length
      ? `${filtered.length} of ${state.transactions.length} parsed rows · descriptions have reference-like identifiers redacted`
      : "No statement loaded";
    $("#transaction-empty").hidden = filtered.length > 0;
    if (!filtered.length) {
      $("#transaction-empty h2").textContent = state.transactions.length ? "No transactions match these filters" : "No statement rows to show";
      $("#transaction-empty p").textContent = state.transactions.length ? "Clear a filter or search for a different description or row." : "Import a statement to inspect its parsed transactions.";
    }
    $("#transaction-rows").innerHTML = pageRows.map((item) => `<tr tabindex="0" data-transaction-row="${esc(item.row)}">
      <td class="date-cell" data-label="Transaction date">${esc(dateText(item.transaction_date))}</td>
      <td class="date-cell" data-label="Value date">${esc(dateText(item.value_date))}</td>
      <td class="description-cell" data-label="Description">${esc(item.description || "Not available")}</td>
      <td data-label="Type">${esc(paymentTypes[item.payment_type] || pretty(item.payment_type))}</td>
      <td class="numeric" data-label="Debit">${Number(item.debit || 0) ? money(item.debit) : "—"}</td>
      <td class="numeric" data-label="Credit">${Number(item.credit || 0) ? money(item.credit) : "—"}</td>
      <td data-label="Reference"><span class="status-chip ${item.reference_status === "reference identified" ? "good" : ""}">${esc(item.reference_status)}</span></td>
      <td data-label="Automated check"><span class="status-chip ${reviewRows.has(String(item.row)) || item.transaction_date_verified === false ? "warn" : ""}">${reviewRows.has(String(item.row)) || item.transaction_date_verified === false ? "Review" : "No flag"}</span></td></tr>`).join("");
    $("#transaction-pagination").hidden = filtered.length <= pageSize;
    $("#page-status").textContent = `Page ${state.page + 1} of ${pageCount}`;
    $("#previous-page").disabled = state.page === 0;
    $("#next-page").disabled = state.page >= pageCount - 1;
  }
  function resetTransactionFilters() {
    state.transactionSearch = ""; state.directionFilter = "all"; state.statusFilter = "all";
    state.typeFilter = "all"; state.dateFrom = ""; state.dateTo = ""; state.page = 0;
    $("#transaction-search").value = ""; $("#direction-filter").value = "all";
    $("#status-filter").value = "all"; $("#type-filter").value = "all";
    $("#date-from").value = ""; $("#date-to").value = "";
  }
  function diagnosticLabel(code) {
    return ({ date_missing_or_unparsed: "Date missing or unrecognized",
      direction_missing_or_unrecognized: "Debit/credit direction missing or unrecognized",
      amount_missing_or_zero: "Amount missing or zero", not_parsed: "Row not parsed",
      not_parsed_or_unsupported_record: "Record not parsed or unsupported",
      transaction_date_missing_or_unparsed: "Transaction date missing or unrecognized",
      description_missing: "Description missing" })[code] || pretty(code);
  }
  function reviewIssues() {
    const report = state.reviewDiagnostics || {};
    const issues = [];
    for (const item of report.unparsed_rows || []) {
      issues.push({ row: item.row, detail: (item.reasons || []).map(diagnosticLabel).join("; ") });
    }
    for (const item of report.accepted_rows_with_issues || []) {
      issues.push({ row: item.row, detail: (item.issues || []).map(diagnosticLabel).join("; ") });
    }
    for (const group of report.duplicate_groups || []) {
      issues.push({ row: group[0], detail: `Possible duplicate rows: ${group.join(", ")}` });
    }
    for (const row of report.balance_discrepancy_rows || []) {
      issues.push({ row, detail: "Running balance step does not reconcile within the parser tolerance" });
    }
    for (const row of report.blank_rows || []) issues.push({ row, detail: "Blank source row" });
    return issues.sort((a, b) => Number(a.row) - Number(b.row));
  }
  function renderReviewDiagnostics() {
    const report = state.reviewDiagnostics;
    const panel = $("#review-report");
    panel.hidden = !report;
    if (!report) return;
    $("#date-mapping-notice").hidden = !state.mapping?.requires_user_confirmation;
    $("#review-upload-status").textContent = `${Number(report.accepted_rows || 0).toLocaleString("en-IN")} parsed row(s) are ready to review. The app does not intentionally retain the uploaded file; case records are stored in this browser.`;
    const issues = reviewIssues();
    $("#review-report-counts").innerHTML = `<span><strong>${Number(report.source_nonempty_rows || 0).toLocaleString("en-IN")}</strong> nonblank source rows</span>
      <span><strong>${Number(report.accepted_rows || 0).toLocaleString("en-IN")}</strong> parsed</span>
      <span><strong>${(report.unparsed_rows || []).length.toLocaleString("en-IN")}</strong> not parsed</span>
      <span><strong>${(report.accepted_rows_with_issues || []).length.toLocaleString("en-IN")}</strong> parsed with warnings</span>
      <span><strong>${(report.duplicate_groups || []).length.toLocaleString("en-IN")}</strong> possible duplicate groups</span>
      <span><strong>${(report.balance_discrepancy_rows || []).length.toLocaleString("en-IN")}</strong> balance discrepancies</span>
      <span><strong>${(report.blank_rows || []).length.toLocaleString("en-IN")}</strong> blank rows</span>`;
    $("#review-issue-list").innerHTML = issues.length
      ? issues.map((item) => `<li><strong>Source row ${esc(item.row)}</strong> · ${esc(item.detail)}</li>`).join("")
      : "<li>No automated discrepancies were flagged.</li>";
    $("#review-issue-count").textContent = `${issues.length.toLocaleString("en-IN")} row-level finding(s)`;
    $("#download-parsed").disabled = !state.transactions.length;
    $("#download-discrepancies").disabled = !report;
  }
  function renderDocuments() {
    const select = $("#document-case");
    const prior = state.selectedDocumentCase || select.value;
    select.innerHTML = `<option value="">Select a case</option>${state.cases.map((item) => `<option value="${esc(caseId(item))}">${money(amountFor(item))} · ${esc(dateText(item.transaction_date || item.debit_date))} · ${esc(labels[item.state] || pretty(item.state))}</option>`).join("")}`;
    if (state.cases.some((item) => caseId(item) === prior)) select.value = prior;
    state.selectedDocumentCase = select.value;
    const selected = state.cases.find((item) => caseId(item) === select.value);
    $$("[data-document-kind]").forEach((button) => {
      button.disabled = !selected || (button.dataset.documentKind === "bank" && !["potential_compensation", "stuck"].includes(selected.state))
        || (button.dataset.documentKind === "ombudsman" && !selected.escalation?.eligible);
    });
  }
  function render() {
    renderOverview(); renderCases(); renderTransactions(); renderDocuments(); renderReviewDiagnostics();
  }
  async function assessCurrent(readCount) {
    save();
    if (!state.cases.length) { state.agent = null; render(); return; }
    // The API caps each request at 500 cases; assess larger statements in batches.
    const assessedCases = [];
    for (let offset = 0; offset < state.cases.length; offset += 500) {
      const data = await api("/api/assess", { cases: state.cases.slice(offset, offset + 500) });
      assessedCases.push(...data.cases);
    }
    state.cases = assessedCases; save();
    if (readCount != null) state.readCount = readCount;
    if (state.plannerEnabled && state.aiAvailable) {
      const plannerCases = [...state.cases].sort((a, b) => Number(b.owed || 0) - Number(a.owed || 0)).slice(0, 30);
      try { state.agent = await api("/api/agent", { cases: plannerCases }); } catch { state.agent = null; }
    } else state.agent = null;
    render();
  }
  function populateMapping(headers) {
    const form = $("#mapping");
    const automatic = `<option value="">Automatic mapping</option>`;
    for (const select of $$('select[name="transaction_date"], select[name="value_date"], select[name="narration"], select[name="reference"], select[name="debit"], select[name="credit"], select[name="balance"]', form)) {
      select.innerHTML = automatic + headers.map((header, index) => `<option value="@index:${index}">${esc(header || `Column ${index + 1}`)} · ${index + 1}</option>`).join("");
    }
    form.hidden = false;
  }
  function preselectMapping(data) {
    const headers = data.column_headers || [];
    state.headers = headers; populateMapping(headers);
    const mapping = data.date_mapping || {};
    for (const field of ["transaction_date", "value_date"]) {
      const column = mapping[field]?.column_index;
      if (column != null) $(`#mapping [name="${field}"]`).value = `@index:${column}`;
    }
    $("#mapping [name=transaction_date_confirmed]").checked = false;
    $("#mapping [name=transaction_date_confirmed]").required = true;
    setStatus("Check the statement header, choose the payment transaction-date column, and confirm it below. Value Date remains separate.", "info");
  }
  function showProcessing(data) {
    const report = data.processing_report || {};
    const box = $("#processing-summary");
    box.hidden = false;
    box.innerHTML = `<strong>${esc(report.rows_accepted ?? data.transactions_read ?? 0)} rows parsed</strong> · ${esc(report.rows_ignored ?? data.rows_skipped ?? 0)} ignored · ${esc(report.rows_requiring_review ?? 0)} require review · ${esc(report.possible_duplicate_rows ?? 0)} possible duplicates. Parsed rows do not establish parser accuracy or complete source coverage. <button type="button" class="text-button" id="adjust-mapping">Adjust column mapping</button>`;
    $("#adjust-mapping").addEventListener("click", () => preselectMapping(data), { once: true });
  }
  function setUploadBusy(busy) {
    state.busy = busy;
    $("#choose-file").setAttribute("aria-disabled", String(busy));
    $("#file").disabled = busy;
    $("#sample").disabled = busy;
    const submit = $("#mapping button[type=submit]");
    if (submit) submit.disabled = busy;
  }
  function showSelectedFile(file) {
    const display = $("#selected-file");
    display.hidden = !file;
    $("#selected-file-name").textContent = file?.name || "";
    $("#selected-file-size").textContent = file ? `${(file.size / 1_000_000).toFixed(2)} MB` : "";
  }
  async function loadAudit(request) {
    if (state.busy) return;
    setUploadBusy(true); $("#upload-progress").hidden = false; setStatus("");
    try {
      const data = await (typeof request === "function" ? request() : request);
      resetTransactionFilters();
      state.cases = data.cases || [];
      state.transactions = data.transactions || [];
      state.processing = data.processing_report || null;
      state.reviewDiagnostics = data.review_diagnostics || null;
      state.mapping = data.date_mapping || null;
      state.headers = data.column_headers || [];
      state.importedAt = new Date();
      if (data.date_mapping?.requires_user_confirmation) preselectMapping(data);
      else { $("#mapping").hidden = true; setStatus(""); }
      if (state.pendingFile && !data.date_mapping?.requires_user_confirmation) { state.pendingFile = null; state.pendingMapping = null; }
      showProcessing(data);
      await assessCurrent(data.transactions_read);
      render();
      switchRoute("transactions");
      if (data.date_mapping?.requires_user_confirmation) {
        notify("Your rows are ready to review. Confirm the transaction-date column before using deadlines.");
      } else setStatus("Statement parsed. Review the rows and any candidate relationships before relying on them.", "success");
    } catch (error) {
      if (error.detail?.error === "columns" && Array.isArray(error.detail.headers)) {
        state.headers = error.detail.headers; populateMapping(state.headers);
        setStatus("Choose the transaction, description, debit and credit columns, then read the statement again.");
        navigate("statements");
      } else {
        setStatus(error.message || "Could not read this statement. Try another file or review its columns.");
      }
    } finally {
      setUploadBusy(false); $("#upload-progress").hidden = true;
    }
  }
  function validateFile(file) {
    if (!file) return false;
    if (state.busy) { setStatus("Please wait for the current statement review to finish.", "info"); return false; }
    state.pendingFile = null;
    showSelectedFile(file);
    const name = file.name.toLowerCase();
    if (!name.endsWith(".csv") && !name.endsWith(".xlsx")) { setStatus("Choose a CSV or XLSX file."); return false; }
    if (file.size > 2_000_000) { setStatus("This file is larger than the 2 MB limit."); return false; }
    state.pendingFile = file; $("#processing-summary").hidden = true;
    return true;
  }
  function auditFile(mapping = null) {
    if (!state.pendingFile) { setStatus("Choose a statement file first."); return Promise.resolve(); }
    const body = new FormData(); body.append("file", state.pendingFile);
    if (mapping) body.append("mapping", JSON.stringify(mapping));
    return loadAudit(() => api("/api/audit", body));
  }
  function mappingFromForm(form) {
    const values = Object.fromEntries(new FormData(form));
    for (const field of ["transaction_date", "value_date", "narration", "reference", "debit", "credit", "balance"]) {
      if (values[field]?.startsWith("@index:")) { values[`${field}_index`] = values[field].slice(7); delete values[field]; }
      if (!values[field]) delete values[field];
    }
    for (const key of Object.keys(values)) if (!values[key]) delete values[key];
    return values;
  }
  function showTransactionDetail(row) {
    const item = state.transactions.find((transaction) => String(transaction.row) === String(row));
    if (!item) return;
    $("#transaction-dialog-title").textContent = `Statement row ${item.row}`;
    $("#transaction-detail").innerHTML = `<div class="detail-grid">
      ${[["Transaction date", dateText(item.transaction_date)], ["Value date", dateText(item.value_date)],
        ["Transaction date source", `${item.transaction_date_source || "Not recorded"} · ${item.transaction_date_verified ? "user-confirmed mapping" : item.transaction_date_mapping_confidence || "not verified"}`],
        ["Value date source", item.value_date_source || "Not recorded"],
        ["Description", item.description || "Not available"], ["Payment type", paymentTypes[item.payment_type] || pretty(item.payment_type)],
        ["Debit", money(item.debit)], ["Credit", money(item.credit)], ["Balance", money(item.balance)],
        ["Reference status", item.reference_status], ["Reference categories", (item.reference_categories || []).join(", ") || "Not identified"]]
        .map(([label, value]) => `<div><span>${esc(label)}</span><strong>${esc(value)}</strong></div>`).join("")}</div>`;
    $("#transaction-dialog").showModal();
  }
  function updateOutcome(item, value) {
    item.outcome_status = value;
    item.confirmed_failed = value === "failed" ? true : value === "successful" ? false : null;
  }
  async function onCaseField(event) {
    const field = event.target.dataset.field;
    if (!field) return;
    const card = event.target.closest("[data-case-id]");
    const item = state.cases.find((candidate) => caseId(candidate) === card?.dataset.caseId);
    if (!item) return;
    if (field === "outcome_status") updateOutcome(item, event.target.value);
    else if (field === "match_review_decision") {
      item.match_review_decision = event.target.value;
      item.match_verified = event.target.value === "confirmed" || event.target.value === "partial_reversal";
      item.reversal_complete = event.target.value === "confirmed"
        && item.reversal_amount != null && Number(item.reversal_amount) === Number(amountFor(item));
    }
    else if (event.target.type === "checkbox") item[field] = event.target.checked;
    else if (field === "compensation_received") item[field] = Math.max(0, Number(event.target.value) || 0);
    else if (field === "ombudsman_wait_days") item[field] = event.target.value ? Number(event.target.value) : null;
    else item[field] = event.target.value || null;
    if (field === "bank_reply") item.reply_date = event.target.value === "none" ? null : new Date().toLocaleDateString("en-CA");
    try { await assessCurrent(); } catch (error) { notify(error.message); }
  }
  async function generateDraft(item, kind, language = "en") {
    const request = { case: item, kind, language };
    const data = await api("/api/draft", request);
    if (kind === "reminder") { download("paisawapas-reminder.ics", data.text, "text/calendar"); notify("Calendar reminder downloaded."); return; }
    state.draft = { caseId: caseId(item), kind, language };
    $("#draft-text").value = data.text;
    $("#languages").hidden = kind !== "bank";
    $$("#languages button").forEach((button) => button.setAttribute("aria-pressed", String(button.dataset.lang === language)));
    $("#draft-title").textContent = kind === "ombudsman" ? "Ombudsman draft" : kind === "evidence" ? "Evidence sheet" : "Bank complaint draft";
    $("#draft").showModal();
    const preview = $("#document-editor");
    if (preview) { preview.value = data.text; $("#document-preview-empty").hidden = true; $("#document-preview-content").hidden = false; }
  }
  function csvCell(value) {
    let text = String(value ?? "");
    if (/^[\s]*[=+\-@]/.test(text)) text = `'${text}`;
    return `"${text.replaceAll('"', '""')}"`;
  }
  function downloadParsedRows() {
    if (!state.transactions.length) return;
    if (!window.confirm("This export contains financial dates, amounts, and descriptions. Descriptions may still contain personal details. Save it only on a private device.")) return;
    const fields = ["row", "transaction_date", "value_date", "description", "debit", "credit", "balance", "payment_type", "reference_status"];
    const lines = [fields.map(csvCell).join(","), ...state.transactions.map((item) =>
      fields.map((field) => csvCell(field === "payment_type" ? item.payment_type
        : field === "reference_status" ? item.reference_status : item[field])).join(","))];
    download("paisawapas-parsed-review.csv", `\ufeff${lines.join("\r\n")}\r\n`, "text/csv;charset=utf-8");
  }
  function downloadDiscrepancies() {
    const rows = [["source_row", "finding"]];
    for (const item of state.reviewDiagnostics?.unparsed_rows || []) {
      for (const reason of item.reasons || []) rows.push([item.row, diagnosticLabel(reason)]);
    }
    for (const item of state.reviewDiagnostics?.accepted_rows_with_issues || []) {
      for (const issue of item.issues || []) rows.push([item.row, diagnosticLabel(issue)]);
    }
    for (const group of state.reviewDiagnostics?.duplicate_groups || []) rows.push([group[0], `Possible duplicate rows: ${group.join(", ")}`]);
    for (const row of state.reviewDiagnostics?.balance_discrepancy_rows || []) rows.push([row, "Running balance step discrepancy"]);
    for (const row of state.reviewDiagnostics?.blank_rows || []) rows.push([row, "Blank source row"]);
    download("paisawapas-row-findings.csv", `\ufeff${rows.map((line) => line.map(csvCell).join(",")).join("\r\n")}\r\n`, "text/csv;charset=utf-8");
  }
  function download(name, text, type = "text/plain") {
    const link = document.createElement("a"); const url = URL.createObjectURL(new Blob([text], { type }));
    link.href = url; link.download = name; document.body.append(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  function clearCases() {
    if (!window.confirm("Delete all cases saved in this browser? This cannot be undone.")) return;
    state.cases = []; state.transactions = []; state.processing = null; state.reviewDiagnostics = null; state.importedAt = null; state.agent = null; state.pendingFile = null; state.pendingMapping = null;
    try { localStorage.removeItem(CASE_KEY); } catch { /* The in-memory copy is still cleared. */ }
    $("#file").value = ""; showSelectedFile(null); $("#mapping").reset(); $("#mapping").hidden = true; $("#processing-summary").hidden = true;
    $("#manual-case").reset(); $("#document-editor").value = ""; $("#document-preview-content").hidden = true;
    $("#document-preview-empty").hidden = false; $("#draft-text").value = "";
    if ($("#draft").open) $("#draft").close();
    if ($("#transaction-dialog").open) $("#transaction-dialog").close();
    $("#transaction-detail").replaceChildren();
    state.draft = null; state.selectedDocumentCase = ""; state.mapping = null; state.headers = [];
    $("#status").textContent = "";
    updateStorageStatus(); render(); notify("Saved cases, statement rows, and open document previews cleared from this page.");
  }
  function updateStorageStatus() {
    try { const stored = JSON.parse(localStorage.getItem(CASE_KEY) || "[]"); $("#storage-status").textContent = `${stored.length} case(s) saved in this browser's local storage. This storage is not encrypted.`; }
    catch { $("#storage-status").textContent = "Browser storage is unavailable or unreadable. Current cases may exist only until this page closes."; }
  }
  async function checkHealth() {
    try { const health = await api("/api/health"); state.aiAvailable = Boolean(health.ai); $("#ai-status").textContent = health.ai ? "An optional planner is configured on this server. It remains off until you enable it." : "No optional AI provider is configured. Core parsing and rule assessment still work."; $("#planner-consent").disabled = !health.ai; if (state.aiAvailable && state.plannerEnabled && state.cases.length) assessCurrent().catch(() => notify("The action planner could not be reached.")); }
    catch { $("#ai-status").textContent = "Planner configuration could not be checked. Core parsing and rule assessment are separate."; }
  }

  document.addEventListener("click", async (event) => {
    const routeLink = event.target.closest("[data-route]");
    if (routeLink) { event.preventDefault(); if (routeLink.dataset.document) state.documentKind = routeLink.dataset.document; navigate(routeLink.dataset.route); return; }
    const go = event.target.closest("[data-go]");
    if (go) { navigate(go.dataset.go); return; }
    const caseLink = event.target.closest("[data-open-case]");
    if (caseLink) { state.caseFilter = "all"; navigate("cases"); requestAnimationFrame(() => { const card = $(`[data-case-id="${CSS.escape(caseLink.dataset.openCase)}"]`); card?.scrollIntoView({ behavior: "smooth", block: "start" }); card?.querySelector("details")?.setAttribute("open", ""); }); return; }
    const filter = event.target.closest("[data-case-filter]");
    if (filter) { state.caseFilter = filter.dataset.caseFilter; renderCases(); return; }
    const documentButton = event.target.closest("[data-document-kind]");
    if (documentButton) {
      const item = state.cases.find((candidate) => caseId(candidate) === $("#document-case").value);
      if (!item) { notify("Select a case first."); return; }
      try { await generateDraft(item, documentButton.dataset.documentKind); } catch (error) { notify(error.message); }
      return;
    }
    const caseDraft = event.target.closest("[data-case-draft]");
    if (caseDraft) {
      const item = state.cases.find((candidate) => caseId(candidate) === caseDraft.closest("[data-case-id]")?.dataset.caseId);
      if (item) try { await generateDraft(item, caseDraft.dataset.caseDraft); } catch (error) { notify(error.message); }
      return;
    }
    const transaction = event.target.closest("[data-transaction-row]");
    if (transaction) { showTransactionDetail(transaction.dataset.transactionRow); return; }
    const sortButton = event.target.closest("[data-sort]");
    if (sortButton) {
      if (state.transactionSort === sortButton.dataset.sort) state.sortDirection = state.sortDirection === "asc" ? "desc" : "asc";
      else { state.transactionSort = sortButton.dataset.sort; state.sortDirection = "desc"; }
      state.page = 0; renderTransactions(); return;
    }
    if (event.target.closest("#previous-page")) { state.page = Math.max(0, state.page - 1); renderTransactions(); return; }
    if (event.target.closest("#next-page")) { state.page += 1; renderTransactions(); return; }
    if (event.target.closest("#download-parsed")) { downloadParsedRows(); return; }
    if (event.target.closest("#download-discrepancies")) { downloadDiscrepancies(); return; }
    if (event.target.closest("#theme-toggle, #theme-setting")) toggleTheme();
    if (event.target.closest("#sidebar-collapse")) setSidebarCollapsed(!document.documentElement.classList.contains("sidebar-collapsed"));
    if (event.target.closest("#menu-toggle")) $("#sidebar").classList.contains("open") ? closeMobileNav() : openMobileNav();
    if (event.target.closest("#mobile-scrim")) closeMobileNav();
    if (event.target.closest("#sample")) { state.pendingFile = null; state.pendingMapping = null; await loadAudit(() => api("/api/sample")); }
    if (event.target.closest("#clear")) clearCases();
    if (event.target.closest("#close")) $("#draft").close();
    const closeDialog = event.target.closest("[data-close-dialog]");
    if (closeDialog) $(`#${closeDialog.dataset.closeDialog}`).close();
    if (event.target.closest("#copy")) {
      try { await navigator.clipboard.writeText($("#draft-text").value); notify("Draft copied."); }
      catch { $("#draft-text").select(); notify("Select and copy the draft text."); }
    }
    if (event.target.closest("#document-copy")) {
      try { await navigator.clipboard.writeText($("#document-editor").value); notify("Document copied."); }
      catch { $("#document-editor").select(); notify("Select and copy the document text."); }
    }
    if (event.target.closest("#document-download")) download("paisawapas-draft.txt", $("#document-editor").value);
    if (event.target.closest("#document-print")) window.print();
    if (event.target.closest("#mail")) {
      const body = encodeURIComponent($("#draft-text").value);
      window.location.href = `mailto:?subject=${encodeURIComponent("PaisaWapas complaint draft")}&body=${body}`;
    }
    const language = event.target.closest("#languages [data-lang]");
    if (language && state.draft) {
      const item = state.cases.find((candidate) => caseId(candidate) === state.draft.caseId);
      if (item) try { await generateDraft(item, state.draft.kind, language.dataset.lang); } catch (error) { notify(error.message); }
    }
  });
  document.addEventListener("change", (event) => {
    if (event.target.matches("#file")) { const file = event.target.files?.[0]; event.target.value = ""; if (validateFile(file)) auditFile(state.pendingMapping); }
    if (event.target.matches("#mapping")) return;
    if (event.target.matches("[data-field]")) onCaseField(event);
    if (event.target.matches("#direction-filter")) { state.directionFilter = event.target.value; renderTransactions(); }
    if (event.target.matches("#status-filter")) { state.statusFilter = event.target.value; renderTransactions(); }
    if (event.target.matches("#type-filter")) { state.typeFilter = event.target.value; state.page = 0; renderTransactions(); }
    if (event.target.matches("#date-from")) { state.dateFrom = event.target.value; state.page = 0; renderTransactions(); }
    if (event.target.matches("#date-to")) { state.dateTo = event.target.value; state.page = 0; renderTransactions(); }
    if (event.target.matches("#document-case")) { state.selectedDocumentCase = event.target.value; renderDocuments(); }
    if (event.target.matches("#planner-consent")) {
      state.plannerEnabled = event.target.checked;
      try { localStorage.setItem("paisawapas-planner-consent", String(state.plannerEnabled)); } catch { /* Session consent still applies. */ }
      if (state.plannerEnabled && state.aiAvailable && state.cases.length) assessCurrent().catch(() => notify("The action planner could not be reached."));
      else { state.agent = null; renderOverview(); }
    }
  });
  document.addEventListener("input", (event) => {
    if (event.target.matches("#document-editor")) $("#document-preview-empty").hidden = true;
  });
  $("#mapping").addEventListener("submit", (event) => {
    event.preventDefault();
    if (!$("#mapping [name=transaction_date_confirmed]").checked) { setStatus("Confirm the transaction-date column before using dates in an assessment."); $("#mapping [name=transaction_date_confirmed]").focus(); return; }
    const mapping = mappingFromForm(event.currentTarget);
    if (state.pendingFile) auditFile(mapping);
    else { state.pendingMapping = mapping; setStatus("Select the statement again to apply this column mapping.", "info"); $("#file").click(); }
  });
  $("#manual-case").addEventListener("submit", async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget));
    const manualCase = { id: `manual-${Date.now()}`, amount: Number(values.amount),
      reference: values.reference || "", transaction_date: values.transaction_date,
      debit_date: values.transaction_date, transaction_date_verified: true,
      transaction_date_mapping_confidence: "user_entered", type: values.type,
      incident: values.incident, domestic_transaction: values.domestic_transaction === "on",
      confirmed_failed: true, outcome_status: "failed", outcome_evidence_type: "none",
      match: "manual", match_classification: "NO_MATCH", match_status: "no_match",
      relationship_kind: "unknown", match_verified: false, match_review_decision: "unreviewed",
      reversal_complete: true, compensation_received: 0, bank_reply: "none" };
    state.cases.push(manualCase); state.caseFilter = "all"; event.currentTarget.reset();
    const panel = event.currentTarget.closest("details"); if (panel) panel.open = false;
    try { await assessCurrent(); renderCases(); notify("Manual case added. Check its assessment and evidence."); }
    catch (error) { state.cases = state.cases.filter((item) => item.id !== manualCase.id); save(); notify(error.message); }
  });
  for (const name of ["dragenter", "dragover"]) $("#drop-zone").addEventListener(name, (event) => { event.preventDefault(); $("#drop-zone").classList.add("drag-active"); });
  for (const name of ["dragleave", "drop"]) $("#drop-zone").addEventListener(name, (event) => { event.preventDefault(); $("#drop-zone").classList.remove("drag-active"); });
  $("#drop-zone").addEventListener("drop", (event) => { const file = event.dataTransfer?.files?.[0]; if (validateFile(file)) auditFile(state.pendingMapping); });
  $("#transaction-search").addEventListener("input", (event) => { state.transactionSearch = event.target.value; state.page = 0; renderTransactions(); });
  $("#draft").addEventListener("click", (event) => { if (event.target === $("#draft")) $("#draft").close(); });
  $("#transaction-dialog").addEventListener("click", (event) => { if (event.target === $("#transaction-dialog")) $("#transaction-dialog").close(); });
  window.addEventListener("hashchange", () => switchRoute(location.hash.slice(1) || "overview", true));
  window.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeMobileNav();
    if (event.key === "Tab" && $("#sidebar").classList.contains("open")) {
      const focusable = $$('a[href], button:not(:disabled)', $("#sidebar"));
      const first = focusable[0]; const last = focusable.at(-1);
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
    }
  });
  document.addEventListener("keydown", (event) => {
    if (event.target.matches("[data-transaction-row]") && ["Enter", " "].includes(event.key)) {
      event.preventDefault(); showTransactionDetail(event.target.dataset.transactionRow);
    }
  });

  try { const saved = JSON.parse(localStorage.getItem(CASE_KEY) || "[]"); state.cases = Array.isArray(saved) ? saved : []; }
  catch { state.cases = []; }
  try { state.plannerEnabled = localStorage.getItem("paisawapas-planner-consent") === "true"; $("#planner-consent").checked = state.plannerEnabled; }
  catch { state.plannerEnabled = false; }
  try { setTheme(localStorage.getItem(THEME_KEY) || "light"); } catch { setTheme("light"); }
  try { setSidebarCollapsed(localStorage.getItem("paisawapas-sidebar-collapsed") === "true"); } catch { setSidebarCollapsed(false); }
  updateStorageStatus(); checkHealth();
  switchRoute(location.hash.slice(1) || "overview", true);
  if (state.cases.length) assessCurrent().catch(() => { render(); notify("Saved cases could not be assessed. Your browser copy remains available."); });
})();
