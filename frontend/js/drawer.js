/**
 * Lead 360 Intelligence Drawer:
 * - Score Breakdown & SHAP Explainability
 * - AI Enrichment Suggestions (Accept / Reject)
 * - Intelligent Rep Assignment ("Why Rep A, Why Not Rep B" + Override)
 * - GenAI Copilot Brief & UCPMP/DPDP Guardrailed Drafts
 * - Interaction Logger & Stage Progression
 */

import { apiFetch, escapeHtml, formatINR } from "./api.js";
import { renderHorizontalBarList } from "./charts.js";

export async function openLeadDrawer(leadId, state, callbacks) {
  state.drawerLeadId = leadId;
  state.drawerTab = state.drawerTab || "overview";
  renderDrawerLoading(leadId);

  try {
    const [detail, brief, assignEval] = await Promise.all([
      apiFetch(`/api/leads/${encodeURIComponent(leadId)}`),
      apiFetch(`/api/copilot/leads/${encodeURIComponent(leadId)}/brief`),
      apiFetch(`/api/assignment/leads/${encodeURIComponent(leadId)}/evaluate`),
    ]);
    state.drawerData = { detail, brief, assignEval, draftResult: null };
    renderLeadDrawer(state, callbacks);
  } catch (err) {
    callbacks.toast(err.message, "error");
    closeLeadDrawer(state);
  }
}

export function closeLeadDrawer(state) {
  state.drawerLeadId = null;
  state.drawerData = null;
  const el = document.getElementById("drawer-root");
  if (el) el.innerHTML = "";
}

function renderDrawerLoading(leadId) {
  let root = document.getElementById("drawer-root");
  if (!root) {
    root = document.createElement("div");
    root.id = "drawer-root";
    document.body.appendChild(root);
  }
  root.innerHTML = `
    <div class="drawer-backdrop">
      <div class="drawer">
        <h3>Loading Lead ${escapeHtml(leadId)}...</h3>
        <p class="muted">Computing SHAP attributions, rep fit matrix, and GenAI copilot brief...</p>
      </div>
    </div>
  `;
}

export function renderLeadDrawer(state, callbacks) {
  const root = document.getElementById("drawer-root");
  if (!root || !state.drawerData) return;

  const { detail, brief, assignEval, draftResult } = state.drawerData;
  const ld = detail.lead;
  const tab = state.drawerTab || "overview";
  const isManager = ["manager", "admin"].includes(state.user.role);

  const prioClass =
    ld.priority_category === "High"
      ? "badge-high"
      : ld.priority_category === "Medium"
      ? "badge-medium"
      : "badge-low";

  const consentClass =
    ld.consent_status === "Yes"
      ? "badge-success"
      : ld.consent_status === "No"
      ? "badge-danger"
      : "badge-warn";

  root.innerHTML = `
    <div class="drawer-backdrop" id="drawer-backdrop">
      <div class="drawer">
        <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px;">
          <div>
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              <span class="badge badge-info">${escapeHtml(ld.lead_id)}</span>
              <span class="badge ${prioClass}">${escapeHtml(ld.priority_category)} Priority (${ld.blended_score}/100)</span>
              <span class="badge ${consentClass}">DPDP Consent: ${escapeHtml(ld.consent_status)}</span>
              ${ld.is_stalled ? `<span class="badge badge-danger">Stalled ${ld.days_inactive}d</span>` : ""}
            </div>
            <h2 style="margin:8px 0 4px;">${escapeHtml(ld.organization_name || "Unnamed Organization")}</h2>
            <p class="muted" style="margin:0;">
              ${escapeHtml(ld.organization_type || "Healthcare")} • ${escapeHtml(ld.city || "")}, ${escapeHtml(ld.territory || "")}
              • ${escapeHtml(ld.therapeutic_area || "")} (${escapeHtml(ld.product_interest || "No product")})
            </p>
          </div>
          <button class="btn btn-secondary btn-sm" id="drawer-close-btn">✕ Close</button>
        </div>

        <div class="tab-row">
          <button class="tab-btn ${tab === "overview" ? "active" : ""}" data-dtab="overview">360° &amp; SHAP AI</button>
          <button class="tab-btn ${tab === "copilot" ? "active" : ""}" data-dtab="copilot">GenAI Copilot &amp; Drafts</button>
          <button class="tab-btn ${tab === "assignment" ? "active" : ""}" data-dtab="assignment">Smart Assignment</button>
          <button class="tab-btn ${tab === "activity" ? "active" : ""}" data-dtab="activity">Interactions &amp; Stage</button>
        </div>

        <div id="drawer-body">
          ${tab === "overview" ? renderOverviewTab(ld, detail, brief) : ""}
          ${tab === "copilot" ? renderCopilotTab(ld, brief, draftResult) : ""}
          ${tab === "assignment" ? renderAssignmentTab(ld, assignEval, isManager) : ""}
          ${tab === "activity" ? renderActivityTab(ld, detail, state.meta) : ""}
        </div>
      </div>
    </div>
  `;

  document.getElementById("drawer-close-btn").onclick = () => closeLeadDrawer(state);
  document.getElementById("drawer-backdrop").onclick = (e) => {
    if (e.target.id === "drawer-backdrop") closeLeadDrawer(state);
  };
  root.querySelectorAll("[data-dtab]").forEach((btn) => {
    btn.onclick = () => {
      state.drawerTab = btn.getAttribute("data-dtab");
      renderLeadDrawer(state, callbacks);
    };
  });

  wireDrawerActions(state, callbacks);
}

function renderOverviewTab(ld, detail, brief) {
  const breakdownBars = renderHorizontalBarList(
    (ld.score_breakdown || []).map((b) => ({
      label: `${b.factor} — ${b.reason}`,
      pts: b.points,
      max: b.max_points,
    })),
    "label",
    "pts",
    20,
    "#0f766e",
    (v, item) => `${v} / ${item.max}`
  );

  const shapHtml = (ld.shap_reasons || [])
    .map((s) => {
      const pos = s.shap_impact >= 0;
      return `
        <div style="display:flex;justify-content:space-between;align-items:center;padding:6px 0;border-bottom:1px solid #f1f5f9;font-size:13px;">
          <span>${escapeHtml(s.description)}</span>
          <span class="badge ${pos ? "badge-success" : "badge-danger"}">${s.shap_impact >= 0 ? "+" : ""}${s.shap_impact}</span>
        </div>
      `;
    })
    .join("");

  const suggHtml = (detail.enrichment_suggestions || []).length
    ? detail.enrichment_suggestions
        .map(
          (s) => `
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:8px;border:1px solid #e2e8f0;border-radius:8px;margin-bottom:6px;">
          <div>
            <strong>${escapeHtml(s.field_name)}</strong> → <span class="badge badge-info">${escapeHtml(s.suggested_value)}</span>
            <div class="muted">${escapeHtml(s.source_snippet || "")} (${Math.round(s.confidence * 100)}% conf.)</div>
          </div>
          <div>
            ${
              s.status === "Pending"
                ? `<button class="btn btn-primary btn-sm" data-sugg-accept="${s.id}">Accept</button>
                   <button class="btn btn-secondary btn-sm" data-sugg-reject="${s.id}">Reject</button>`
                : `<span class="badge badge-low">${escapeHtml(s.status)}</span>`
            }
          </div>
        </div>`
        )
        .join("")
    : `<p class="muted">No pending enrichment suggestions. Profile completeness: <strong>${escapeHtml(ld.completeness_status)}</strong>.</p>`;

  return `
    <div class="kpi-grid" style="grid-template-columns:repeat(4,1fr);margin-bottom:14px;">
      <div class="kpi-card"><div class="kpi-label">Rule Score</div><div class="kpi-val">${ld.rule_score}</div></div>
      <div class="kpi-card"><div class="kpi-label">ML Conv. Prob</div><div class="kpi-val">${Math.round((ld.ml_conversion_probability || 0) * 100)}%</div></div>
      <div class="kpi-card"><div class="kpi-label">Annual Value</div><div class="kpi-val" style="font-size:20px;">${formatINR(ld.estimated_annual_business_potential_inr)}</div></div>
      <div class="kpi-card"><div class="kpi-label">Stage</div><div class="kpi-val" style="font-size:16px;">${escapeHtml(ld.opportunity_stage)}</div></div>
    </div>

    <div class="card">
      <div class="card-header"><h3>Contact &amp; Account Profile</h3><span class="badge badge-info">${escapeHtml(ld.completeness_status)}</span></div>
      <div class="grid-2" style="margin-bottom:0;font-size:13px;">
        <div>
          <div><strong>Contact:</strong> ${escapeHtml(ld.contact_person || "—")} (${escapeHtml(ld.contact_role || "—")})</div>
          <div><strong>Email:</strong> ${escapeHtml(ld.email || "—")}</div>
          <div><strong>Phone:</strong> ${escapeHtml(ld.phone || "—")}</div>
        </div>
        <div>
          <div><strong>Source:</strong> ${escapeHtml(ld.lead_source || "—")}</div>
          <div><strong>Assigned Rep:</strong> ${escapeHtml(ld.assigned_rep_name || ld.assigned_rep_id || "Pending")}</div>
          <div><strong>Follow-up Due:</strong> ${escapeHtml(ld.follow_up_due_date || "—")}</div>
        </div>
      </div>
      ${ld.inquiry_message ? `<p style="margin:10px 0 0;padding:10px;background:#f8fafc;border-radius:8px;font-size:13px;"><strong>Inquiry:</strong> ${escapeHtml(ld.inquiry_message)}</p>` : ""}
    </div>

    <div class="card">
      <div class="card-header"><h3>Explainable AI: Top SHAP Drivers &amp; Rule Breakdown</h3></div>
      <p class="muted" style="margin-top:0;">${escapeHtml(ld.explainability_summary || brief.executive_summary)}</p>
      ${shapHtml}
      <h4 style="margin:14px 0 8px;font-size:13.5px;">7-Factor Configurable Rule Breakdown</h4>
      ${breakdownBars}
    </div>

    <div class="card">
      <div class="card-header">
        <h3>AI Missing-Info &amp; Enrichment Suggestions</h3>
        <button class="btn btn-secondary btn-sm" id="btn-rerun-enrich">Re-scan Enrichment</button>
      </div>
      ${suggHtml}
    </div>
  `;
}

function renderCopilotTab(ld, brief, draftResult) {
  const prepList = (brief.meeting_prep_brief || []).map((pt) => `<li style="margin-bottom:6px;">${escapeHtml(pt)}</li>`).join("");
  const riskList = (brief.risk_flags || []).length
    ? brief.risk_flags.map((rk) => `<div class="badge badge-warn" style="display:block;margin-bottom:6px;white-space:normal;border-radius:8px;padding:7px 10px;">⚠ ${escapeHtml(rk)}</div>`).join("")
    : `<p class="muted">No active compliance or stall risks flagged.</p>`;

  let draftHtml = "";
  if (draftResult) {
    const comp = draftResult.compliance;
    const vClass = comp.verdict === "Approved" ? "badge-success" : comp.verdict === "Needs Edit" ? "badge-warn" : "badge-danger";
    draftHtml = `
      <div style="margin-top:12px;padding:12px;border:1px solid #cbd5e1;border-radius:8px;background:#f8fafc;">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
          <strong>Generated ${escapeHtml(draftResult.channel)} Draft</strong>
          <span class="badge ${vClass}">Compliance Verdict: ${escapeHtml(comp.verdict)}</span>
        </div>
        <textarea rows="7" class="input" id="copilot-draft-text">${escapeHtml(draftResult.draft_text)}</textarea>
        ${(comp.flags || []).map((f) => `<div style="margin-top:6px;font-size:12.5px;color:#b91c1c;">• <strong>[${escapeHtml(f.clause)}]</strong> ${escapeHtml(f.message)}</div>`).join("")}
        ${comp.compliant_suggestion ? `<div style="margin-top:8px;padding:8px;background:#ecfdf5;border-radius:6px;font-size:12.5px;"><strong>Compliant Rewrite:</strong><br/>${escapeHtml(comp.compliant_suggestion)}</div>` : ""}
        <div style="margin-top:8px;display:flex;gap:8px;">
          <button class="btn btn-secondary btn-sm" id="btn-recheck-draft">Re-check Edited Draft (UCPMP/DPDP)</button>
        </div>
      </div>
    `;
  }

  return `
    <div class="card">
      <div class="card-header"><h3>Executive AI Summary &amp; Next Best Action</h3><span class="badge badge-info">${escapeHtml(brief.llm_mode)}</span></div>
      <p style="font-size:13.5px;">${escapeHtml(brief.executive_summary)}</p>
      <div style="padding:12px;background:#f0fdfa;border:1px solid #99f6e4;border-radius:8px;">
        <strong style="color:#0f766e;">Recommended Next Best Action (${escapeHtml(brief.recommended_timeline)})</strong>
        <div style="margin-top:4px;font-size:13.5px;">${escapeHtml(brief.next_best_action)}</div>
        <div class="muted" style="margin-top:4px;">Channel: ${escapeHtml(brief.recommended_channel)}</div>
      </div>
    </div>

    <div class="card">
      <h3>Meeting Preparation Brief</h3>
      <ul style="padding-left:18px;font-size:13px;margin:8px 0 0;">${prepList}</ul>
      <h4 style="margin:14px 0 8px;font-size:13.5px;">Risk &amp; Compliance Guardrail Flags</h4>
      ${riskList}
    </div>

    <div class="card">
      <h3>Generate UCPMP-Compliant Outreach Draft</h3>
      <div class="form-grid">
        <div class="field">
          <label>Channel</label>
          <select id="draft-channel">
            <option value="Email">Email</option>
            <option value="WhatsApp">WhatsApp</option>
          </select>
        </div>
        <div class="field">
          <label>Outreach Purpose</label>
          <select id="draft-purpose">
            <option value="introduction">Scientific Introduction</option>
            <option value="demo_scheduling">Clinical Demo Scheduling</option>
            <option value="quotation_follow_up">Quotation &amp; Dossier Follow-Up</option>
            <option value="consent_verification">DPDP Consent Verification (Non-Promotional)</option>
          </select>
        </div>
      </div>
      <button class="btn btn-primary" id="btn-generate-draft">Generate &amp; Compliance-Check Draft</button>
      ${draftHtml}
    </div>
  `;
}

function renderAssignmentTab(ld, assignEval, isManager) {
  const rec = assignEval.recommended_rep;
  const allElig = assignEval.all_eligible || [];
  const disq = assignEval.disqualified_in_territory || [];

  return `
    <div class="card">
      <div class="card-header">
        <h3>Intelligent Rep Match Recommendation</h3>
        <span class="badge badge-info">Current: ${escapeHtml(ld.assigned_rep_id || "Pending")}</span>
      </div>
      ${
        rec
          ? `<div style="padding:12px;background:#f0fdfa;border:1px solid #99f6e4;border-radius:8px;margin-bottom:12px;">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <strong>★ ${escapeHtml(rec.representative_name)} (${escapeHtml(rec.rep_id)})</strong>
                <span class="badge badge-success">Fit Score: ${rec.fit_score}/100</span>
              </div>
              <div class="muted" style="margin-top:4px;">${escapeHtml(rec.summary)}</div>
              ${
                isManager
                  ? `<button class="btn btn-primary btn-sm" style="margin-top:8px;" data-assign-rep="${escapeHtml(rec.rep_id)}">Assign to ${escapeHtml(rec.representative_name)}</button>`
                  : ""
              }
            </div>`
          : `<p class="muted">No eligible specialist found in ${escapeHtml(ld.territory || "this territory")}.</p>`
      }

      <h4 style="font-size:13.5px;margin:10px 0 8px;">Eligible Territory Candidates ("Why Rep A, Why Not Rep B")</h4>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Rep</th><th>Fit</th><th>Specializations</th><th>Load</th><th>Reason</th>${isManager ? "<th>Action</th>" : ""}</tr></thead>
          <tbody>
            ${allElig
              .map(
                (r) => `
              <tr>
                <td><strong>${escapeHtml(r.representative_name)}</strong><div class="muted">${escapeHtml(r.base_city)}</div></td>
                <td><strong>${r.fit_score}</strong></td>
                <td style="font-size:12px;">${escapeHtml(r.specializations)}</td>
                <td>${r.current_open_leads}/${r.max_active_leads}</td>
                <td style="font-size:12px;">${escapeHtml(r.summary)}</td>
                ${isManager ? `<td><button class="btn btn-secondary btn-sm" data-assign-rep="${escapeHtml(r.rep_id)}">Assign</button></td>` : ""}
              </tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>

      ${
        disq.length
          ? `<h4 style="font-size:13.5px;margin:14px 0 6px;">Disqualified in Territory</h4>
             ${disq.map((d) => `<div class="muted" style="margin-bottom:4px;">• <strong>${escapeHtml(d.representative_name)}</strong>: ${escapeHtml(d.reasons.join("; "))}</div>`).join("")}`
          : ""
      }
    </div>
  `;
}

function renderActivityTab(ld, detail, meta) {
  const stages = (meta?.stages || ["New", "Contacted", "Demo Requested", "Meeting Scheduled", "Quotation Requested", "Quotation Sent", "Negotiation", "Converted", "Lost"]);
  const interRows = (detail.interactions || []).length
    ? detail.interactions
        .map(
          (it) => `
        <div style="padding:10px;border:1px solid #e2e8f0;border-radius:8px;margin-bottom:8px;">
          <div style="display:flex;justify-content:space-between;">
            <strong>${escapeHtml(it.interaction_type)}</strong>
            <span class="muted">${escapeHtml((it.created_at || "").slice(0, 10))} by ${escapeHtml(it.created_by)}</span>
          </div>
          <div style="font-size:13px;margin-top:4px;">${escapeHtml(it.summary)}</div>
          ${it.outcome ? `<div class="muted" style="margin-top:3px;">Outcome: ${escapeHtml(it.outcome)}</div>` : ""}
        </div>`
        )
        .join("")
    : `<p class="muted">No logged interactions yet.</p>`;

  return `
    <div class="card">
      <h3>Log Sales Interaction &amp; Advance Stage</h3>
      <form id="interaction-form">
        <div class="form-grid">
          <div class="field">
            <label>Interaction Type</label>
            <select id="int-type">
              <option>Discovery Call</option>
              <option>Clinical Demo</option>
              <option>Quotation Sent</option>
              <option>Procurement Meeting</option>
              <option>Email Follow-Up</option>
            </select>
          </div>
          <div class="field">
            <label>Update Pipeline Stage</label>
            <select id="int-stage">
              ${stages.map((s) => `<option value="${escapeHtml(s)}" ${s === ld.opportunity_stage ? "selected" : ""}>${escapeHtml(s)}</option>`).join("")}
            </select>
          </div>
        </div>
        <div class="field">
          <label>Summary / Clinical Notes</label>
          <textarea id="int-summary" rows="3" required placeholder="e.g., Presented Oncology biomarker dossier to Chief Pathologist; requested institutional pricing slab."></textarea>
        </div>
        <div class="form-grid">
          <div class="field">
            <label>Outcome</label>
            <input class="input" id="int-outcome" placeholder="e.g., Positive — procurement review next week" />
          </div>
          <div class="field">
            <label>Next Follow-Up Date</label>
            <input class="input" type="date" id="int-next-date" value="${escapeHtml(ld.follow_up_due_date || "2026-12-05")}" />
          </div>
        </div>
        <button class="btn btn-primary" type="submit">Save Interaction &amp; Refresh AI Score</button>
      </form>
    </div>

    <div class="card">
      <h3>Interaction History</h3>
      ${interRows}
    </div>
  `;
}

function wireDrawerActions(state, callbacks) {
  const ld = state.drawerData.detail.lead;

  const enrichBtn = document.getElementById("btn-rerun-enrich");
  if (enrichBtn) {
    enrichBtn.onclick = async () => {
      await apiFetch(`/api/leads/${encodeURIComponent(ld.lead_id)}/enrich`, { method: "POST" });
      callbacks.toast("Enrichment suggestions refreshed.", "success");
      await openLeadDrawer(ld.lead_id, state, callbacks);
      callbacks.refreshCurrentView();
    };
  }

  document.querySelectorAll("[data-sugg-accept]").forEach((btn) => {
    btn.onclick = async () => {
      const sid = btn.getAttribute("data-sugg-accept");
      await apiFetch(`/api/leads/${encodeURIComponent(ld.lead_id)}/suggestions/${sid}/decide`, {
        method: "POST",
        body: JSON.stringify({ decision: "Accepted" }),
      });
      callbacks.toast("Enrichment applied and lead re-scored.", "success");
      await openLeadDrawer(ld.lead_id, state, callbacks);
      callbacks.refreshCurrentView();
    };
  });

  document.querySelectorAll("[data-sugg-reject]").forEach((btn) => {
    btn.onclick = async () => {
      const sid = btn.getAttribute("data-sugg-reject");
      await apiFetch(`/api/leads/${encodeURIComponent(ld.lead_id)}/suggestions/${sid}/decide`, {
        method: "POST",
        body: JSON.stringify({ decision: "Rejected" }),
      });
      callbacks.toast("Suggestion rejected.", "success");
      await openLeadDrawer(ld.lead_id, state, callbacks);
    };
  });

  const draftBtn = document.getElementById("btn-generate-draft");
  if (draftBtn) {
    draftBtn.onclick = async () => {
      const channel = document.getElementById("draft-channel").value;
      const purpose = document.getElementById("draft-purpose").value;
      const res = await apiFetch(`/api/copilot/leads/${encodeURIComponent(ld.lead_id)}/draft-outreach`, {
        method: "POST",
        body: JSON.stringify({ channel, purpose }),
      });
      state.drawerData.draftResult = res;
      renderLeadDrawer(state, callbacks);
    };
  }

  const recheckBtn = document.getElementById("btn-recheck-draft");
  if (recheckBtn) {
    recheckBtn.onclick = async () => {
      const draft_text = document.getElementById("copilot-draft-text").value;
      const channel = state.drawerData.draftResult.channel;
      const comp = await apiFetch(`/api/compliance/check-draft`, {
        method: "POST",
        body: JSON.stringify({ lead_id: ld.lead_id, channel, draft_text }),
      });
      state.drawerData.draftResult.draft_text = draft_text;
      state.drawerData.draftResult.compliance = comp;
      renderLeadDrawer(state, callbacks);
    };
  }

  document.querySelectorAll("[data-assign-rep]").forEach((btn) => {
    btn.onclick = async () => {
      const rep_id = btn.getAttribute("data-assign-rep");
      const recId = state.drawerData.assignEval?.recommended_rep?.rep_id;
      let override_reason = null;
      if (recId && rep_id !== recId) {
        override_reason = window.prompt("Override reason (logged for assignment feedback loop):", "Territory relationship priority") || "Manager preference";
      }
      await apiFetch(`/api/assignment/leads/${encodeURIComponent(ld.lead_id)}/assign`, {
        method: "POST",
        body: JSON.stringify({ rep_id, override_reason }),
      });
      callbacks.toast(`Assigned ${ld.lead_id} to ${rep_id}.`, "success");
      await openLeadDrawer(ld.lead_id, state, callbacks);
      callbacks.refreshCurrentView();
    };
  });

  const intForm = document.getElementById("interaction-form");
  if (intForm) {
    intForm.onsubmit = async (e) => {
      e.preventDefault();
      await apiFetch(`/api/leads/${encodeURIComponent(ld.lead_id)}/interactions`, {
        method: "POST",
        body: JSON.stringify({
          interaction_type: document.getElementById("int-type").value,
          new_stage: document.getElementById("int-stage").value,
          summary: document.getElementById("int-summary").value,
          outcome: document.getElementById("int-outcome").value || null,
          next_follow_up_date: document.getElementById("int-next-date").value || null,
        }),
      });
      callbacks.toast("Interaction logged & stall flags updated.", "success");
      await openLeadDrawer(ld.lead_id, state, callbacks);
      callbacks.refreshCurrentView();
    };
  }
}
