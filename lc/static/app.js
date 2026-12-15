/* leetcode-local SPA — vanilla JS, hash routing, no build step. */
"use strict";

/* ------------------------------ helpers ------------------------------ */

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

function fmtJson(v) {
  try { return JSON.stringify(v, null, 1); } catch { return String(v); }
}

/** Compact single-line JSON — for example/testcase inputs (LeetCode-ish). */
function fmtJson1(v) {
  try { return JSON.stringify(v); } catch { return String(v); }
}

async function api(path, opts = {}) {
  const res = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  let body = null;
  try { body = await res.json(); } catch { /* empty body */ }
  if (!res.ok) {
    const detail = body && body.detail;
    let msg = `HTTP ${res.status}`;
    if (typeof detail === "string") msg = detail;
    else if (detail && detail.errors) msg = detail.errors.map((e) => `${e.path || "<root>"}: ${e.message}`).join("\n");
    const err = new Error(msg);
    err.errors = (detail && detail.errors) || [];
    err.status = res.status;
    throw err;
  }
  return body;
}

function fmtArgs(args) {
  return (Array.isArray(args) ? args : [])
    .map((x) => { try { return JSON.stringify(x); } catch { return String(x); } })
    .join(", ");
}

function isClassInput(inp) {
  return !!inp && Array.isArray(inp.operations);
}

/** Render an operation sequence as a table. `actual`/`failedAt` enable
 * per-operation comparison display (first mismatch highlighted). */
function operationsTableHtml(ops, args, expected, actual, failedAt, opts = {}) {
  const cap = opts.cap || 200;
  const n = Math.min(ops.length, cap);
  let html = `<div class="ops-scroll"><table class="ops-table"><thead><tr>
    <th>#</th><th>operation</th><th>${opts.showActual ? "expected" : "output"}</th>
    ${opts.showActual ? "<th>actual</th>" : ""}
  </tr></thead><tbody>`;
  for (let i = 0; i < n; i++) {
    const op = ops[i];
    const a = args && args[i] !== undefined ? args[i] : [];
    let rowCls = "";
    let icon = "";
    if (opts.showActual) {
      if (failedAt === i) { rowCls = ' class="op-fail"'; icon = "✗ "; }
      else if (failedAt !== i && failedAt !== null && failedAt !== undefined && i < failedAt) icon = "✓ ";
      else if (failedAt === null || failedAt === undefined) icon = "✓ ";
    }
    html += `<tr${rowCls}><td class="muted">${i} ${icon}</td>` +
      `<td><code>${esc(String(op))}</code>(${esc(fmtArgs(a))})</td>` +
      `<td><code>${esc(fmtJson(expected ? expected[i] : undefined))}</code></td>` +
      (opts.showActual
        ? `<td><code>${esc(actual ? fmtJson(actual[i]) : "—")}</code></td>`
        : "") +
      `</tr>`;
  }
  html += "</tbody></table></div>";
  if (ops.length > n) {
    html += `<p class="muted">… showing first ${n} of ${ops.length} operations</p>`;
  }
  return html;
}

/* ------------------------------ theme ------------------------------ */

const ICON_SUN =
  '<svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">' +
  '<circle cx="8" cy="8" r="3.2" fill="none" stroke="currentColor" stroke-width="1.5"/>' +
  '<path d="M8 1.2v1.6M8 13.2v1.6M1.2 8h1.6M13.2 8h1.6M3.2 3.2l1.1 1.1M11.7 11.7l1.1 1.1M12.8 3.2l-1.1 1.1M4.3 11.7l-1.1 1.1" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>';
const ICON_MOON =
  '<svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">' +
  '<path d="M13.5 9.7A6 6 0 0 1 6.3 2.5a6 6 0 1 0 7.2 7.2Z" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/></svg>';

/** read-only CM for the submission-detail overlay (created lazily) */
let subCodeEd = null;

function currentCmTheme() {
  return document.documentElement.dataset.theme === "light" ? "lc" : "lc-dark";
}

/** CodeMirror options for the current theme; `extra` merges over the base. */
function editorOptions(extra = {}) {
  return {
    ...CM_DEFAULTS,
    theme: currentCmTheme(),
    extraKeys: { ...CM_DEFAULTS.extraKeys, ...extra },
  };
}

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  try { localStorage.setItem("lc-theme", theme); } catch { /* private mode */ }
  const cmTheme = theme === "light" ? "lc" : "lc-dark";
  for (const ed of [problemEditor, authorEditors.template, authorEditors.reference,
                    authorJsonEditor, subCodeEd]) {
    if (ed) ed.setOption("theme", cmTheme);
  }
  syncThemeToggle();
}

function syncThemeToggle() {
  const btn = $("#theme-toggle");
  if (!btn) return;
  const light = document.documentElement.dataset.theme === "light";
  btn.innerHTML = light ? ICON_MOON : ICON_SUN;
  btn.title = light ? "Switch to dark mode" : "Switch to light mode";
}

/* ------------------------------ routing ------------------------------ */

const views = {
  list: $("#view-list"),
  problem: $("#view-problem"),
  author: $("#view-author"),
};

let activeView = null;

function showView(name) {
  for (const [key, el] of Object.entries(views)) {
    el.classList.toggle("active", key === name);
  }
  activeView = name;
  if (name === "problem" && problemEditor) problemEditor.refresh();
  if (name === "author") refreshAuthorEditors();
}

function route() {
  const hash = location.hash || "#/";
  let m;
  if ((m = hash.match(/^#\/problem\/(.+)$/))) return showProblem(decodeURIComponent(m[1]));
  if ((m = hash.match(/^#\/author(?:\/(.+))?$/))) {
    const id = m[1] && m[1] !== "new" ? decodeURIComponent(m[1]) : null;
    return showAuthor(id);
  }
  return showList();
}

window.addEventListener("hashchange", route);

/* ------------------------------ list view ------------------------------ */

let listCache = [];

async function showList() {
  showView("list");
  try {
    const data = await api("/api/problems");
    listCache = data.problems;
  } catch (err) {
    $("#problem-rows").innerHTML = "";
    $("#list-count").textContent = "";
    $("#list-empty").hidden = false;
    $("#list-empty").textContent = `Failed to load problems: ${err.message}`;
    return;
  }
  populateTagFilter();
  renderList();
  if (pendingTagFilter) {
    const sel = $("#filter-tag");
    if ([...sel.options].some((o) => o.value === pendingTagFilter)) {
      sel.value = pendingTagFilter;
      renderList();
    }
    pendingTagFilter = null;
  }
  $("#filter-difficulty").onchange = renderList;
  $("#filter-tag").onchange = renderList;
  $("#filter-status").onchange = renderList;
  $("#filter-search").oninput = renderList;
  for (const th of $$("#problem-table th.sortable")) {
    th.onclick = () => {
      const key = th.dataset.sort;
      if (listSort.key === key) listSort.dir *= -1;
      else listSort = { key, dir: 1 };
      renderList();
    };
  }
}

function populateTagFilter() {
  const sel = $("#filter-tag");
  const current = sel.value;
  const tags = [...new Set(listCache.flatMap((p) => p.tags))].sort();
  sel.innerHTML = '<option value="">Tags</option>' +
    tags.map((t) => `<option value="${esc(t)}">${esc(t)}</option>`).join("");
  if (tags.includes(current)) sel.value = current;
}

let listSort = { key: null, dir: 1 }; // null = library order (by id)

const DIFF_ORDER = { easy: 0, medium: 1, hard: 2 };

function cap(s) { return s.charAt(0).toUpperCase() + s.slice(1); }

const SOLVED_CHECK =
  '<svg class="solved-check" width="16" height="16" viewBox="0 0 16 16" aria-label="solved">' +
  '<circle cx="8" cy="8" r="7" fill="none" stroke="currentColor" stroke-width="1.5"/>' +
  '<path d="m4.8 8.2 2.1 2.1 4.3-4.6" fill="none" stroke="currentColor" ' +
  'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>';

function renderList() {
  const diff = $("#filter-difficulty").value;
  const tag = $("#filter-tag").value;
  const status = $("#filter-status").value;
  const q = $("#filter-search").value.trim().toLowerCase();

  // stable problem numbers: position in the full library (id order)
  const numById = new Map(listCache.map((p, i) => [p.id, i + 1]));

  let rows = listCache.filter((p) => {
    if (diff && p.difficulty !== diff) return false;
    if (tag && !p.tags.includes(tag)) return false;
    if (status === "solved" && !p.state.solved) return false;
    if (status === "unsolved" && p.state.solved) return false;
    if (status === "attempted" && (p.state.solved || p.state.attempts === 0)) return false;
    if (q && !(p.id.toLowerCase().includes(q) || p.title.toLowerCase().includes(q) ||
               p.tags.some((t) => t.toLowerCase().includes(q)))) return false;
    return true;
  });

  if (listSort.key === "title") {
    rows = [...rows].sort((a, b) => a.title.localeCompare(b.title) * listSort.dir);
  } else if (listSort.key === "difficulty") {
    rows = [...rows].sort(
      (a, b) => (DIFF_ORDER[a.difficulty] - DIFF_ORDER[b.difficulty]) * listSort.dir
    );
  }

  $("#problem-rows").innerHTML = rows.map((p) => `
    <tr data-id="${esc(p.id)}">
      <td class="col-status">${p.state.solved ? SOLVED_CHECK : ""}</td>
      <td class="col-title"><span class="q-title"><span class="q-num">${numById.get(p.id)}.</span> ${esc(p.title)}</span></td>
      <td class="col-difficulty"><span class="diff diff-${esc(p.difficulty)}">${cap(p.difficulty)}</span></td>
      <td class="col-tags">${p.tags.map((t) => `<span class="tag" data-tag="${esc(t)}">${esc(t)}</span>`).join("")}</td>
    </tr>`).join("");

  $$("#problem-rows tr").forEach((tr) => {
    tr.onclick = (e) => {
      const tagEl = e.target.closest(".tag");
      if (tagEl) {
        $("#filter-tag").value = tagEl.dataset.tag;
        renderList();
        return;
      }
      location.hash = `#/problem/${encodeURIComponent(tr.dataset.id)}`;
    };
  });

  for (const th of $$("#problem-table th.sortable")) {
    const caret = $(".caret", th);
    caret.textContent = th.dataset.sort === listSort.key ? (listSort.dir > 0 ? "▲" : "▼") : "";
  }

  $("#list-count").textContent = `${rows.length} / ${listCache.length}`;
  $("#list-empty").hidden = listCache.length > 0;
  $("#problem-table").style.display = rows.length ? "" : "none";
}

/* ---------------------------- problem view ---------------------------- */

let problemEditor = null;
let currentDetail = null;
let schemaCache = null;

async function fillPreludeNote() {
  if (schemaCache === null) {
    try {
      schemaCache = await api("/api/schema");
    } catch {
      return;
    }
  }
  const note = $("#prelude-note");
  if (note && schemaCache.prelude) {
    $("#prelude-code").textContent = schemaCache.prelude;
    note.hidden = false;
  }
}

async function showProblem(id) {
  showView("problem");
  let data;
  try {
    data = await api(`/api/problems/${encodeURIComponent(id)}`);
  } catch (err) {
    $("#problem-statement").innerHTML = `<p class="muted">${esc(err.message)}</p>`;
    return;
  }
  currentDetail = data;
  const { problem, state } = data;

  // stable problem number = position in library order (list loaded on demand)
  if (!listCache.length) {
    try { listCache = (await api("/api/problems")).problems; } catch { /* no numbering */ }
  }
  const num = listCache.findIndex((p) => p.id === problem.id) + 1;

  wireSolveTabs();
  initSplitters();
  renderProblemHead(problem, num);
  renderDescription(problem);
  renderEditorial(problem);
  renderTestcases(problem);
  $("#problem-notes").value = state.notes || "";
  $("#notes-status").textContent = "";
  fetchSubmissions();

  const adhocPanel = $("#adhoc-panel");
  if (problem.kind === "class") {
    adhocPanel.hidden = false;
    $("#adhoc-input").value = JSON.stringify(
      { operations: [problem.entry_point], arguments: [[]] }, null, 1
    );
    $("#adhoc-output").innerHTML = "";
    $("#adhoc-status").textContent = "";
  } else {
    adhocPanel.hidden = true;
  }

  if (!problemEditor) {
    problemEditor = CodeMirror($("#problem-editor"), editorOptions({
      "Cmd-S": () => saveSolution(),
      "Ctrl-S": () => saveSolution(),
    }));
  }

  let code = problem.template;
  if (data.has_solution) {
    try {
      const sol = await api(`/api/problems/${encodeURIComponent(id)}/solution`);
      if (sol.exists && sol.code != null) code = sol.code;
    } catch { /* fall back to template */ }
  }
  problemEditor.setValue(code);
  problemEditor.refresh();
  $("#problem-results").innerHTML = "";
  closeSubDetail();
  activateConsoleTab("testcase");
  fillPreludeNote();

  $("#btn-run").onclick = () => doRun(false);
  $("#btn-submit").onclick = () => doRun(true);
  $("#btn-save").onclick = () => saveSolution();
  $("#btn-reset").onclick = () => {
    if (confirm("Replace the editor with the starter template?")) {
      problemEditor.setValue(problem.template);
    }
  };
  $("#link-author").href = `#/author/${encodeURIComponent(problem.id)}`;
}

function renderProblemHead(problem, num) {
  $("#problem-title").innerHTML =
    (num > 0 ? `<span class="muted" style="font-weight:500">${num}.</span> ` : "") +
    esc(problem.title);
  $("#problem-pills").innerHTML =
    `<span class="pill-difficulty diff-${esc(problem.difficulty)}">${cap(problem.difficulty)}</span>` +
    (problem.kind === "class" ? `<span class="badge">class · design</span>` : "");
  $("#problem-tags").innerHTML = problem.tags
    .map((t) => `<span class="tag" data-tag="${esc(t)}">${esc(t)}</span>`)
    .join("");
  for (const el of $$("#problem-tags .tag")) {
    el.onclick = () => { pendingTagFilter = el.dataset.tag; location.hash = "#/"; };
  }
}

let pendingTagFilter = null;

function renderDescription(problem) {
  $("#problem-statement").innerHTML = marked.parse(problem.statement || "");

  const isClass = problem.kind === "class";
  let html = "";

  if (isClass && problem.methods && problem.methods.length) {
    html += `<div class="section-label">Interface</div><div class="class-specs">`;
    for (const m of problem.methods) {
      html += `<div class="method-row"><code>${esc(m.signature || m.name)}</code>` +
        (m.description ? `<div class="method-desc">${esc(m.description)}</div>` : "") +
        `</div>`;
    }
    html += `</div>`;
  }

  if (problem.constraints) {
    html += `<div class="section-label">Constraints</div>` +
      `<div class="constraints-block">${esc(problem.constraints)}</div>`;
  }

  if (problem.examples.length) {
    html += `<div class="section-label">Examples</div>`;
    problem.examples.forEach((tc, i) => {
      if (isClass && isClassInput(tc.input)) {
        html += `<div class="example-block">
          <div class="example-title">Example ${i + 1}</div>
          ${operationsTableHtml(tc.input.operations, tc.input.arguments, tc.output, null, null, { cap: 30 })}
          ${tc.explanation ? `<div class="example-explain">${esc(tc.explanation)}</div>` : ""}
        </div>`;
        return;
      }
      html += `<div class="example-block">
        <div class="example-title">Example ${i + 1}</div>
        <div class="io-line"><span class="io-label">Input:</span> ${esc(fmtJson1(tc.input))}</div>
        <div class="io-line"><span class="io-label">Output:</span> ${esc(fmtJson1(tc.output))}</div>
        ${tc.explanation ? `<div class="example-explain">${esc(tc.explanation)}</div>` : ""}
      </div>`;
    });
  }

  if (problem.hints.length) {
    html += `<details class="hints"><summary>Hints (${problem.hints.length})</summary><ul>` +
      problem.hints.map((h) => `<li>${esc(h)}</li>`).join("") + `</ul></details>`;
  }

  html += `<details id="prelude-note" class="prelude-note" hidden>
    <summary>Pre-imported in the execution environment</summary>
    <pre id="prelude-code"></pre>
  </details>`;

  $("#problem-sections").innerHTML = html;
}

function renderEditorial(problem) {
  let html = "";
  if (problem.editorial) {
    html += `<div class="statement-md">${marked.parse(problem.editorial)}</div>`;
  }
  if (problem.reference_solution) {
    html += `<h3>Reference solution</h3>` +
      `<pre class="code-block">${esc(problem.reference_solution)}</pre>`;
  }
  $("#editorial-body").innerHTML = html ||
    `<p class="no-editorial">No editorial for this problem yet.</p>`;
}

let tcCaseIndex = 0;

function renderTestcases(problem) {
  tcCaseIndex = 0;
  renderTestcasePane();
}

/** Testcase tab: case pills + one labeled box per parameter (LC layout). */
function renderTestcasePane() {
  const problem = currentDetail.problem;
  const tcs = problem.examples || [];
  let html = `<div class="tc-cases" role="tablist" aria-label="Test cases">`;
  tcs.forEach((_, i) => {
    html += `<button class="case-pill${i === tcCaseIndex ? " active" : ""}" data-case="${i}"
              role="tab" aria-selected="${i === tcCaseIndex}">Case ${i + 1}</button>`;
  });
  html += `</div><div class="tc-params">`;
  const tc = tcs[tcCaseIndex];
  if (!tc) {
    html += `<p class="muted" style="margin:0">No example test cases.</p>`;
  } else if (isClassInput(tc.input)) {
    // operation-sequence input: class problems and function problems that
    // take an operations argument both read better as a table
    html += operationsTableHtml(tc.input.operations, tc.input.arguments, tc.output,
      null, null, { cap: 30 });
  } else {
    for (const [k, v] of Object.entries(tc.input || {})) {
      html += `<div><div class="param-label">${esc(k)} =</div>
        <div class="param-box">${esc(fmtJson1(v))}</div></div>`;
    }
    if (tc.explanation) html += `<div class="tc-explain">${esc(tc.explanation)}</div>`;
  }
  html += `</div>`;
  const body = $("#testcase-body");
  body.innerHTML = html;
  for (const b of body.querySelectorAll(".case-pill")) {
    b.onclick = () => { tcCaseIndex = Number(b.dataset.case); renderTestcasePane(); };
  }
}

/* ---------------------- solve-page tabs & splitters ---------------------- */

let solveTabsWired = false;

function wireSolveTabs() {
  if (solveTabsWired) return;
  solveTabsWired = true;
  for (const btn of $$(".tabbar [data-panel]")) {
    btn.onclick = () => {
      for (const b of $$(".tabbar [data-panel]")) b.classList.toggle("active", b === btn);
      for (const p of $$("#solve-left .tabpanel")) {
        p.classList.toggle("active", p.id === `panel-${btn.dataset.panel}`);
      }
      if (btn.dataset.panel === "notes") $("#problem-notes").focus();
    };
  }
  for (const btn of $$(".tabbar [data-console]")) {
    btn.onclick = () => activateConsoleTab(btn.dataset.console);
  }
  const collapseBtn = $("#btn-console-collapse");
  collapseBtn.onclick = () => {
    const collapsed = $("#console-tabset").classList.toggle("collapsed");
    collapseBtn.setAttribute("aria-expanded", String(!collapsed));
    collapseBtn.title = collapsed ? "Expand console" : "Collapse console";
    if (!collapsed) requestAnimationFrame(() => problemEditor && problemEditor.refresh());
  };
  $("#subs-filter-status").onchange = renderSubmissions;
  $("#sub-detail-close").onclick = closeSubDetail;
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !$("#sub-detail").hidden) closeSubDetail();
  });
}

function activateConsoleTab(name) {
  for (const b of $$(".tabbar [data-console]")) {
    b.classList.toggle("active", b.dataset.console === name);
  }
  $("#console-testcase").classList.toggle("active", name === "testcase");
  $("#console-result").classList.toggle("active", name === "result");
}

function initSplitters() {
  if (initSplitters.done) return;
  initSplitters.done = true;
  const layout = $("#solve-layout");
  const left = $("#solve-left");
  const right = $("#solve-right");
  const editorTabset = $(".editor-tabset");
  const wide = () => matchMedia("(min-width: 921px)").matches;

  try {
    const l = parseFloat(localStorage.getItem("lc-split-left"));
    if (l > 0) left.style.setProperty("--split-left", `${l}px`);
    const t = parseFloat(localStorage.getItem("lc-split-top"));
    if (t > 0) editorTabset.style.setProperty("--split-top", `${t}px`);
  } catch { /* private mode */ }

  function makeDrag(handle, onMove) {
    handle.addEventListener("pointerdown", (e) => {
      if (!wide()) return;
      e.preventDefault();
      handle.setPointerCapture(e.pointerId);
      handle.classList.add("dragging");
      const move = (ev) => onMove(ev);
      const up = () => {
        handle.removeEventListener("pointermove", move);
        handle.removeEventListener("pointerup", up);
        handle.removeEventListener("pointercancel", up);
        handle.classList.remove("dragging");
        if (problemEditor) problemEditor.refresh();
      };
      handle.addEventListener("pointermove", move);
      handle.addEventListener("pointerup", up);
      handle.addEventListener("pointercancel", up);
    });
  }

  makeDrag($("#splitter-main"), (e) => {
    const rect = layout.getBoundingClientRect();
    const w = Math.min(Math.max(e.clientX - rect.left, 300), rect.width - 320);
    left.style.setProperty("--split-left", `${w}px`);
    try { localStorage.setItem("lc-split-left", String(Math.round(w))); } catch { /* ignore */ }
  });

  makeDrag($("#splitter-console"), (e) => {
    const rect = right.getBoundingClientRect();
    const h = Math.min(Math.max(e.clientY - rect.top, 160), rect.height - 140);
    editorTabset.style.setProperty("--split-top", `${h}px`);
    try { localStorage.setItem("lc-split-top", String(Math.round(h))); } catch { /* ignore */ }
  });
}

function verdictOf(report) {
  if (report.fatal) return ["Compile Error", false];
  if (report.all_passed) return ["Accepted", true];
  const sts = report.results.map((r) => r.status);
  if (sts.some((s) => s === "tle" || s === "timeout")) return ["Time Limit Exceeded", false];
  if (sts.some((s) => s === "error" || s === "not_serializable")) return ["Runtime Error", false];
  if (sts.some((s) => s === "failed")) return ["Wrong Answer", false];
  return ["Finished", false];
}

let resCaseIndex = 0;

/** One testcase's input / your output (+ expected on failure), LC field style. */
function caseBodyHtml(t) {
  if (isClassInput(t.input)) {
    const ops = t.input.operations || [];
    const args = t.input.arguments || [];
    const failed = t.status === "failed";
    const fi = t.failed_at;
    let h = `<div>${failed
      ? (fi != null && fi < ops.length
          ? `First difference at operation <strong>#${fi}</strong>: <code>${esc(String(ops[fi]))}</code>(${esc(fmtArgs(args[fi]))})`
          : `Output sequence differs`)
      : "Operation sequence"}</div>`;
    h += operationsTableHtml(ops, args, t.expected, t.actual, failed ? fi : null,
      { showActual: failed });
    return h;
  }
  let h = `<div><div class="param-label">Input</div><div class="param-box">`;
  for (const [k, v] of Object.entries(t.input || {})) {
    h += `<div class="box-sub">${esc(k)} =</div><div class="box-val">${esc(fmtJson1(v))}</div>`;
  }
  h += `</div></div>`;
  h += `<div><div class="param-label">Your output</div>
    <div class="param-box">${esc(t.actual_repr != null ? t.actual_repr : fmtJson1(t.actual))}</div></div>`;
  if (t.status === "failed") {
    h += `<div><div class="param-label">Expected output</div>
      <div class="param-box">${esc(fmtJson1(t.expected))}</div></div>`;
  }
  return h;
}

/** Error / traceback / stdout blocks shared by Result tab and submission detail. */
function caseExtrasHtml(t) {
  let h = "";
  if (t.error) {
    h += `<div><div class="param-label">Error</div><pre class="traceback">${esc(t.error)}</pre></div>`;
  } else if (t.traceback && t.status !== "failed") {
    h += `<pre class="traceback">${esc(t.traceback)}</pre>`;
  }
  if (t.stdout) {
    h += `<div><div class="param-label">stdout</div><pre class="traceback">${esc(t.stdout)}</pre></div>`;
  }
  return h;
}

function verdictClassOf(verdict, good) {
  if (good) return "ok";
  if (verdict === "Time Limit Exceeded") return "warn";
  return "bad";
}

function renderReport(report) {
  const el = $("#problem-results");
  if (report.fatal) {
    el.innerHTML = `<div class="res-summary"><span class="res-verdict bad">Compile Error</span></div>` +
      `<pre class="traceback">${esc(report.fatal_traceback || report.fatal)}</pre>`;
    return;
  }
  // land on the first failing case, like LC
  const firstBad = report.results.findIndex((r) => r.status !== "passed");
  resCaseIndex = firstBad >= 0 ? firstBad : 0;
  renderReportPane(report);
}

/** Result tab: verdict summary, case pills with pass/fail dots, field boxes. */
function renderReportPane(report) {
  const el = $("#problem-results");
  const [verdict, good] = verdictOf(report);
  let html = `<div class="res-summary">
      <span class="res-verdict ${verdictClassOf(verdict, good)}">${esc(verdict)}</span>
      <span class="res-runtime muted">Runtime: ${Math.round(report.total_ms)} ms</span>
    </div>`;
  html += `<div class="tc-cases" role="tablist" aria-label="Result cases">`;
  report.results.forEach((r, i) => {
    html += `<button class="case-pill${i === resCaseIndex ? " active" : ""}" data-case="${i}"
              role="tab" aria-selected="${i === resCaseIndex}">
      <span class="case-dot ${r.status === "passed" ? "ok" : "bad"}"></span>Case ${i + 1}</button>`;
  });
  html += `</div><div class="res-case">`;
  const r = report.results[resCaseIndex];
  if (r) html += caseBodyHtml(r) + caseExtrasHtml(r);
  html += `</div>`;
  el.innerHTML = html;
  for (const b of el.querySelectorAll(".case-pill")) {
    b.onclick = () => { resCaseIndex = Number(b.dataset.case); renderReportPane(report); };
  }
}

async function saveSolution() {
  if (!currentDetail) return;
  const btn = $("#btn-save");
  try {
    await api(`/api/problems/${encodeURIComponent(currentDetail.problem.id)}/solution`, {
      method: "PUT",
      body: JSON.stringify({ code: problemEditor.getValue() }),
    });
    if (btn) {
      btn.textContent = "Saved ✓";
      setTimeout(() => { btn.textContent = "Save"; }, 1200);
    }
  } catch (err) {
    activateConsoleTab("result");
    $("#problem-results").innerHTML =
      `<div class="summary bad">Save failed</div><pre class="traceback">${esc(err.message)}</pre>`;
  }
}

async function doRun(submit) {
  if (!currentDetail) return;
  const btnRun = $("#btn-run");
  const btnSubmit = $("#btn-submit");
  const code = problemEditor.getValue();
  btnRun.disabled = btnSubmit.disabled = true;
  activateConsoleTab("result");
  $("#problem-results").innerHTML =
    `<div class="running">Running ${submit ? "all tests (examples + hidden)" : "examples"}…</div>`;
  try {
    const pid = encodeURIComponent(currentDetail.problem.id);
    const report = await api(`/api/problems/${pid}/${submit ? "submit" : "run"}`, {
      method: "POST",
      body: JSON.stringify({ code }),
    });
    renderReport(report);
    if (submit) fetchSubmissions();
    if (report.solved && !currentDetail.state.solved) {
      currentDetail = await api(`/api/problems/${pid}`);
      renderProblemHead(currentDetail.problem, listCache.findIndex((p) => p.id === currentDetail.problem.id) + 1);
      renderDescription(currentDetail.problem);
      renderEditorial(currentDetail.problem);
    }
  } catch (err) {
    $("#problem-results").innerHTML =
      `<div class="summary bad">Request failed</div><pre class="traceback">${esc(err.message)}</pre>`;
  } finally {
    btnRun.disabled = btnSubmit.disabled = false;
  }
}

/* --------------------- submissions & notes --------------------- */

let subsCache = [];

async function fetchSubmissions() {
  if (!currentDetail) return;
  const pid = currentDetail.problem.id;
  try {
    const data = await api(`/api/problems/${encodeURIComponent(pid)}/submissions`);
    if (currentDetail && currentDetail.problem.id === pid) {
      subsCache = data.submissions;
      renderSubmissions();
    }
  } catch {
    /* keep whatever is on screen */
  }
}

function subStatusClassOf(status) {
  if (status === "Accepted") return "ok";
  if (status.includes("Exceeded")) return "warn";
  if (status.includes("Error") || status === "Wrong Answer" ||
      status.includes("serializable")) return "bad";
  return "";
}

function fmtWhen(iso) {
  return new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

/** Submissions tab: LC-style rows (status text, date, language pill, chevron). */
function renderSubmissions() {
  const el = $("#subs-list");
  $("#btn-clear-subs").style.visibility = subsCache.length ? "" : "hidden";
  const filter = $("#subs-filter-status").value;
  const rows = subsCache.filter((s) => !filter || s.status === filter);
  if (!rows.length) {
    el.innerHTML = `<p class="muted subs-empty">${subsCache.length
      ? "No submissions match this filter."
      : "No submissions yet — every Submit is recorded here."}</p>`;
    return;
  }
  el.innerHTML = rows.map((s) => `
    <div class="sub-row" data-sub="${s.number}" role="button" tabindex="0">
      <div class="sub-row-main">
        <div class="sub-status ${subStatusClassOf(s.status)}">${esc(s.status)}</div>
        <div class="sub-when muted">${esc(fmtWhen(s.created_at))}</div>
      </div>
      <span class="lang-pill">Python3</span>
      <svg class="sub-chev" width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
        <path d="m6 3.5 4.5 4.5L6 12.5" fill="none" stroke="currentColor" stroke-width="1.6"
              stroke-linecap="round" stroke-linejoin="round"/>
      </svg>
    </div>`).join("");
  for (const row of el.querySelectorAll(".sub-row")) {
    const open = () => openSubDetail(subsCache.find((s) => s.number === Number(row.dataset.sub)));
    row.onclick = open;
    row.onkeydown = (e) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); }
    };
  }
}

/* Submission detail — overlay over the right pane (like LC), read-only code. */
function openSubDetail(s) {
  if (!s) return;
  let meta = `<div class="res-summary">
      <span class="res-verdict ${subStatusClassOf(s.status)}">${esc(s.status)}</span>
      <span class="res-runtime muted">${s.passed}/${s.total} passed · ${Math.round(s.total_ms)} ms · ${esc(fmtWhen(s.created_at))}</span>
    </div>`;
  if (s.fatal) meta += `<pre class="traceback" style="margin:12px 16px">${esc(s.fatal)}</pre>`;
  $("#sub-detail-meta").innerHTML = meta;

  let tests = "";
  for (const t of s.tests || []) {
    tests += `<div class="sub-test">
      <div class="tc-cases" style="padding:0">
        <span class="case-pill active">
          <span class="case-dot ${t.status === "passed" ? "ok" : "bad"}"></span>${esc(t.label)}
        </span>
        <span class="muted" style="font-size:12.5px">${esc(t.status.replace(/_/g, " "))}${t.runtime_ms != null ? ` · ${t.runtime_ms} ms` : ""}</span>
      </div>`;
    if (t.status !== "passed") tests += caseBodyHtml(t) + caseExtrasHtml(t);
    tests += `</div>`;
  }
  $("#sub-detail-tests").innerHTML = tests;

  $("#sub-detail").hidden = false;
  if (!subCodeEd) {
    subCodeEd = CodeMirror($("#sub-code"), {
      mode: "python",
      theme: currentCmTheme(),
      readOnly: true,
      lineNumbers: false,
      gutters: [],
      printMargin: false,
      extraKeys: {},
    });
  }
  subCodeEd.setValue(s.code);
  requestAnimationFrame(() => subCodeEd.refresh());
}

function closeSubDetail() {
  $("#sub-detail").hidden = true;
}

let notesTimer = null;

async function runAdhoc() {
  if (!currentDetail || currentDetail.problem.kind !== "class") return;
  const statusEl = $("#adhoc-status");
  const outEl = $("#adhoc-output");
  let payload;
  try {
    payload = JSON.parse($("#adhoc-input").value);
  } catch (e) {
    statusEl.textContent = "";
    outEl.innerHTML = `<pre class="traceback">invalid JSON: ${esc(e.message)}</pre>`;
    return;
  }
  if (!Array.isArray(payload.operations) || !Array.isArray(payload.arguments)) {
    outEl.innerHTML = `<pre class="traceback">expected {"operations": [...], "arguments": [[...], ...]}</pre>`;
    return;
  }
  const btn = $("#btn-adhoc");
  btn.disabled = true;
  statusEl.textContent = "running…";
  outEl.innerHTML = "";
  try {
    const res = await api(
      `/api/problems/${encodeURIComponent(currentDetail.problem.id)}/adhoc`,
      {
        method: "POST",
        body: JSON.stringify({
          code: problemEditor.getValue(),
          operations: payload.operations,
          arguments: payload.arguments,
        }),
      }
    );
    renderAdhocOutput(res, payload);
    statusEl.textContent = res.ok ? "done" : "error";
  } catch (err) {
    outEl.innerHTML = `<pre class="traceback">${esc(err.message)}</pre>`;
    statusEl.textContent = "error";
  } finally {
    btn.disabled = false;
  }
}

function renderAdhocOutput(res, payload) {
  const el = $("#adhoc-output");
  if (res.fatal || !res.ok) {
    let html = `<pre class="traceback">${esc(res.fatal || res.error || res.status || "failed")}</pre>`;
    if (res.op_index != null) {
      html += `<p class="muted">stopped at operation #${res.op_index}</p>`;
    }
    if (res.traceback) html += `<pre class="traceback">${esc(res.traceback)}</pre>`;
    el.innerHTML = html;
    return;
  }
  const outs = Array.isArray(res.result) ? res.result : [];
  let html = `<div class="ops-scroll"><table class="ops-table"><thead><tr><th>#</th><th>operation</th><th>output</th></tr></thead><tbody>`;
  payload.operations.forEach((op, i) => {
    html += `<tr><td class="muted">${i}</td>` +
      `<td><code>${esc(String(op))}</code>(${esc(fmtArgs(payload.arguments[i] || []))})</td>` +
      `<td><code>${esc(fmtJson(outs[i]))}</code></td></tr>`;
  });
  html += "</tbody></table></div>";
  el.innerHTML = html;
}

async function saveNotes() {
  if (!currentDetail) return;
  const pid = currentDetail.problem.id;
  const notes = $("#problem-notes").value;
  $("#notes-status").textContent = "saving…";
  try {
    await api(`/api/problems/${encodeURIComponent(pid)}/notes`, {
      method: "PUT",
      body: JSON.stringify({ notes }),
    });
    if (currentDetail && currentDetail.problem.id === pid) {
      currentDetail.state.notes = notes;
      $("#notes-status").textContent = "saved ✓";
    }
  } catch {
    $("#notes-status").textContent = "save failed";
  }
}

/* ---------------------------- author view ---------------------------- */

let authorEditors = {};
let authorProblem = null; // working copy
let authorIsNew = false;
let authorMode = "form"; // "form" | "json"
let authorJsonText = ""; // serialized problem JSON shown in JSON mode
let authorJsonEditor = null;

const CM_DEFAULTS = {
  mode: "python",
  lineNumbers: true,
  matchBrackets: true,
  indentUnit: 4,
  tabSize: 4,
  // CodeMirror 5's stock bindings are wrong for Python: Tab (no selection)
  // inserts a literal "\t" (TabError waiting to happen when mixed with the
  // template's spaces), and Shift-Tab is bound to smart re-indent instead of
  // dedent. Fix both here.
  extraKeys: {
    Tab: (cm) => {
      if (cm.somethingSelected()) cm.indentSelection("add");
      else cm.execCommand("insertSoftTab"); // spaces up to the next tab stop
    },
    "Shift-Tab": (cm) => cm.indentSelection("subtract"), // real dedent
  },
};

async function showAuthor(idOrNull) {
  showView("author");
  authorIsNew = idOrNull === null;
  try {
    if (idOrNull) {
      const data = await api(`/api/problems/${encodeURIComponent(idOrNull)}`);
      authorProblem = structuredClone(data.problem);
    } else {
      authorProblem = await api("/api/scaffold?id=new-problem");
    }
  } catch (err) {
    $("#author-root").innerHTML = `<p class="muted">${esc(err.message)}</p>`;
    return;
  }
  authorMode = "form";
  authorJsonText = JSON.stringify(authorProblem, null, 2);
  renderAuthorForm();
}

function testRowHtml(phase, tc, index) {
  return `<div class="tc-row" data-phase="${phase}" data-index="${index}">
    <div class="tc-fields">
      <div>
        <label>input (JSON object)</label>
        <textarea class="tc-input" spellcheck="false">${esc(fmtJson(tc.input ?? {}))}</textarea>
      </div>
      <div>
        <label>output (JSON)</label>
        <textarea class="tc-output" spellcheck="false">${esc(fmtJson(tc.output ?? null))}</textarea>
      </div>
      <div class="tc-explanation-field">
        <label>explanation (optional)</label>
        <input class="tc-explanation" type="text" value="${esc(tc.explanation ?? "")}">
      </div>
    </div>
    <button class="btn ghost tc-remove" title="remove test case">✕</button>
  </div>`;
}

function methodRowHtml(m) {
  return `<div class="tc-row method-data-row">
    <div class="tc-fields">
      <div>
        <label>name</label>
        <input class="m-name" type="text" value="${esc(m.name ?? "")}">
      </div>
      <div>
        <label>signature</label>
        <input class="m-signature" type="text" value="${esc(m.signature ?? "")}">
      </div>
      <div class="tc-explanation-field">
        <label>description</label>
        <input class="m-description" type="text" value="${esc(m.description ?? "")}">
      </div>
    </div>
    <button class="btn ghost m-remove" title="remove method" type="button">✕</button>
  </div>`;
}

function renderAuthorForm() {
  const p = authorProblem;
  const root = $("#author-root");
  root.innerHTML = `
  <div class="author-form">
    <div class="author-head">
      <h2>${authorIsNew ? "New problem" : `Edit: ${esc(p.id)}`}</h2>
      <div class="mode-toggle" role="group" aria-label="Editor mode">
        <button id="mode-form" type="button" class="btn${authorMode === "form" ? " active" : ""}">Form</button>
        <button id="mode-json" type="button" class="btn${authorMode === "json" ? " active" : ""}">JSON</button>
      </div>
    </div>
    <div id="author-form-body"${authorMode === "json" ? " hidden" : ""}>
    <div class="form-grid">
      <div class="field">
        <label>id (kebab-case)</label>
        <input id="author-id" type="text" value="${esc(p.id)}" ${authorIsNew ? "" : "disabled"}>
        ${authorIsNew ? "" : '<div class="hint">ids cannot be changed after creation</div>'}
      </div>
      <div class="field">
        <label>title</label>
        <input id="author-title" type="text" value="${esc(p.title)}">
      </div>
      <div class="field">
        <label>difficulty</label>
        <select id="author-difficulty">
          ${["easy", "medium", "hard"].map((d) =>
            `<option value="${d}" ${p.difficulty === d ? "selected" : ""}>${d}</option>`).join("")}
        </select>
      </div>
      <div class="field">
        <label>kind</label>
        <select id="author-kind">
          <option value="function"${p.kind === "class" ? "" : " selected"}>function</option>
          <option value="class"${p.kind === "class" ? " selected" : ""}>class (design)</option>
        </select>
      </div>
      <div class="field">
        <label>tags (comma-separated)</label>
        <input id="author-tags" type="text" value="${esc(p.tags.join(", "))}">
      </div>
      <div class="field full">
        <label>statement (markdown)</label>
        <textarea id="author-statement" rows="8" spellcheck="false">${esc(p.statement)}</textarea>
      </div>
      <div class="field full">
        <label>constraints</label>
        <textarea id="author-constraints" rows="3" spellcheck="false">${esc(p.constraints)}</textarea>
      </div>
      <div class="field">
        <label id="author-entry-label">entry point (function name)</label>
        <input id="author-entry" type="text" value="${esc(p.entry_point)}">
      </div>
      <div class="field">
        <label>limits</label>
        <div style="display:flex;gap:8px;align-items:center">
          <input id="author-time" type="number" step="0.5" min="0.5" max="120" value="${p.limits.time_seconds}" style="width:90px" title="time per test (seconds)">
          <input id="author-memory" type="number" step="32" min="32" value="${p.limits.memory_mb ?? ""}" style="width:110px" placeholder="MB (blank=off)">
        </div>
        <div class="hint">seconds per test · memory MB (best-effort; macOS can't enforce)</div>
      </div>
      <div class="field full">
        <label>template (starter code — must define the entry point)</label>
        <div class="author-cm" id="author-template-cm"></div>
      </div>
      <div class="field full" id="author-methods-field"${p.kind === "class" ? "" : " hidden"}>
        <fieldset class="tests">
          <legend>Methods (UI documentation — include a constructor row using the class name if you like)</legend>
          <div id="tc-methods">
            ${(p.methods || []).map((m) => methodRowHtml(m)).join("")}
          </div>
          <button class="btn ghost" id="add-method" type="button">+ Add method</button>
        </fieldset>
      </div>
      <div class="field full">
        <fieldset class="tests">
          <legend>Examples (visible; run by "Run")</legend>
          <p class="muted tc-hint"${p.kind === "class" ? "" : " hidden"}>
            class kind — input: {"operations": ["ClassName", "method", …], "arguments": [[…], …]},
            output: a parallel list (null for constructor/void calls). Generator
            performance tests: use JSON mode.
          </p>
          <div id="tc-examples">
            ${p.examples.map((tc, i) => testRowHtml("examples", tc, i)).join("")}
          </div>
          <button class="btn ghost" id="add-example" type="button">+ Add example</button>
        </fieldset>
      </div>
      <div class="field full">
        <fieldset class="tests">
          <legend>Hidden tests (run on "Submit" only)</legend>
          <p class="muted tc-hint"${p.kind === "class" ? "" : " hidden"}>
            class kind — input: {"operations": ["ClassName", "method", …], "arguments": [[…], …]},
            output: a parallel list (null for constructor/void calls). Generator
            performance tests: use JSON mode.
          </p>
          <div id="tc-hidden">
            ${p.hidden_tests.map((tc, i) => testRowHtml("hidden", tc, i)).join("")}
          </div>
          <button class="btn ghost" id="add-hidden" type="button">+ Add hidden test</button>
        </fieldset>
      </div>
      <div class="field full">
        <label>hints (one per line)</label>
        <textarea id="author-hints" rows="3">${esc(p.hints.join("\n"))}</textarea>
      </div>
      <div class="field full">
        <label>editorial (markdown, revealed after solving)</label>
        <textarea id="author-editorial" rows="4" spellcheck="false">${esc(p.editorial ?? "")}</textarea>
      </div>
      <div class="field full">
        <label>reference solution (optional — validator runs it against all tests)</label>
        <div class="author-cm" id="author-reference-cm"></div>
      </div>
    </div>
    </div>
    <div id="author-json-body"${authorMode === "form" ? " hidden" : ""}>
      <p class="muted json-hint">
        Paste or edit the problem JSON directly — a single problem object
        (use <code>lc import</code> for packs). Saving validates it against the schema.
      </p>
      <div id="author-json-cm"></div>
    </div>
    <div class="author-actions">
      <button class="btn primary" id="author-save">${authorIsNew ? "Create" : "Save"}</button>
      <button class="btn" id="author-validate">Validate</button>
      <button class="btn" id="author-verify">Verify test cases</button>
      <span class="spacer"></span>
      ${authorIsNew ? "" : '<button class="btn danger" id="author-delete">Delete</button>'}
      <button class="btn ghost" id="author-cancel">Cancel</button>
    </div>
    <div id="author-messages"></div>
  </div>`;

  // CodeMirror instances (recreated per render; cheap for a local tool)
  authorEditors.template = CodeMirror($("#author-template-cm"), editorOptions());
  authorEditors.template.setValue(p.template || "");
  authorEditors.reference = CodeMirror($("#author-reference-cm"), editorOptions());
  authorEditors.reference.setValue(p.reference_solution || "");

  if (authorMode === "json") {
    authorJsonEditor = CodeMirror(
      $("#author-json-cm"),
      editorOptions({
        mode: { name: "javascript", json: true },
        indentUnit: 2,
        lineWrapping: true,
      })
    );
    authorJsonEditor.setValue(authorJsonText);
  } else {
    authorJsonEditor = null;
  }
  $("#mode-form").onclick = () => switchAuthorMode("form");
  $("#mode-json").onclick = () => switchAuthorMode("json");

  // test case rows
  $("#add-example").onclick = () => addTestRow("examples");
  $("#add-hidden").onclick = () => addTestRow("hidden");
  wireTestRowButtons();

  // method rows + kind-dependent UI
  $("#add-method").onclick = () => {
    $("#tc-methods").insertAdjacentHTML("beforeend", methodRowHtml({}));
    wireMethodButtons();
  };
  wireMethodButtons();
  $("#author-kind").onchange = applyAuthorKind;
  applyAuthorKind();

  $("#author-save").onclick = saveAuthorProblem;
  $("#author-validate").onclick = () => authorCheck("/api/validate", "Validation passed — no errors.");
  $("#author-verify").onclick = () => authorCheck("/api/verify", "Reference solution passes all test cases.");
  $("#author-cancel").onclick = () => {
    location.hash = authorIsNew ? "#/" : `#/problem/${encodeURIComponent(authorProblem.id)}`;
  };
  const delBtn = $("#author-delete");
  if (delBtn) {
    delBtn.onclick = async () => {
      const id = authorProblem.id;
      if (!confirm(`Delete problem '${id}' (and its saved solution/progress)?`)) return;
      try {
        await api(`/api/problems/${encodeURIComponent(id)}`, { method: "DELETE" });
        location.hash = "#/";
        showList();
      } catch (err) {
        showAuthorMessages([{ path: "", message: err.message }], false);
      }
    };
  }

  refreshAuthorEditors();
}

function wireTestRowButtons() {
  $$(".tc-remove").forEach((btn) => {
    btn.onclick = () => btn.closest(".tc-row").remove();
  });
}

function wireMethodButtons() {
  $$(".m-remove").forEach((btn) => {
    btn.onclick = () => btn.closest(".tc-row").remove();
  });
}

function applyAuthorKind() {
  const isClass = $("#author-kind").value === "class";
  $("#author-entry-label").textContent = isClass
    ? "entry point (class name)" : "entry point (function name)";
  $("#author-methods-field").hidden = !isClass;
  $$(".tc-hint").forEach((el) => { el.hidden = !isClass; });
}

function addTestRow(phase) {
  const container = $(phase === "examples" ? "#tc-examples" : "#tc-hidden");
  const index = container.children.length;
  container.insertAdjacentHTML("beforeend", testRowHtml(phase, {}, index));
  wireTestRowButtons();
  const row = container.lastElementChild;
  $(".tc-input", row).focus();
}

function refreshAuthorEditors() {
  if (activeView === "author") {
    for (const ed of [authorEditors.template, authorEditors.reference, authorJsonEditor]) {
      if (ed) ed.refresh();
    }
  }
}

/** Switch between the form and JSON editing modes, carrying state across. */
function switchAuthorMode(mode) {
  if (mode === authorMode) return;
  if (mode === "json") {
    let obj;
    try {
      obj = collectAuthorProblem();
    } catch (e) {
      showAuthorMessages([{ path: "", message: e.message }], false);
      return;
    }
    authorJsonText = JSON.stringify(obj, null, 2);
    authorMode = "json";
    renderAuthorForm();
  } else {
    let parsed;
    try {
      parsed = JSON.parse(authorJsonEditor ? authorJsonEditor.getValue() : authorJsonText);
    } catch (e) {
      showAuthorMessages([{ path: "", message: `invalid JSON: ${e.message}` }], false);
      return;
    }
    if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
      showAuthorMessages(
        [{ path: "", message: "expected a single problem object" }], false
      );
      return;
    }
    authorProblem = parsed;
    authorJsonText = JSON.stringify(parsed, null, 2);
    authorMode = "form";
    renderAuthorForm();
  }
}

/** Current problem object from whichever editing mode is active. */
function authorProblemFromUi() {
  if (authorMode === "json") {
    const raw = authorJsonEditor ? authorJsonEditor.getValue() : authorJsonText;
    let parsed;
    try {
      parsed = JSON.parse(raw);
    } catch (e) {
      throw new Error(`JSON mode — invalid JSON: ${e.message}`);
    }
    if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
      throw new Error(
        "JSON mode — expected a single problem object (use lc import for packs)"
      );
    }
    return parsed;
  }
  return collectAuthorProblem();
}

function collectAuthorProblem() {
  const rows = $$(".tc-row");
  const examples = [];
  const hidden = [];
  for (const row of rows) {
    const phase = row.dataset.phase;
    const inRaw = $(".tc-input", row).value.trim();
    const outRaw = $(".tc-output", row).value.trim();
    let input, output;
    try {
      input = JSON.parse(inRaw || "{}");
      if (typeof input !== "object" || input === null || Array.isArray(input)) {
        throw new Error("input must be a JSON object");
      }
    } catch (e) {
      row.classList.add("invalid");
      throw new Error(`${phase}[${row.dataset.index}].input — ${e.message}`);
    }
    try {
      output = JSON.parse(outRaw || "null");
    } catch (e) {
      row.classList.add("invalid");
      throw new Error(`${phase}[${row.dataset.index}].output — ${e.message}`);
    }
    const explanation = $(".tc-explanation", row).value.trim();
    const tc = { input, output };
    if (explanation) tc.explanation = explanation;
    (phase === "examples" ? examples : hidden).push(tc);
  }

  const kind = $("#author-kind").value;
  const problem = {
    id: $("#author-id").value.trim(),
    title: $("#author-title").value.trim(),
    kind,
    difficulty: $("#author-difficulty").value,
    tags: $("#author-tags").value.split(",").map((s) => s.trim()).filter(Boolean),
    statement: $("#author-statement").value,
    constraints: $("#author-constraints").value,
    entry_point: $("#author-entry").value.trim(),
    template: authorEditors.template.getValue(),
    examples,
    hidden_tests: hidden,
    hints: $("#author-hints").value.split("\n").map((s) => s.trim()).filter(Boolean),
    editorial: $("#author-editorial").value.trim() || null,
    reference_solution: authorEditors.reference.getValue().trim() || null,
    limits: {
      time_seconds: parseFloat($("#author-time").value) || 5,
      memory_mb: $("#author-memory").value.trim() === "" ? null : parseInt($("#author-memory").value, 10),
    },
  };
  if (kind === "class") {
    problem.methods = $$("#tc-methods .tc-row").map((row) => ({
      name: $(".m-name", row).value.trim(),
      signature: $(".m-signature", row).value.trim(),
      description: $(".m-description", row).value.trim(),
    })).filter((m) => m.name);
  }
  return problem;
}

function showAuthorMessages(errors, valid, note) {
  const el = $("#author-messages");
  if (valid) {
    el.innerHTML = `<div class="ok-panel">${esc(note || "OK")}</div>`;
    return;
  }
  el.innerHTML = `<div class="errors-panel"><h4>${errors.length} error${errors.length === 1 ? "" : "s"}</h4><ul>` +
    errors.map((e) => `<li><strong>${esc(e.path || "<root>")}</strong>: ${esc(e.message)}</li>`).join("") +
    `</ul></div>`;
}

async function authorCheck(endpoint, okNote) {
  let problem;
  try {
    problem = authorProblemFromUi();
  } catch (e) {
    showAuthorMessages([{ path: "", message: e.message }], false);
    return;
  }
  try {
    const res = await api(endpoint, { method: "POST", body: JSON.stringify(problem) });
    showAuthorMessages(res.errors || [], res.valid, okNote);
  } catch (err) {
    showAuthorMessages(err.errors || [{ path: "", message: err.message }], false);
  }
}

async function saveAuthorProblem() {
  let problem;
  try {
    problem = authorProblemFromUi();
  } catch (e) {
    showAuthorMessages([{ path: "", message: e.message }], false);
    return;
  }
  $$(".tc-row").forEach((r) => r.classList.remove("invalid"));
  try {
    if (authorIsNew) {
      await api("/api/problems", { method: "POST", body: JSON.stringify(problem) });
    } else {
      await api(`/api/problems/${encodeURIComponent(problem.id)}`, {
        method: "PUT", body: JSON.stringify(problem),
      });
    }
    location.hash = `#/problem/${encodeURIComponent(problem.id)}`;
  } catch (err) {
    showAuthorMessages(err.errors || [{ path: "", message: err.message }], false);
  }
}

/* ------------------------------ boot ------------------------------ */

$("#theme-toggle").onclick = () => {
  applyTheme(document.documentElement.dataset.theme === "light" ? "dark" : "light");
};
syncThemeToggle();

$("#problem-notes").addEventListener("input", () => {
  $("#notes-status").textContent = "";
  clearTimeout(notesTimer);
  notesTimer = setTimeout(saveNotes, 800);
});
$("#problem-notes").addEventListener("blur", () => {
  clearTimeout(notesTimer);
  if ($("#notes-status").textContent !== "saved ✓") saveNotes();
});
$("#btn-clear-subs").onclick = async () => {
  if (!currentDetail || !subsCache.length) return;
  if (!confirm(`Clear all ${subsCache.length} submission(s) for '${currentDetail.problem.id}'?`)) return;
  try {
    await api(
      `/api/problems/${encodeURIComponent(currentDetail.problem.id)}/submissions`,
      { method: "DELETE" }
    );
    fetchSubmissions();
  } catch (err) {
    alert(`Could not clear submissions: ${err.message}`);
  }
};
$("#btn-adhoc").onclick = runAdhoc;

route();