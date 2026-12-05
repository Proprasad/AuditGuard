/**
 * Reports view: the register of AML Investigation Disposition Reports, with filters, CSV download, a link to each
 * printable report, "STR decision pending (N days)" badges, and (senior reviewers only) forms to reassign an
 * investigation and to record an STR filing decision. The server enforces every role; hiding the forms is cosmetic.
 */

const STATUS_TAG = { DRAFT: "tag-warn", DECIDED: "tag-info", FINAL: "tag-ok" };

function isSenior(api) {
  return ["senior_reviewer", "admin"].includes(api.currentRole());
}

/** Open the printable report in a new tab (fetched with the Bearer token; a plain navigation would get 401). */
export async function openReportWindow(api, threadId, onError) {
  const win = window.open("", "_blank");
  try {
    const html = await api.getReportHtml(threadId);
    const url = URL.createObjectURL(new Blob([html], { type: "text/html" }));
    if (win) win.location.href = url;
    else window.open(url, "_blank");
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  } catch (err) {
    if (win) win.close();
    onError(err);
  }
}

function strBadge(row, esc) {
  if (row.str_status && row.str_status.startsWith("STR decision pending")) {
    return `<span class="tag-badge tag-danger">${esc(row.str_status)}</span>`;
  }
  return esc(row.str_status || "-");
}

function rowHtml(row, esc, senior) {
  const actions = [`<button class="btn-action rep-open" data-tid="${esc(row.thread_id)}">Disposition report</button>`];
  if (senior) {
    actions.push(`<button class="btn-action rep-assign" data-tid="${esc(row.thread_id)}">Reassign</button>`);
    if (row.case_id && row.human_decision === "escalate_str") {
      actions.push(`<button class="btn-action rep-str" data-cid="${esc(row.case_id)}">Record STR</button>`);
    }
  }
  const integrity = row.integrity === "mismatch" ? `<span class="tag-badge tag-danger">MISMATCH</span>` : esc(row.integrity);
  return `
    <tr>
      <td><strong><code>${esc(row.alert_id)}</code></strong><br/><code style="font-size:.75rem;">${esc(row.thread_id)}</code></td>
      <td><span class="tag-badge ${STATUS_TAG[row.report_status] || ""}">${esc(row.report_status)}</span></td>
      <td>${esc(row.alert_category)}</td>
      <td>${esc(row.outcome)}</td>
      <td>${esc(row.investigator)}${row.four_eyes_warning === "Y" ? ` <span class="tag-badge tag-danger">four-eyes</span>` : ""}</td>
      <td>${esc(row.resolved_at_utc || row.resolution_status)}</td>
      <td>${strBadge(row, esc)}</td>
      <td>${row.override === "Y" ? "Override" : "-"}</td>
      <td>${integrity}</td>
      <td>${actions.join(" ")}</td>
    </tr>`;
}

function filtersHtml() {
  return `
    <form class="rep-filters" style="display:flex;gap:8px;flex-wrap:wrap;align-items:end;margin-bottom:12px;">
      <label>Status<br/><select name="status"><option value="">All</option><option>DRAFT</option><option>DECIDED</option><option>FINAL</option></select></label>
      <label>Category<br/><select name="category"><option value="">All</option><option>TRANSACTION_MONITORING</option><option>SANCTIONS_SCREENING</option><option>PEP_SCREENING</option><option>KYC_REVIEW</option><option>ADVERSE_MEDIA</option><option>OTHER</option></select></label>
      <label>Started from<br/><input type="date" name="from"/></label>
      <label>to<br/><input type="date" name="to"/></label>
      <button type="submit" class="btn-action">Apply</button>
      <button type="button" class="btn-action rep-csv">Download CSV</button>
    </form>`;
}

function filterParams(form) {
  const out = {};
  new FormData(form).forEach((v, k) => {
    if (v) out[k] = v;
  });
  return out;
}

function assignForm(esc, threadId) {
  return `
    <form class="rep-form">
      <p>Reassign <code>${esc(threadId)}</code>. Your identity is taken from your sign-in.</p>
      <label>New owner (username)<br/><input name="assignee" required maxlength="64"/></label><br/>
      <label>Reason<br/><textarea name="reason" maxlength="1000" rows="3" style="width:100%;"></textarea></label>
      <div class="rep-msg" style="color:#fca5a5;min-height:1.2em;"></div>
      <button type="submit" class="btn-action">Reassign</button>
    </form>`;
}

function strForm(esc, caseId) {
  return `
    <form class="rep-form">
      <p>Record the STR filing decision for <code>${esc(caseId)}</code>. AuditGuard never files with FIU-IND: this records
      a filing (or a decision not to file) made outside the system. Corrections append a new record.</p>
      <label>Filed<br/><select name="filed"><option value="Y">Y - filed</option><option value="N">N - not filed</option></select></label><br/>
      <label>Filing reference<br/><input name="filing_reference" maxlength="64"/></label><br/>
      <label>Filed on<br/><input type="date" name="filed_on"/></label><br/>
      <label>Regulatory category<br/><select name="regulatory_category"><option value="">-</option><option>STR</option><option>CTR</option><option>NTR</option><option>CBWTR</option><option>CCR</option><option>NOT_REPORTABLE</option></select></label><br/>
      <label>Reason for a category other than STR<br/><input name="category_reason" maxlength="1000"/></label><br/>
      <label>Reason not filed (required for N)<br/><textarea name="not_filed_reason" maxlength="2000" rows="3" style="width:100%;"></textarea></label>
      <div class="rep-msg" style="color:#fca5a5;min-height:1.2em;"></div>
      <button type="submit" class="btn-action">Record</button>
    </form>`;
}

function bindForm(ui, submit, done) {
  const form = document.querySelector("#modalBody .rep-form");
  if (!form) return;
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await submit(filterParams(form));
      ui.closeModal();
      done();
    } catch (err) {
      form.querySelector(".rep-msg").textContent = err.message;
    }
  });
}

/** Render the register into `subView`. `ui` = { esc, openModal, closeModal, onAuthError }. */
export async function renderReportsView(subView, api, ui, params = {}) {
  const { esc } = ui;
  const data = await api.getReportRegister(params);
  const senior = isSenior(api);
  subView.innerHTML = `
    <div class="panel-card">
      <div class="panel-header"><h2 class="inv-title">Disposition Reports (${data.total} investigations)</h2></div>
      <p style="font-size:.8rem;color:#fca5a5;">CONFIDENTIAL - internal compliance records. Must not be disclosed to the customer (tipping-off prohibition).</p>
      ${filtersHtml()}
      <table class="data-table">
        <thead><tr><th>Alert / thread</th><th>Status</th><th>Alert type</th><th>Outcome</th><th>Investigator</th>
          <th>Resolved</th><th>SAR / STR</th><th>Override</th><th>Integrity</th><th>Actions</th></tr></thead>
        <tbody>${data.items.map((r) => rowHtml(r, esc, senior)).join("") || `<tr><td colspan="10">No investigations</td></tr>`}</tbody>
      </table>
    </div>`;
  const form = subView.querySelector(".rep-filters");
  Object.entries(params).forEach(([k, v]) => {
    if (form.elements[k]) form.elements[k].value = v;
  });
  const reload = () => renderReportsView(subView, api, ui, filterParams(form));
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    reload();
  });
  subView.querySelector(".rep-csv").addEventListener("click", async () => {
    const csv = await api.getReportRegisterCsv(filterParams(form));
    const url = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = "disposition_register.csv";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  });
  subView.querySelectorAll(".rep-open").forEach((b) =>
    b.addEventListener("click", () => openReportWindow(api, b.dataset.tid, ui.onAuthError)));
  subView.querySelectorAll(".rep-assign").forEach((b) =>
    b.addEventListener("click", () => {
      ui.openModal("Reassign investigation", assignForm(esc, b.dataset.tid));
      bindForm(ui, (body) => api.reassignInvestigation(b.dataset.tid, body), reload);
    }));
  subView.querySelectorAll(".rep-str").forEach((b) =>
    b.addEventListener("click", () => {
      ui.openModal("Record STR filing decision", strForm(esc, b.dataset.cid));
      bindForm(ui, (body) => api.recordStrFiling(b.dataset.cid, body), reload);
    }));
}
