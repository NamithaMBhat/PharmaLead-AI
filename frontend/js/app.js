/**
 * PharmaLead AI — Main Application Controller
 */

import {
  apiFetch,
  clearSession,
  escapeHtml,
  formatINR,
  getStoredUser,
  getToken,
  saveSession,
} from "./api.js";
import {
  renderHorizontalBarList,
  renderPriorityDonut,
  renderTerritoryBars,
} from "./charts.js";
import { openLeadDrawer } from "./drawer.js";
import {
  renderAssignmentView,
  renderCaptureView,
  renderComplianceView,
  renderCopilotAndWhatIfView,
  renderDuplicatesView,
  renderSettingsView,
  wireCaptureHandlers,
} from "./views_ops.js";

const state = {
  user: getStoredUser(),
  view: "dashboard",
  meta: null,
  dashboardTerritory: "",
  leadFilters: {
    search: "",
    territory: "",
    therapeutic_area: "",
    priority: "",
    assignment_status: "",
    stalled_only: false,
    page: 1,
  },
  drawerLeadId: null,
  drawerTab: "overview",
  drawerData: null,
  chatHistory: [],
  notifications: { unread_count: 0, notifications: [] },
};

function toast(message, type = "info") {
  const container = document.getElementById("toast-container");
  if (!container) return;
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = message;
  container.appendChild(el);
  setTimeout(() => el.remove(), 4200);
}

const callbacks = {
  toast,
  refreshCurrentView: () => renderCurrentView(),
};

async function bootstrap() {
  if (!getToken()) {
    await renderLogin();
    return;
  }
  try {
    const [me, meta, notifs] = await Promise.all([
      apiFetch("/api/auth/me"),
      apiFetch("/api/leads/meta"),
      apiFetch("/api/analytics/notifications").catch(() => ({ unread_count: 0, notifications: [] })),
    ]);
    state.user = me;
    state.meta = meta;
    state.notifications = notifs;
    renderShell();
    await renderCurrentView();
  } catch {
    clearSession();
    state.user = null;
    await renderLogin();
  }
}

async function renderLogin() {
  const app = document.getElementById("app");
  let demoAccounts = [];
  try {
    const res = await apiFetch("/api/auth/demo-accounts");
    demoAccounts = res.accounts || [];
  } catch {
    demoAccounts = [
      { username: "manager", role: "manager", label: "Sales Manager" },
      { username: "compliance", role: "compliance", label: "Compliance Officer" },
      { username: "rep001", role: "rep", label: "Territory Rep (REP001)" },
    ];
  }

  app.innerHTML = `
    <div class="login-shell">
      <div class="login-hero">
        <div>
          <div class="brand-pill">🧬 PharmaLead AI • Life Sciences CRM Intelligence</div>
          <h1>AI-Powered Lead Qualification, Smart Assignment &amp; Opportunity Acceleration</h1>
          <p>
            Unify omnichannel healthcare inquiries, qualify high-potential HCPs &amp; hospitals with
            explainable ML scoring, route leads to specialist reps, and enforce DPDP Act 2023 &amp; UCPMP 2024 compliance.
          </p>
          <div class="hero-features">
            <div class="hero-feature">
              <strong>Module 1–2: NLP Capture &amp; Explainable Scoring</strong>
              <span>Multimodal card/voice extraction + Rule &amp; Logistic Regression SHAP attributions</span>
            </div>
            <div class="hero-feature">
              <strong>Module 3: SciPy Global Rep Routing</strong>
              <span>Territory, therapeutic specialty, segment, capacity &amp; override feedback</span>
            </div>
            <div class="hero-feature">
              <strong>Module 4–5: GenAI Copilot &amp; Stall Detector</strong>
              <span>Meeting prep briefs, Next Best Action, survival benchmarks &amp; What-If simulator</span>
            </div>
            <div class="hero-feature">
              <strong>Module 6: DPDP &amp; UCPMP Guardrails</strong>
              <span>Consent gating, promotional claim scanner, Right to Erasure &amp; immutable audit log</span>
            </div>
          </div>
        </div>
        <div style="font-size:12px;color:#94a3b8;">
          PharmaLead AI Platform • Pre-loaded with 500 synthetic healthcare leads across 6 Indian territories &amp; 20 reps
        </div>
      </div>

      <div class="login-card-wrap">
        <div class="login-card">
          <h2>Sign in to PharmaLead AI</h2>
          <p class="login-sub">Authenticate with role-based access control (Manager, Compliance, Admin, or Field Rep)</p>
          <form id="login-form">
            <div class="field">
              <label>Username</label>
              <input class="input" id="login-user" value="manager" required />
            </div>
            <div class="field">
              <label>Password</label>
              <input class="input" id="login-pass" type="password" value="PharmaDemo2026!" required />
            </div>
            <button class="btn btn-primary" style="width:100%;margin-top:6px;" type="submit">Sign In</button>
          </form>

          <div style="margin-top:20px;">
            <div class="muted" style="font-weight:600;text-transform:uppercase;font-size:11px;">Quick Demo Personas (Password: PharmaDemo2026!)</div>
            <div class="demo-grid">
              ${demoAccounts
                .slice(0, 6)
                .map(
                  (acc) => `
                <button class="demo-btn" type="button" data-demo-user="${escapeHtml(acc.username)}">
                  <strong>${escapeHtml(acc.username)}</strong>
                  <span>${escapeHtml(acc.label)}</span>
                </button>`
                )
                .join("")}
            </div>
          </div>
        </div>
      </div>
    </div>
  `;

  document.querySelectorAll("[data-demo-user]").forEach((btn) => {
    btn.onclick = () => {
      document.getElementById("login-user").value = btn.getAttribute("data-demo-user");
      document.getElementById("login-pass").value = "PharmaDemo2026!";
      document.getElementById("login-form").requestSubmit();
    };
  });

  document.getElementById("login-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      const res = await apiFetch("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({
          username: document.getElementById("login-user").value,
          password: document.getElementById("login-pass").value,
        }),
      });
      saveSession(res.access_token, res.user);
      state.user = res.user;
      toast(`Welcome, ${res.user.full_name}!`, "success");
      await bootstrap();
    } catch (err) {
      toast(err.message, "error");
    }
  };
}

function getNavItems() {
  const role = state.user?.role || "rep";
  const isManager = ["manager", "admin"].includes(role);
  const items = [
    { id: "dashboard", label: "Executive Dashboard", sub: "KPIs, Funnel & Risk" },
    { id: "leads", label: role === "rep" ? "My Assigned Leads" : "Lead Pipeline (500+)", sub: "Qualify & 360° AI" },
    { id: "capture", label: "Capture & NLP Intake", sub: "Form, Card & Voice" },
  ];
  if (isManager) {
    items.push({ id: "assignment", label: "Smart Assignment", sub: "SciPy Optimizer & Reps" });
    items.push({ id: "duplicates", label: "Duplicate Merge", sub: "TF-IDF & Golden Record" });
  }
  items.push({ id: "copilot", label: "GenAI Copilot & Sim", sub: "Assistant & What-If" });
  items.push({ id: "compliance", label: "DPDP & UCPMP", sub: "Guardrails & Audit" });
  if (isManager) {
    items.push({ id: "settings", label: "Scoring Rules", sub: "Weights & ML Retrain" });
  }
  return items;
}

function renderShell() {
  const nav = getNavItems();
  const app = document.getElementById("app");
  app.innerHTML = `
    <div class="app-shell">
      <aside class="sidebar">
        <div class="sidebar-brand">
          <h1>🧬 PharmaLead AI</h1>
          <small>Life Sciences CRM Intelligence</small>
        </div>
        <div class="nav-list">
          ${nav
            .map(
              (n) => `
            <button class="nav-item ${state.view === n.id ? "active" : ""}" data-nav="${n.id}">
              <div>
                <div>${escapeHtml(n.label)}</div>
                <div style="font-size:11px;opacity:0.75;">${escapeHtml(n.sub)}</div>
              </div>
            </button>`
            )
            .join("")}
        </div>
        <div class="sidebar-footer">
          <div><strong>${escapeHtml(state.user.full_name)}</strong></div>
          <div class="user-role-tag">${escapeHtml(state.user.role)}${state.user.rep_id ? ` • ${escapeHtml(state.user.rep_id)}` : ""}</div>
          <div style="margin-top:10px;display:flex;gap:8px;">
            <a href="/docs" target="_blank" class="btn btn-secondary btn-sm" style="text-decoration:none;flex:1;">API Docs</a>
            <button class="btn btn-secondary btn-sm" id="btn-logout" style="flex:1;">Logout</button>
          </div>
        </div>
      </aside>
      <main class="main-area">
        <header class="topbar">
          <div class="topbar-title">
            <h2 id="page-title">Executive Dashboard</h2>
            <p id="page-subtitle">Real-time qualification, territory routing &amp; opportunity velocity</p>
          </div>
          <div class="topbar-actions">
            <button class="btn btn-secondary btn-sm" id="btn-notifs">
              🔔 Notifications ${state.notifications.unread_count > 0 ? `<span class="badge badge-danger">${state.notifications.unread_count}</span>` : ""}
            </button>
            <button class="btn btn-primary btn-sm" id="btn-quick-capture">+ Capture Lead</button>
          </div>
        </header>
        <div class="content" id="view-root">Loading...</div>
      </main>
    </div>
    <div id="drawer-root"></div>
  `;

  document.querySelectorAll("[data-nav]").forEach((btn) => {
    btn.onclick = () => {
      state.view = btn.getAttribute("data-nav");
      renderShell();
      renderCurrentView();
    };
  });

  document.getElementById("btn-logout").onclick = () => {
    clearSession();
    state.user = null;
    renderLogin();
  };

  document.getElementById("btn-quick-capture").onclick = () => {
    state.view = "capture";
    renderShell();
    renderCurrentView();
  };

  document.getElementById("btn-notifs").onclick = async () => {
    const res = await apiFetch("/api/analytics/notifications");
    state.notifications = res;
    if (!res.notifications.length) {
      toast("No notifications for your account yet.");
      return;
    }
    const latest = res.notifications[0];
    toast(`${latest.title}: ${latest.message}`, "success");
    if (!latest.is_read) {
      await apiFetch(`/api/analytics/notifications/${latest.id}/read`, { method: "POST" });
      state.notifications.unread_count = Math.max(0, state.notifications.unread_count - 1);
      renderShell();
      renderCurrentView();
    }
  };
}

async function renderCurrentView() {
  const root = document.getElementById("view-root");
  const titleEl = document.getElementById("page-title");
  const subEl = document.getElementById("page-subtitle");
  if (!root) return;

  const metaMap = {
    dashboard: ["Executive Management Dashboard", "Pipeline velocity, territory performance, conversion prediction & risk alerts"],
    leads: ["Lead Qualification & Opportunity Pipeline", "Click any lead to inspect SHAP explainability, enrichment, rep match & GenAI drafts"],
    capture: ["Omnichannel Lead Capture & Multimodal NLP", "Extract structured pharma leads from field notes, business cards, WhatsApp & batch files"],
    assignment: ["Intelligent Assignment & Rep Workload", "Global SciPy linear_sum_assignment optimization & capacity balancing"],
    duplicates: ["Duplicate Detection & Golden Record Merge", "RapidFuzz + TF-IDF similarity blocking prevents duplicate rep outreach"],
    copilot: ["GenAI Sales Copilot & What-If Simulator", "Query live pipeline insights and simulate scoring policy impacts"],
    compliance: ["DPDP Act 2023 & UCPMP 2024 Compliance", "Consent gating, promotional guardrail checks, Right to Erasure & audit trail"],
    settings: ["Configurable Scoring Rules & ML Model", "Tune criteria weights, priority thresholds & retrain Logistic Regression"],
  };
  if (metaMap[state.view]) {
    titleEl.textContent = metaMap[state.view][0];
    subEl.textContent = metaMap[state.view][1];
  }

  root.innerHTML = `<div class="card"><p class="muted">Loading ${escapeHtml(state.view)}...</p></div>`;

  try {
    if (state.view === "dashboard") {
      await renderDashboardView(root);
    } else if (state.view === "leads") {
      await renderLeadsView(root);
    } else if (state.view === "capture") {
      root.innerHTML = renderCaptureView(state, callbacks);
      wireCaptureHandlers(state, callbacks);
    } else if (state.view === "assignment") {
      const v = await renderAssignmentView(state, callbacks);
      root.innerHTML = v.html;
      v.wire();
    } else if (state.view === "duplicates") {
      const v = await renderDuplicatesView(callbacks);
      root.innerHTML = v.html;
      v.wire();
    } else if (state.view === "copilot") {
      const v = renderCopilotAndWhatIfView(state, callbacks);
      root.innerHTML = v.html;
      v.wire();
    } else if (state.view === "compliance") {
      const v = await renderComplianceView(state, callbacks);
      root.innerHTML = v.html;
      v.wire();
    } else if (state.view === "settings") {
      const v = await renderSettingsView(callbacks);
      root.innerHTML = v.html;
      v.wire();
    }
  } catch (err) {
    root.innerHTML = `<div class="card"><p style="color:#dc2626;">Error: ${escapeHtml(err.message)}</p></div>`;
  }
}

async function renderDashboardView(root) {
  const qs = state.dashboardTerritory ? `?territory=${encodeURIComponent(state.dashboardTerritory)}` : "";
  const [dash, alertsRes] = await Promise.all([
    apiFetch(`/api/analytics/dashboard${qs}`),
    apiFetch("/api/analytics/alerts?status=Active"),
  ]);
  const k = dash.kpis;
  const isManager = ["manager", "admin"].includes(state.user.role);

  const stageItems = Object.entries(dash.stage_distribution || {}).map(([stage, count]) => ({ stage, count }));
  const sourceRows = (dash.source_effectiveness || [])
    .map(
      (s) => `
    <tr>
      <td><strong>${escapeHtml(s.source)}</strong></td>
      <td>${s.leads}</td>
      <td>${s.qualified}</td>
      <td>${s.avg_score}</td>
      <td>${s.conversion_pct}%</td>
    </tr>`
    )
    .join("");

  root.innerHTML = `
    <div class="filter-bar">
      <select id="dash-territory">
        <option value="">All Territories</option>
        ${(state.meta?.territories || [])
          .map((t) => `<option value="${escapeHtml(t.territory)}" ${state.dashboardTerritory === t.territory ? "selected" : ""}>${escapeHtml(t.territory)}</option>`)
          .join("")}
      </select>
      ${isManager ? `<button class="btn btn-secondary btn-sm" id="btn-scan-stalled">🔄 Refresh Stalled Detector</button>` : ""}
      ${isManager ? `<button class="btn btn-primary btn-sm" id="btn-dash-opt">⚡ Auto-Assign Pending (${k.pending_assignment})</button>` : ""}
    </div>

    <div class="kpi-grid">
      <div class="kpi-card"><div class="kpi-label">Total Active Leads</div><div class="kpi-val">${k.total_leads}</div><div class="kpi-sub">${k.qualified_leads} Qualified • ${k.unqualified_leads} Unqualified</div></div>
      <div class="kpi-card"><div class="kpi-label">High-Priority Leads</div><div class="kpi-val" style="color:#dc2626;">${k.high_priority_leads}</div><div class="kpi-sub">${k.pending_assignment} Pending Assignment</div></div>
      <div class="kpi-card"><div class="kpi-label">Expected Pipeline</div><div class="kpi-val" style="color:#0f766e;">${formatINR(k.expected_pipeline_inr)}</div><div class="kpi-sub">Total Est: ${formatINR(k.total_potential_inr)}</div></div>
      <div class="kpi-card"><div class="kpi-label">Conversion &amp; Velocity</div><div class="kpi-val">${k.conversion_rate_pct}%</div><div class="kpi-sub">${k.converted_leads} Won • Avg ${k.avg_assignment_hours}h assign</div></div>
      <div class="kpi-card"><div class="kpi-label">Stalled &amp; Escalated</div><div class="kpi-val" style="color:#d97706;">${k.stalled_opportunities}</div><div class="kpi-sub">${k.escalated_opportunities} Escalated • ${k.overdue_followups} Overdue</div></div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-header"><h3>Priority Qualification Split</h3><span class="badge badge-info">Rule + ML Blended</span></div>
        ${renderPriorityDonut(dash.priority_distribution)}
      </div>
      <div class="card">
        <div class="card-header"><h3>Territory Expected Pipeline (INR)</h3></div>
        ${renderTerritoryBars(dash.territory_performance)}
      </div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-header"><h3>Opportunity Funnel Stages</h3><span class="muted">Avg Lead-to-Win: ${k.avg_conversion_days}d</span></div>
        ${renderHorizontalBarList(stageItems, "stage", "count", null, "#0f766e", (v) => `${v} leads`)}
      </div>
      <div class="card">
        <div class="card-header"><h3>Lead Source Effectiveness</h3></div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Source</th><th>Leads</th><th>Qualified</th><th>Avg Score</th><th>Conv %</th></tr></thead>
            <tbody>${sourceRows}</tbody>
          </table>
        </div>
      </div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-header"><h3>Opportunities Needing Immediate Attention</h3><span class="badge badge-danger">${(dash.at_risk_leads || []).length} Flagged</span></div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Lead</th><th>Organization</th><th>Stage / Inactive</th><th>Risk</th></tr></thead>
            <tbody>
              ${(dash.at_risk_leads || [])
                .map(
                  (ld) => `
                <tr class="clickable" data-dash-lead="${escapeHtml(ld.lead_id)}">
                  <td><strong>${escapeHtml(ld.lead_id)}</strong></td>
                  <td>${escapeHtml(ld.organization_name)}<div class="muted">${escapeHtml(ld.recommended_next_action || "")}</div></td>
                  <td>${escapeHtml(ld.opportunity_stage)} (${ld.days_inactive}d)</td>
                  <td><span class="badge ${ld.risk_level === "High" ? "badge-danger" : "badge-warn"}">${escapeHtml(ld.risk_level)}</span></td>
                </tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>
      </div>

      <div class="card">
        <div class="card-header"><h3>Open Risk &amp; Compliance Alerts (${(alertsRes.alerts || []).length})</h3></div>
        <div style="max-height:340px;overflow-y:auto;">
          ${(alertsRes.alerts || [])
            .slice(0, 12)
            .map(
              (al) => `
            <div style="padding:10px;border:1px solid #e2e8f0;border-radius:8px;margin-bottom:8px;font-size:13px;">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <strong>${escapeHtml(al.lead_id)} • <span class="badge badge-warn">${escapeHtml(al.alert_type)}</span></strong>
                <button class="btn btn-secondary btn-sm" data-resolve-alert="${al.id}">Resolve</button>
              </div>
              <div style="margin-top:4px;">${escapeHtml(al.reason)}</div>
              <div class="muted" style="margin-top:2px;">Next: ${escapeHtml(al.suggested_next_action)}</div>
            </div>`
            )
            .join("") || `<p class="muted">No active alerts.</p>`}
        </div>
      </div>
    </div>
  `;

  document.getElementById("dash-territory").onchange = (e) => {
    state.dashboardTerritory = e.target.value;
    renderCurrentView();
  };
  document.querySelectorAll("[data-dash-lead]").forEach((r) => {
    r.onclick = () => openLeadDrawer(r.getAttribute("data-dash-lead"), state, callbacks);
  });
  document.querySelectorAll("[data-resolve-alert]").forEach((b) => {
    b.onclick = async () => {
      await apiFetch(`/api/analytics/alerts/${b.getAttribute("data-resolve-alert")}/resolve`, {
        method: "POST",
        body: JSON.stringify({ action_taken: "Acknowledged on dashboard" }),
      });
      toast("Alert resolved.", "success");
      renderCurrentView();
    };
  });
  const scanBtn = document.getElementById("btn-scan-stalled");
  if (scanBtn) {
    scanBtn.onclick = async () => {
      const res = await apiFetch("/api/analytics/scan-stalled", { method: "POST" });
      toast(`Scanned ${res.scanned} leads: ${res.stalled} stalled, ${res.escalated} escalated.`, "success");
      renderCurrentView();
    };
  }
  const optBtn = document.getElementById("btn-dash-opt");
  if (optBtn) {
    optBtn.onclick = async () => {
      const res = await apiFetch("/api/assignment/batch-optimize", { method: "POST", body: JSON.stringify({ limit: 30 }) });
      toast(`Batch assigned ${res.assigned_count} pending leads!`, "success");
      renderCurrentView();
    };
  }
}

async function renderLeadsView(root) {
  const f = state.leadFilters;
  const params = new URLSearchParams({ page: String(f.page), page_size: "20" });
  if (f.search) params.set("search", f.search);
  if (f.territory) params.set("territory", f.territory);
  if (f.therapeutic_area) params.set("therapeutic_area", f.therapeutic_area);
  if (f.priority) params.set("priority", f.priority);
  if (f.assignment_status) params.set("assignment_status", f.assignment_status);
  if (f.stalled_only) params.set("stalled_only", "true");

  const data = await apiFetch(`/api/leads?${params.toString()}`);
  const totalPages = Math.max(1, Math.ceil(data.total / data.page_size));

  root.innerHTML = `
    <div class="card">
      <div class="filter-bar">
        <input class="input" id="flt-search" placeholder="Search lead ID, hospital, contact..." value="${escapeHtml(f.search)}" style="min-width:220px;" />
        <select id="flt-terr">
          <option value="">All Territories</option>
          ${(state.meta?.territories || []).map((t) => `<option value="${escapeHtml(t.territory)}" ${f.territory === t.territory ? "selected" : ""}>${escapeHtml(t.territory)}</option>`).join("")}
        </select>
        <select id="flt-area">
          <option value="">All Therapeutic Areas</option>
          ${["Oncology", "Cardiology", "Diagnostics", "Vaccines", "Critical Care", "General Medicine"].map((a) => `<option ${f.therapeutic_area === a ? "selected" : ""}>${a}</option>`).join("")}
        </select>
        <select id="flt-prio">
          <option value="">All Priorities</option>
          <option ${f.priority === "High" ? "selected" : ""}>High</option>
          <option ${f.priority === "Medium" ? "selected" : ""}>Medium</option>
          <option ${f.priority === "Low" ? "selected" : ""}>Low</option>
        </select>
        <select id="flt-assign">
          <option value="">All Assignment</option>
          <option ${f.assignment_status === "Pending" ? "selected" : ""}>Pending</option>
          <option ${f.assignment_status === "Assigned" ? "selected" : ""}>Assigned</option>
        </select>
        <label style="font-size:13px;"><input type="checkbox" id="flt-stalled" ${f.stalled_only ? "checked" : ""} /> Stalled / Overdue</label>
      </div>

      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Lead ID</th><th>Organization &amp; Contact</th><th>Territory</th><th>Therapeutic &amp; Product</th>
              <th>Blended Score</th><th>ML Prob</th><th>Potential</th><th>Stage</th><th>Rep</th><th>Consent</th>
            </tr>
          </thead>
          <tbody>
            ${(data.items || [])
              .map((ld) => {
                const pCls = ld.priority_category === "High" ? "badge-high" : ld.priority_category === "Medium" ? "badge-medium" : "badge-low";
                const cCls = ld.consent_status === "Yes" ? "badge-success" : ld.consent_status === "No" ? "badge-danger" : "badge-warn";
                return `
                  <tr class="clickable" data-lead-row="${escapeHtml(ld.lead_id)}">
                    <td><strong>${escapeHtml(ld.lead_id)}</strong>${ld.is_stalled ? `<div class="badge badge-danger" style="margin-top:3px;">Stalled</div>` : ""}</td>
                    <td><strong>${escapeHtml(ld.organization_name || "—")}</strong><div class="muted">${escapeHtml(ld.contact_person || "—")} • ${escapeHtml(ld.organization_type || "")}</div></td>
                    <td>${escapeHtml(ld.territory || "—")}<div class="muted">${escapeHtml(ld.city || "")}</div></td>
                    <td>${escapeHtml(ld.therapeutic_area || "—")}<div class="muted">${escapeHtml(ld.product_interest || "—")}</div></td>
                    <td><span class="badge ${pCls}">${ld.blended_score} (${escapeHtml(ld.priority_category)})</span></td>
                    <td><strong>${Math.round((ld.ml_conversion_probability || 0) * 100)}%</strong></td>
                    <td>${formatINR(ld.estimated_annual_business_potential_inr)}</td>
                    <td>${escapeHtml(ld.opportunity_stage)}</td>
                    <td>${escapeHtml(ld.assigned_rep_name || ld.assigned_rep_id || "Pending")}</td>
                    <td><span class="badge ${cCls}">${escapeHtml(ld.consent_status)}</span></td>
                  </tr>`;
              })
              .join("")}
          </tbody>
        </table>
      </div>

      <div style="display:flex;justify-content:space-between;align-items:center;margin-top:14px;">
        <span class="muted">Showing page ${data.page} of ${totalPages} (${data.total} total leads)</span>
        <div style="display:flex;gap:8px;">
          <button class="btn btn-secondary btn-sm" id="pg-prev" ${data.page <= 1 ? "disabled" : ""}>← Previous</button>
          <button class="btn btn-secondary btn-sm" id="pg-next" ${data.page >= totalPages ? "disabled" : ""}>Next →</button>
        </div>
      </div>
    </div>
  `;

  const applyFilter = (resetPage = true) => {
    f.search = document.getElementById("flt-search").value;
    f.territory = document.getElementById("flt-terr").value;
    f.therapeutic_area = document.getElementById("flt-area").value;
    f.priority = document.getElementById("flt-prio").value;
    f.assignment_status = document.getElementById("flt-assign").value;
    f.stalled_only = document.getElementById("flt-stalled").checked;
    if (resetPage) f.page = 1;
    renderCurrentView();
  };

  let searchTimer = null;
  document.getElementById("flt-search").oninput = () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => applyFilter(true), 280);
  };
  ["flt-terr", "flt-area", "flt-prio", "flt-assign", "flt-stalled"].forEach((id) => {
    document.getElementById(id).onchange = () => applyFilter(true);
  });
  document.getElementById("pg-prev").onclick = () => {
    f.page = Math.max(1, f.page - 1);
    renderCurrentView();
  };
  document.getElementById("pg-next").onclick = () => {
    f.page = Math.min(totalPages, f.page + 1);
    renderCurrentView();
  };
  document.querySelectorAll("[data-lead-row]").forEach((row) => {
    row.onclick = () => {
      state.drawerTab = "overview";
      openLeadDrawer(row.getAttribute("data-lead-row"), state, callbacks);
    };
  });
}

bootstrap();
