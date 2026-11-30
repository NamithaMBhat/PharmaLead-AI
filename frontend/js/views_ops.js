/**
 * Secondary operational modules:
 * - Capture & Multimodal Parser
 * - Assignment Hub & SciPy Batch Optimizer
 * - Duplicate Detection & Golden Record Merge
 * - GenAI Sales Copilot & What-If Simulator
 * - Compliance Center & Audit Logs
 * - Settings & Rules Engine
 */

import { apiFetch, escapeHtml, formatINR } from "./api.js";
import { openLeadDrawer } from "./drawer.js";

const SAMPLE_NOTES = {
  kannada_voice:
    "Namaskara, this is Dr. Kavitha Rao from Sparsh Oncology Hospital Bengaluru 560001. OncoCare Therapy A demo beku, annual budget around 24 lakhs. Contact kavitha.rao@sparshonco.example.com or 9845012345. Consent agreed.",
  business_card:
    "Dr. Rajesh Kulkarni | Chief Pathologist\nMetro Diagnostics & Pathology Lab\nPune 411001, Maharashtra\nEmail: r.kulkarni@metrodiag.example.com | +91 98220 55443\nInterested in DxSure Cancer Panel quotation.",
  whatsapp_hindi:
    "Namaste team, Apollo Specialty Clinic Chennai se Dr. Suresh Nair. CardioMed Plus pricing aur quotation chahiye urgently, est 15 lakh yearly. Call 9840077889.",
};

export function renderCaptureView(state, callbacks) {
  const meta = state.meta || {};
  const isManager = ["manager", "admin"].includes(state.user.role);

  return `
    <div class="grid-2">
      <div class="card">
        <div class="card-header">
          <h3>Multimodal NLP Lead Extractor</h3>
          <span class="badge badge-info">EN / Kannada / Hindi</span>
        </div>
        <p class="muted" style="margin-top:0;">Paste business card OCR text, WhatsApp messages, event registrations, or multilingual field notes.</p>
        <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px;">
          <button class="btn btn-secondary btn-sm" data-sample="kannada_voice">Sample: Kannada/EN Voice Note</button>
          <button class="btn btn-secondary btn-sm" data-sample="business_card">Sample: Business Card</button>
          <button class="btn btn-secondary btn-sm" data-sample="whatsapp_hindi">Sample: Hindi/EN WhatsApp</button>
        </div>
        <div class="field">
          <label>Source Channel</label>
          <select id="mm-channel">
            <option value="voice_note">Field Voice Note</option>
            <option value="business_card">Business Card Scan</option>
            <option value="whatsapp_note">WhatsApp Inquiry</option>
            <option value="event_registration">Medical Conference Registration</option>
          </select>
        </div>
        <div class="field">
          <label>Raw Unstructured Text</label>
          <textarea id="mm-text" rows="5" placeholder="Paste business card, conference note, or WhatsApp message..."></textarea>
        </div>
        <div style="display:flex;gap:8px;">
          <button class="btn btn-secondary" id="btn-mm-preview">Extract &amp; Preview Fields</button>
          <button class="btn btn-primary" id="btn-mm-create">Extract &amp; Create Lead</button>
        </div>
        <div id="mm-result" style="margin-top:12px;"></div>
      </div>

      <div class="card">
        <div class="card-header"><h3>Structured Lead Capture Form</h3><span class="badge badge-success">Auto-Score &amp; Dedupe</span></div>
        <form id="capture-form">
          <div class="form-grid">
            <div class="field"><label>Organization Name *</label><input class="input" id="cap-org" required placeholder="e.g., Manipal Oncology Centre" /></div>
            <div class="field"><label>Organization Type</label>
              <select id="cap-org-type">${(meta.organization_types || []).map((o) => `<option>${escapeHtml(o)}</option>`).join("")}</select>
            </div>
            <div class="field"><label>City</label><input class="input" id="cap-city" value="Bengaluru" /></div>
            <div class="field"><label>Territory</label>
              <select id="cap-territory">${(meta.territories || []).map((t) => `<option>${escapeHtml(t.territory)}</option>`).join("")}</select>
            </div>
            <div class="field"><label>Contact Person</label><input class="input" id="cap-contact" placeholder="Dr. Ananya Hegde" /></div>
            <div class="field"><label>Email</label><input class="input" id="cap-email" type="email" placeholder="doctor@hospital.org" /></div>
            <div class="field"><label>Phone</label><input class="input" id="cap-phone" placeholder="+91 98450 11223" /></div>
            <div class="field"><label>Therapeutic Area</label>
              <select id="cap-area">
                <option>Oncology</option><option>Cardiology</option><option>Diagnostics</option>
                <option>Vaccines</option><option>Critical Care</option><option>General Medicine</option>
              </select>
            </div>
            <div class="field"><label>Product Interest</label>
              <select id="cap-product">${(meta.products || []).map((p) => `<option>${escapeHtml(p.product_name)}</option>`).join("")}</select>
            </div>
            <div class="field"><label>Est. Annual Potential (INR)</label><input class="input" id="cap-inr" type="number" value="1800000" /></div>
            <div class="field"><label>Lead Source</label>
              <select id="cap-source">${(meta.lead_sources || []).map((s) => `<option>${escapeHtml(s)}</option>`).join("")}</select>
            </div>
            <div class="field"><label>DPDP Consent Status</label>
              <select id="cap-consent"><option value="Yes">Yes (Verified Opt-in)</option><option value="Unknown">Unknown</option><option value="No">No</option></select>
            </div>
          </div>
          <div style="display:flex;gap:18px;margin:8px 0 12px;font-size:13px;">
            <label><input type="checkbox" id="cap-demo" checked /> Demo Requested</label>
            <label><input type="checkbox" id="cap-quote" /> Quotation Requested</label>
          </div>
          <div class="field"><label>Inquiry Message</label><textarea id="cap-msg" rows="2" placeholder="Clinical or commercial requirements..."></textarea></div>
          <button class="btn btn-primary" type="submit">Capture, Score &amp; Check Duplicates</button>
        </form>
      </div>
    </div>

    ${
      isManager
        ? `<div class="card">
            <div class="card-header"><h3>Batch Import CSV / Excel Workbook</h3></div>
            <form id="upload-form" style="display:flex;gap:12px;align-items:center;flex-wrap:wrap;">
              <input type="file" id="upload-file" accept=".xlsx,.xls,.csv" required />
              <button class="btn btn-accent" type="submit">Upload &amp; Process Batch</button>
            </form>
          </div>`
        : ""
    }
  `;
}

export function wireCaptureHandlers(state, callbacks) {
  document.querySelectorAll("[data-sample]").forEach((btn) => {
    btn.onclick = () => {
      document.getElementById("mm-text").value = SAMPLE_NOTES[btn.getAttribute("data-sample")] || "";
    };
  });

  const runMM = async (autoCreate) => {
    const raw_text = document.getElementById("mm-text").value;
    const channel = document.getElementById("mm-channel").value;
    try {
      const res = await apiFetch("/api/leads/parse-multimodal", {
        method: "POST",
        body: JSON.stringify({ raw_text, channel, auto_create: autoCreate }),
      });
      const ex = res.extracted;
      document.getElementById("mm-result").innerHTML = `
        <div style="padding:12px;background:#f0fdfa;border:1px solid #99f6e4;border-radius:8px;font-size:13px;">
          <strong>Detected Language:</strong> ${escapeHtml(ex.detected_language)}<br/>
          <strong>Organization:</strong> ${escapeHtml(ex.organization_name)} (${escapeHtml(ex.organization_type)})<br/>
          <strong>Location:</strong> ${escapeHtml(ex.city)} → <em>${escapeHtml(ex.territory)}</em><br/>
          <strong>Contact:</strong> ${escapeHtml(ex.contact_person || "—")} • ${escapeHtml(ex.email || "—")} • ${escapeHtml(ex.phone || "—")}<br/>
          <strong>Interest:</strong> ${escapeHtml(ex.product_interest || "—")} (${escapeHtml(ex.therapeutic_area)}) • Est: ${formatINR(ex.estimated_annual_business_potential_inr)}
          ${res.created_lead ? `<div style="margin-top:8px;"><span class="badge badge-success">Created ${escapeHtml(res.created_lead.lead_id)} (Score ${res.created_lead.blended_score}/100)</span></div>` : ""}
        </div>
      `;
      if (res.created_lead) {
        callbacks.toast(`Created lead ${res.created_lead.lead_id} from multimodal note!`, "success");
        openLeadDrawer(res.created_lead.lead_id, state, callbacks);
      }
    } catch (err) {
      callbacks.toast(err.message, "error");
    }
  };

  document.getElementById("btn-mm-preview").onclick = () => runMM(false);
  document.getElementById("btn-mm-create").onclick = () => runMM(true);

  document.getElementById("capture-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      const res = await apiFetch("/api/leads", {
        method: "POST",
        body: JSON.stringify({
          organization_name: document.getElementById("cap-org").value,
          organization_type: document.getElementById("cap-org-type").value,
          city: document.getElementById("cap-city").value,
          territory: document.getElementById("cap-territory").value,
          contact_person: document.getElementById("cap-contact").value || null,
          email: document.getElementById("cap-email").value || null,
          phone: document.getElementById("cap-phone").value || null,
          therapeutic_area: document.getElementById("cap-area").value,
          product_interest: document.getElementById("cap-product").value,
          estimated_annual_business_potential_inr: Number(document.getElementById("cap-inr").value || 500000),
          lead_source: document.getElementById("cap-source").value,
          consent_status: document.getElementById("cap-consent").value,
          demo_requested: document.getElementById("cap-demo").checked ? 1 : 0,
          quotation_requested: document.getElementById("cap-quote").checked ? 1 : 0,
          inquiry_message: document.getElementById("cap-msg").value || null,
        }),
      });
      callbacks.toast(`Lead ${res.lead.lead_id} created! Score: ${res.lead.blended_score}/100 (${res.duplicates_flagged} potential dupes flagged)`, "success");
      openLeadDrawer(res.lead.lead_id, state, callbacks);
    } catch (err) {
      callbacks.toast(err.message, "error");
    }
  };

  const uploadForm = document.getElementById("upload-form");
  if (uploadForm) {
    uploadForm.onsubmit = async (e) => {
      e.preventDefault();
      const file = document.getElementById("upload-file").files[0];
      if (!file) return;
      const fd = new FormData();
      fd.append("file", file);
      try {
        const res = await apiFetch("/api/leads/upload", { method: "POST", body: fd });
        callbacks.toast(`Imported ${res.imported} leads (skipped ${res.skipped}).`, "success");
      } catch (err) {
        callbacks.toast(err.message, "error");
      }
    };
  }
}

export async function renderAssignmentView(state, callbacks) {
  const [repsRes, pendingRes, histRes] = await Promise.all([
    apiFetch("/api/assignment/reps"),
    apiFetch("/api/leads?assignment_status=Pending&page_size=25"),
    apiFetch("/api/assignment/history?limit=15").catch(() => ({ history: [] })),
  ]);

  return {
    html: `
      <div class="card">
        <div class="card-header">
          <div>
            <h3>Pending Assignment Queue (${pendingRes.total} leads)</h3>
            <p class="muted" style="margin:2px 0 0;">SciPy <code>linear_sum_assignment</code> optimizes global fit across territory, specialty, segment &amp; rep capacity.</p>
          </div>
          <button class="btn btn-primary" id="btn-batch-opt">⚡ Run SciPy Batch Optimizer (Top 25)</button>
        </div>
        <div id="batch-opt-result"></div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Lead</th><th>Organization</th><th>Territory</th><th>Area</th><th>Score</th><th>Completeness</th><th>Action</th></tr></thead>
            <tbody>
              ${(pendingRes.items || [])
                .map(
                  (ld) => `
                <tr class="clickable" data-open-lead="${escapeHtml(ld.lead_id)}">
                  <td><strong>${escapeHtml(ld.lead_id)}</strong></td>
                  <td>${escapeHtml(ld.organization_name)}</td>
                  <td>${escapeHtml(ld.territory || "—")}</td>
                  <td>${escapeHtml(ld.therapeutic_area || "—")}</td>
                  <td><span class="badge ${ld.priority_category === "High" ? "badge-high" : "badge-medium"}">${ld.blended_score}</span></td>
                  <td><span class="badge ${ld.completeness_status === "Complete" ? "badge-success" : "badge-warn"}">${escapeHtml(ld.completeness_status)}</span></td>
                  <td><button class="btn btn-secondary btn-sm">Match Rep</button></td>
                </tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>
      </div>

      <div class="card">
        <div class="card-header"><h3>Field Sales Representatives &amp; Capacity (${repsRes.reps.length})</h3></div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Rep</th><th>Territory / Base</th><th>Specializations</th><th>Utilization</th><th>Status</th><th>Conv. Rate</th></tr></thead>
            <tbody>
              ${repsRes.reps
                .map(
                  (r) => `
                <tr>
                  <td><strong>${escapeHtml(r.representative_name)}</strong><div class="muted">${escapeHtml(r.rep_id)}</div></td>
                  <td>${escapeHtml(r.territory)}<div class="muted">${escapeHtml(r.base_city)}</div></td>
                  <td style="font-size:12px;">${escapeHtml(r.specializations)}</td>
                  <td style="min-width:130px;">
                    <div style="font-size:12px;margin-bottom:3px;">${r.current_open_leads} / ${r.max_active_leads} (${r.utilization_pct}%)</div>
                    <div class="progress-track"><div class="progress-fill" style="width:${Math.min(100, r.utilization_pct)}%;background:${r.utilization_pct > 85 ? "#dc2626" : "#0f766e"};"></div></div>
                  </td>
                  <td>
                    <select data-rep-status="${escapeHtml(r.rep_id)}" style="padding:4px 8px;font-size:12.5px;">
                      <option ${r.availability_status === "Available" ? "selected" : ""}>Available</option>
                      <option ${r.availability_status === "Limited" ? "selected" : ""}>Limited</option>
                      <option ${r.availability_status === "Unavailable" ? "selected" : ""}>Unavailable</option>
                    </select>
                  </td>
                  <td><strong>${r.historical_conversion_rate_pct}%</strong></td>
                </tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>
      </div>

      ${
        (histRes.history || []).length
          ? `<div class="card">
              <h3>Recent Assignment &amp; Manager Override Feedback Log</h3>
              <div class="table-wrap">
                <table>
                  <thead><tr><th>Lead</th><th>Recommended</th><th>Chosen</th><th>Feedback</th><th>Reason</th><th>By</th></tr></thead>
                  <tbody>
                    ${histRes.history
                      .map(
                        (h) => `
                      <tr>
                        <td>${escapeHtml(h.lead_id)}</td>
                        <td>${escapeHtml(h.recommended_rep_id || "—")}</td>
                        <td><strong>${escapeHtml(h.chosen_rep_id)}</strong></td>
                        <td><span class="badge ${h.is_override ? "badge-warn" : "badge-success"}">${escapeHtml(h.feedback_status)}</span></td>
                        <td>${escapeHtml(h.override_reason || "—")}</td>
                        <td>${escapeHtml(h.decided_by)}</td>
                      </tr>`
                      )
                      .join("")}
                  </tbody>
                </table>
              </div>
            </div>`
          : ""
      }
    `,
    wire: () => {
      document.getElementById("btn-batch-opt").onclick = async () => {
        const res = await apiFetch("/api/assignment/batch-optimize", {
          method: "POST",
          body: JSON.stringify({ limit: 25 }),
        });
        callbacks.toast(`Batch optimizer assigned ${res.assigned_count} leads!`, "success");
        callbacks.refreshCurrentView();
      };
      document.querySelectorAll("[data-open-lead]").forEach((row) => {
        row.onclick = () => {
          state.drawerTab = "assignment";
          openLeadDrawer(row.getAttribute("data-open-lead"), state, callbacks);
        };
      });
      document.querySelectorAll("[data-rep-status]").forEach((sel) => {
        sel.onchange = async () => {
          const rid = sel.getAttribute("data-rep-status");
          await apiFetch(`/api/assignment/reps/${encodeURIComponent(rid)}`, {
            method: "PATCH",
            body: JSON.stringify({ availability_status: sel.value }),
          });
          callbacks.toast(`Updated ${rid} status to ${sel.value}.`, "success");
        };
      });
    },
  };
}

export async function renderDuplicatesView(callbacks) {
  const res = await apiFetch("/api/duplicates?status=Pending");
  return {
    html: `
      <div class="card">
        <div class="card-header">
          <div>
            <h3>Duplicate Detection &amp; Golden Record Merge (${res.total} pending pairs)</h3>
            <p class="muted" style="margin:2px 0 0;">Blocking + RapidFuzz token-sort + TF-IDF cosine embeddings prevent multiple reps from engaging the same prospect.</p>
          </div>
          <button class="btn btn-secondary" id="btn-rescan-dupes">Rescan All Leads</button>
        </div>
        ${
          res.items.length === 0
            ? `<p class="muted">No pending duplicate pairs found.</p>`
            : res.items
                .map(
                  (c) => `
              <div style="border:1px solid #cbd5e1;border-radius:10px;padding:14px;margin-bottom:12px;">
                <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:10px;">
                  <div>
                    <span class="badge badge-danger">${Math.round(c.confidence_score * 100)}% Match Confidence</span>
                    <span class="muted" style="margin-left:8px;">${escapeHtml((c.reasons || []).join(" • "))}</span>
                  </div>
                  <div style="display:flex;gap:6px;">
                    <button class="btn btn-primary btn-sm" data-dup-act="Merged" data-dup-id="${c.id}" data-dup-pri="${escapeHtml(c.lead_1?.lead_id || "")}">Merge into ${escapeHtml(c.lead_1?.lead_id || "")}</button>
                    <button class="btn btn-secondary btn-sm" data-dup-act="Keep both" data-dup-id="${c.id}">Keep Both</button>
                    <button class="btn btn-secondary btn-sm" data-dup-act="Not a duplicate" data-dup-id="${c.id}">Not Duplicate</button>
                  </div>
                </div>
                <div class="grid-2" style="margin-bottom:0;font-size:13px;">
                  ${[c.lead_1, c.lead_2]
                    .map(
                      (l) => `
                    <div style="background:#f8fafc;padding:10px;border-radius:8px;">
                      <strong>${escapeHtml(l?.lead_id)} — ${escapeHtml(l?.organization_name)}</strong>
                      <div>Contact: ${escapeHtml(l?.contact_person || "—")} • ${escapeHtml(l?.email || "—")} • ${escapeHtml(l?.phone || "—")}</div>
                      <div class="muted">${escapeHtml(l?.city || "")} • ${escapeHtml(l?.product_interest || "")} • Score ${l?.blended_score} • Rep: ${escapeHtml(l?.assigned_rep_id || "Pending")}</div>
                    </div>`
                    )
                    .join("")}
                </div>
              </div>`
                )
                .join("")
        }
      </div>
    `,
    wire: () => {
      document.getElementById("btn-rescan-dupes").onclick = async () => {
        const r = await apiFetch("/api/duplicates/scan", { method: "POST" });
        callbacks.toast(`Scanned ${r.scanned} leads; found ${r.candidates_found} duplicate candidates.`, "success");
        callbacks.refreshCurrentView();
      };
      document.querySelectorAll("[data-dup-act]").forEach((btn) => {
        btn.onclick = async () => {
          const cid = btn.getAttribute("data-dup-id");
          const action = btn.getAttribute("data-dup-act");
          const primary_lead_id = btn.getAttribute("data-dup-pri") || null;
          await apiFetch(`/api/duplicates/${cid}/resolve`, {
            method: "POST",
            body: JSON.stringify({ action, primary_lead_id }),
          });
          callbacks.toast(`Resolved duplicate #${cid} as ${action}.`, "success");
          callbacks.refreshCurrentView();
        };
      });
    },
  };
}

export function renderCopilotAndWhatIfView(state, callbacks) {
  const isManager = ["manager", "admin"].includes(state.user.role);
  const historyHtml = (state.chatHistory || [])
    .map(
      (m) => `
      <div class="chat-msg ${m.role}">
        <div>${escapeHtml(m.text)}</div>
        ${
          m.leads && m.leads.length
            ? `<div style="margin-top:8px;display:flex;flex-wrap:wrap;gap:6px;">
                ${m.leads
                  .map(
                    (ld) => `<button class="btn btn-secondary btn-sm" data-chat-lead="${escapeHtml(ld.lead_id)}">${escapeHtml(ld.lead_id)}: ${escapeHtml(ld.organization_name)} (${ld.blended_score})</button>`
                  )
                  .join("")}
              </div>`
            : ""
        }
      </div>`
    )
    .join("");

  return {
    html: `
      <div class="grid-2">
        <div class="card">
          <div class="card-header"><h3>GenAI Sales Copilot Assistant</h3><span class="badge badge-info">RBAC-Aware</span></div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px;">
            <button class="btn btn-secondary btn-sm" data-qprompt="Which high-priority leads are stalled?">Stalled High-Priority</button>
            <button class="btn btn-secondary btn-sm" data-qprompt="Show unassigned Oncology leads">Unassigned Oncology</button>
            <button class="btn btn-secondary btn-sm" data-qprompt="Which leads need DPDP consent?">Missing DPDP Consent</button>
            <button class="btn btn-secondary btn-sm" data-qprompt="Show rep workload capacity in Karnataka South">Rep Capacity</button>
          </div>
          <div class="chat-box" id="chat-box">${historyHtml || '<p class="muted">Ask me about high-priority leads, stalled deals, rep capacity, or enter a Lead ID like PHL0001.</p>'}</div>
          <form id="copilot-chat-form" style="display:flex;gap:8px;">
            <input class="input" id="copilot-input" placeholder="Ask PharmaLead AI..." required />
            <button class="btn btn-primary" type="submit">Ask</button>
          </form>
        </div>

        ${
          isManager
            ? `<div class="card">
                <div class="card-header"><h3>What-If Scoring &amp; Pipeline Simulator</h3><span class="badge badge-warn">Non-Mutating</span></div>
                <p class="muted" style="margin-top:0;">Simulate threshold &amp; weight changes before updating live CRM scoring policy.</p>
                <div class="form-grid">
                  <div class="field"><label>High Priority Threshold: <span id="lbl-high">75</span></label><input type="range" id="sim-high" min="55" max="90" value="75" /></div>
                  <div class="field"><label>Medium Priority Threshold: <span id="lbl-med">50</span></label><input type="range" id="sim-med" min="30" max="70" value="50" /></div>
                  <div class="field"><label>Purchase Intent Max Pts: <span id="lbl-pi">15</span></label><input type="range" id="sim-pi" min="5" max="30" value="15" /></div>
                  <div class="field"><label>Business Potential Max Pts: <span id="lbl-bp">20</span></label><input type="range" id="sim-bp" min="5" max="35" value="20" /></div>
                </div>
                <button class="btn btn-accent" id="btn-run-whatif">Simulate Policy Impact</button>
                <div id="whatif-output" style="margin-top:12px;"></div>
              </div>`
            : `<div class="card"><h3>Territory Sales Playbook</h3><p class="muted">Use the Copilot on the left to inspect your assigned leads, prepare clinical meeting briefs, and verify DPDP/UCPMP compliance before outreach.</p></div>`
        }
      </div>
    `,
    wire: () => {
      const sendQuery = async (q) => {
        state.chatHistory = state.chatHistory || [];
        state.chatHistory.push({ role: "user", text: q });
        const res = await apiFetch("/api/copilot/ask", {
          method: "POST",
          body: JSON.stringify({ query: q }),
        });
        state.chatHistory.push({ role: "bot", text: res.answer, leads: res.matched_leads });
        callbacks.refreshCurrentView();
      };

      document.querySelectorAll("[data-qprompt]").forEach((b) => {
        b.onclick = () => sendQuery(b.getAttribute("data-qprompt"));
      });
      document.querySelectorAll("[data-chat-lead]").forEach((b) => {
        b.onclick = () => openLeadDrawer(b.getAttribute("data-chat-lead"), state, callbacks);
      });
      document.getElementById("copilot-chat-form").onsubmit = (e) => {
        e.preventDefault();
        sendQuery(document.getElementById("copilot-input").value);
      };

      const runBtn = document.getElementById("btn-run-whatif");
      if (runBtn) {
        ["high", "med", "pi", "bp"].forEach((k) => {
          const inp = document.getElementById(`sim-${k}`);
          inp.oninput = () => (document.getElementById(`lbl-${k}`).textContent = inp.value);
        });
        runBtn.onclick = async () => {
          const res = await apiFetch("/api/analytics/what-if", {
            method: "POST",
            body: JSON.stringify({
              scoring_weights: {
                purchase_intent_max: Number(document.getElementById("sim-pi").value),
                business_potential_max: Number(document.getElementById("sim-bp").value),
                priority_thresholds: {
                  high: Number(document.getElementById("sim-high").value),
                  medium: Number(document.getElementById("sim-med").value),
                },
              },
            }),
          });
          document.getElementById("whatif-output").innerHTML = `
            <div style="padding:12px;background:#f8fafc;border:1px solid #cbd5e1;border-radius:8px;font-size:13px;">
              <strong>Simulated ${res.total_simulated} leads:</strong><br/>
              High Priority: ${res.before_priority_counts.High} → <strong>${res.after_priority_counts.High}</strong> |
              Medium: ${res.before_priority_counts.Medium} → <strong>${res.after_priority_counts.Medium}</strong><br/>
              Expected Pipeline: ${formatINR(res.before_expected_pipeline_inr)} → <strong>${formatINR(res.after_expected_pipeline_inr)}</strong>
            </div>
          `;
        };
      }
    },
  };
}

export async function renderComplianceView(state, callbacks) {
  const isPrivileged = ["manager", "admin", "compliance"].includes(state.user.role);
  const [comp, audit] = await Promise.all([
    apiFetch("/api/compliance/summary"),
    isPrivileged ? apiFetch("/api/compliance/audit-logs?limit=25") : Promise.resolve({ logs: [] }),
  ]);

  return {
    html: `
      <div class="kpi-grid">
        <div class="kpi-card"><div class="kpi-label">DPDP Consent: Yes</div><div class="kpi-val">${comp.consent_counts.Yes || 0}</div></div>
        <div class="kpi-card"><div class="kpi-label">Consent: Unknown</div><div class="kpi-val">${comp.consent_counts.Unknown || 0}</div></div>
        <div class="kpi-card"><div class="kpi-label">Opted Out (No)</div><div class="kpi-val">${comp.consent_counts.No || 0}</div></div>
        <div class="kpi-card"><div class="kpi-label">DPDP Erased Records</div><div class="kpi-val">${comp.erased_count || 0}</div></div>
      </div>

      <div class="grid-2">
        <div class="card">
          <h3>UCPMP 2024 &amp; DPDP Act 2023 Guardrail Tester</h3>
          <div class="form-grid">
            <div class="field"><label>Lead ID</label><input class="input" id="comp-lead-id" value="PHL0001" /></div>
            <div class="field"><label>Channel</label><select id="comp-channel"><option>Email</option><option>WhatsApp</option></select></div>
          </div>
          <div class="field">
            <label>Draft Message to Test</label>
            <textarea id="comp-draft" rows="4">Dear Doctor, our therapy offers a 100% cure with zero side effects and we can offer a sponsored vacation to our symposium.</textarea>
          </div>
          <button class="btn btn-primary" id="btn-test-guardrail">Run Pre-Send Compliance Scan</button>
          <div id="comp-test-out" style="margin-top:10px;"></div>
        </div>

        <div class="card">
          <h3>Enforced Regulatory Controls</h3>
          ${(comp.principles || [])
            .map(
              (p) => `
            <div style="margin-bottom:10px;padding:10px;background:#f8fafc;border-radius:8px;font-size:13px;">
              <strong>${escapeHtml(p.principle)}</strong>
              <div class="muted" style="margin-top:2px;">${escapeHtml(p.enforcement)}</div>
            </div>`
            )
            .join("")}
          ${
            isPrivileged
              ? `<div style="margin-top:12px;display:flex;gap:8px;align-items:center;">
                  <input class="input" id="erase-lead-id" placeholder="Lead ID for DPDP Erasure (e.g. PHL0010)" />
                  <button class="btn btn-danger btn-sm" id="btn-erase-lead">Execute Erasure</button>
                </div>`
              : ""
          }
        </div>
      </div>

      <div class="card">
        <h3>Recent Compliance Guardrail Checks</h3>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Lead</th><th>By</th><th>Channel</th><th>Consent</th><th>Verdict</th><th>Preview</th></tr></thead>
            <tbody>
              ${(comp.recent_checks || [])
                .map(
                  (c) => `
                <tr>
                  <td>${escapeHtml(c.lead_id)}</td>
                  <td>${escapeHtml(c.checked_by)}</td>
                  <td>${escapeHtml(c.channel)}</td>
                  <td>${escapeHtml(c.consent_status)}</td>
                  <td><span class="badge ${c.verdict === "Approved" ? "badge-success" : c.verdict === "Needs Edit" ? "badge-warn" : "badge-danger"}">${escapeHtml(c.verdict)}</span></td>
                  <td style="font-size:12px;">${escapeHtml(c.draft_preview)}</td>
                </tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>
      </div>

      ${
        isPrivileged
          ? `<div class="card">
              <h3>Immutable System Audit Trail</h3>
              <div class="table-wrap">
                <table>
                  <thead><tr><th>Time</th><th>Actor</th><th>Role</th><th>Action</th><th>Entity</th></tr></thead>
                  <tbody>
                    ${(audit.logs || [])
                      .map(
                        (a) => `
                      <tr>
                        <td class="muted">${escapeHtml((a.created_at || "").slice(0, 19).replace("T", " "))}</td>
                        <td>${escapeHtml(a.actor_username)}</td>
                        <td>${escapeHtml(a.actor_role)}</td>
                        <td><strong>${escapeHtml(a.action)}</strong></td>
                        <td>${escapeHtml(a.entity_type)}:${escapeHtml(a.entity_id || "")}</td>
                      </tr>`
                      )
                      .join("")}
                  </tbody>
                </table>
              </div>
            </div>`
          : ""
      }
    `,
    wire: () => {
      document.getElementById("btn-test-guardrail").onclick = async () => {
        try {
          const res = await apiFetch("/api/compliance/check-draft", {
            method: "POST",
            body: JSON.stringify({
              lead_id: document.getElementById("comp-lead-id").value.trim(),
              channel: document.getElementById("comp-channel").value,
              draft_text: document.getElementById("comp-draft").value,
            }),
          });
          document.getElementById("comp-test-out").innerHTML = `
            <div style="padding:10px;border:1px solid #cbd5e1;border-radius:8px;font-size:13px;">
              <strong>Verdict:</strong> <span class="badge ${res.verdict === "Approved" ? "badge-success" : res.verdict === "Needs Edit" ? "badge-warn" : "badge-danger"}">${escapeHtml(res.verdict)}</span>
              ${(res.flags || []).map((f) => `<div style="margin-top:6px;color:#b91c1c;">• [${escapeHtml(f.clause)}] ${escapeHtml(f.message)}</div>`).join("")}
            </div>
          `;
        } catch (err) {
          callbacks.toast(err.message, "error");
        }
      };

      const eraseBtn = document.getElementById("btn-erase-lead");
      if (eraseBtn) {
        eraseBtn.onclick = async () => {
          const lid = document.getElementById("erase-lead-id").value.trim();
          if (!lid || !window.confirm(`Permanently erase PII for ${lid} under DPDP Act 2023?`)) return;
          try {
            await apiFetch(`/api/compliance/leads/${encodeURIComponent(lid)}/erasure`, { method: "POST" });
            callbacks.toast(`DPDP Right to Erasure completed for ${lid}.`, "success");
            callbacks.refreshCurrentView();
          } catch (err) {
            callbacks.toast(err.message, "error");
          }
        };
      }
    },
  };
}

export async function renderSettingsView(callbacks) {
  const res = await apiFetch("/api/settings");
  const sw = res.settings.scoring_weights;
  return {
    html: `
      <div class="card">
        <div class="card-header">
          <h3>Configurable Scoring Rules &amp; ML Model Retraining</h3>
          <button class="btn btn-accent" id="btn-retrain-ml">Retrain ML Model &amp; Rescore All Leads</button>
        </div>
        <div class="form-grid">
          <div class="field"><label>High Priority Threshold (0-100)</label><input class="input" id="set-high" type="number" value="${sw.priority_thresholds.high}" /></div>
          <div class="field"><label>Medium Priority Threshold (0-100)</label><input class="input" id="set-med" type="number" value="${sw.priority_thresholds.medium}" /></div>
          <div class="field"><label>Organization Type Max Points</label><input class="input" id="set-org" type="number" value="${sw.organization_type_max}" /></div>
          <div class="field"><label>Business Potential Max Points</label><input class="input" id="set-bp" type="number" value="${sw.business_potential_max}" /></div>
          <div class="field"><label>Purchase Intent Max Points</label><input class="input" id="set-pi" type="number" value="${sw.purchase_intent_max}" /></div>
          <div class="field"><label>Engagement Max Points</label><input class="input" id="set-eng" type="number" value="${sw.engagement_max}" /></div>
        </div>
        <button class="btn btn-primary" id="btn-save-weights">Save Rules &amp; Rescore Pipeline</button>
      </div>
    `,
    wire: () => {
      document.getElementById("btn-save-weights").onclick = async () => {
        const updated = {
          ...sw,
          organization_type_max: Number(document.getElementById("set-org").value),
          business_potential_max: Number(document.getElementById("set-bp").value),
          purchase_intent_max: Number(document.getElementById("set-pi").value),
          engagement_max: Number(document.getElementById("set-eng").value),
          priority_thresholds: {
            high: Number(document.getElementById("set-high").value),
            medium: Number(document.getElementById("set-med").value),
          },
        };
        await apiFetch("/api/settings/scoring_weights", {
          method: "PUT",
          body: JSON.stringify({ value: updated }),
        });
        callbacks.toast("Scoring rules saved & all leads rescored.", "success");
      };
      document.getElementById("btn-retrain-ml").onclick = async () => {
        const r = await apiFetch("/api/settings/rescore", { method: "POST" });
        callbacks.toast(`Retrained ML model on ${r.model.trained_samples} samples & rescored ${r.rescored} leads.`, "success");
      };
    },
  };
}
