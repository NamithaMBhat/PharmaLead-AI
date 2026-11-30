/**
 * Lightweight zero-dependency SVG chart renderers for PharmaLead AI analytics.
 */

import { escapeHtml, formatINR } from "./api.js";

export function renderHorizontalBarList(items, labelKey, valueKey, maxVal = null, color = "#0f766e", valueFormatter = (v) => v) {
  if (!items || !items.length) {
    return `<p class="muted">No data available.</p>`;
  }
  const peak = maxVal || Math.max(...items.map((x) => Number(x[valueKey] || 0)), 1);
  return items
    .map((item) => {
      const val = Number(item[valueKey] || 0);
      const pct = Math.min(100, Math.round((val / peak) * 100));
      return `
        <div style="margin-bottom:10px;">
          <div style="display:flex;justify-content:space-between;font-size:12.5px;margin-bottom:4px;">
            <span><strong>${escapeHtml(item[labelKey])}</strong></span>
            <span>${escapeHtml(valueFormatter(val, item))}</span>
          </div>
          <div class="progress-track">
            <div class="progress-fill" style="width:${pct}%;background:${color};"></div>
          </div>
        </div>
      `;
    })
    .join("");
}

export function renderPriorityDonut(dist) {
  const high = Number(dist?.High || 0);
  const med = Number(dist?.Medium || 0);
  const low = Number(dist?.Low || 0);
  const total = Math.max(1, high + med + low);

  const r = 52;
  const c = 2 * Math.PI * r;
  const hLen = (high / total) * c;
  const mLen = (med / total) * c;
  const lLen = (low / total) * c;

  return `
    <div style="display:flex;align-items:center;gap:22px;flex-wrap:wrap;">
      <svg width="140" height="140" viewBox="0 0 140 140">
        <circle cx="70" cy="70" r="${r}" fill="none" stroke="#e2e8f0" stroke-width="18"></circle>
        <circle cx="70" cy="70" r="${r}" fill="none" stroke="#dc2626" stroke-width="18"
          stroke-dasharray="${hLen} ${c}" stroke-dashoffset="0" transform="rotate(-90 70 70)"></circle>
        <circle cx="70" cy="70" r="${r}" fill="none" stroke="#d97706" stroke-width="18"
          stroke-dasharray="${mLen} ${c}" stroke-dashoffset="${-hLen}" transform="rotate(-90 70 70)"></circle>
        <circle cx="70" cy="70" r="${r}" fill="none" stroke="#64748b" stroke-width="18"
          stroke-dasharray="${lLen} ${c}" stroke-dashoffset="${-(hLen + mLen)}" transform="rotate(-90 70 70)"></circle>
        <text x="70" y="67" text-anchor="middle" font-size="20" font-weight="700" fill="#0f172a">${high + med + low}</text>
        <text x="70" y="85" text-anchor="middle" font-size="11" fill="#64748b">Active Leads</text>
      </svg>
      <div style="font-size:13px;display:flex;flex-direction:column;gap:8px;">
        <div><span class="badge badge-high">P1 High</span> <strong>${high}</strong> (${Math.round((high / total) * 100)}%)</div>
        <div><span class="badge badge-medium">P2 Medium</span> <strong>${med}</strong> (${Math.round((med / total) * 100)}%)</div>
        <div><span class="badge badge-low">P3 Low</span> <strong>${low}</strong> (${Math.round((low / total) * 100)}%)</div>
      </div>
    </div>
  `;
}

export function renderTerritoryBars(territories) {
  const rows = (territories || []).map((t) => ({
    label: `${t.territory} (${t.leads} leads • ${t.stalled} stalled)`,
    val: t.pipeline_inr,
    extra: t,
  }));
  return renderHorizontalBarList(rows, "label", "val", null, "#0284c7", (v) => formatINR(v));
}
