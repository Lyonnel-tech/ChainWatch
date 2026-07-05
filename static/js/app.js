const TARGET_OTD = 90;
const AUTO_REFRESH_MS = 30000;

const SECTION_METADATA = {
    overview:   { title: "Dashboard overview",     subtitle: "Operational snapshot, supplier health, and risk signals." },
    suppliers:  { title: "Suppliers",              subtitle: "Manage the supplier roster, add new suppliers, and export the current list." },
    simulation: { title: "Disruption Simulator",   subtitle: "Model supply chain delays to estimate operational impact." },
    insights:   { title: "Operational insights",   subtitle: "A compact summary of the most important signals right now." },
};

const DEFAULT_DASHBOARD_DATA = {
    kpis: { total_orders: 0, avg_otd: 0, stockouts: 0, avg_risk: 0 },
    trend: [],
    suppliers: [],
    supplier_summary: { total_suppliers: 0, high_risk_suppliers: 0, avg_supplier_otd: 0, countries_covered: 0 },
    alerts: [],
    ai: {
        headline: "AI copilot",
        summary: "No AI summary available.",
        answer: "Ask a question to get an AI response.",
        confidence: 0,
        recommendations: [],
        watchlist: [],
        signals: { trend_direction: "UNKNOWN", trend_delta: 0, avg_risk: 0, stockouts: 0 },
    },
    last_updated: null,
};

let chartInstance = null;
let simulationChartInstance = null;
let supplierCache = [];
let activeSupplierQuery = "";
let dashboardData = parseDashboardData();

document.addEventListener("DOMContentLoaded", () => {
    initializeNavigation();
    initializeModuleActions();
    initializeAIActions();
    initializeSupplierSearch();
    initializeSupplierForm();
    initializeSimulation();
    initializeChart();
    initializeSimulationChart();

    renderDashboard(dashboardData);
    loadDashboardData();

    window.setInterval(loadDashboardData, AUTO_REFRESH_MS);
});

function cloneDefaultDashboardData() {
    return {
        kpis: { ...DEFAULT_DASHBOARD_DATA.kpis },
        trend: [...DEFAULT_DASHBOARD_DATA.trend],
        suppliers: [...DEFAULT_DASHBOARD_DATA.suppliers],
        supplier_summary: { ...DEFAULT_DASHBOARD_DATA.supplier_summary },
        alerts: [...DEFAULT_DASHBOARD_DATA.alerts],
        ai: {
            ...DEFAULT_DASHBOARD_DATA.ai,
            signals: { ...DEFAULT_DASHBOARD_DATA.ai.signals },
            recommendations: [...DEFAULT_DASHBOARD_DATA.ai.recommendations],
            watchlist: [...DEFAULT_DASHBOARD_DATA.ai.watchlist],
        },
        last_updated: DEFAULT_DASHBOARD_DATA.last_updated,
    };
}

function parseDashboardData() {
    const dataNode = document.getElementById("dashboard-data");
    if (!dataNode) return cloneDefaultDashboardData();
    try {
        const parsed = JSON.parse(dataNode.textContent || "{}");
        return normalizeDashboardData(parsed);
    } catch (error) {
        console.error("Failed to parse dashboard data:", error);
        return cloneDefaultDashboardData();
    }
}

function normalizeDashboardData(payload) {
    const source = payload || {};
    const aiSource = source.ai || {};
    return {
        kpis: { ...DEFAULT_DASHBOARD_DATA.kpis, ...(source.kpis || {}) },
        trend: Array.isArray(source.trend) ? source.trend : [],
        suppliers: Array.isArray(source.suppliers) ? source.suppliers : [],
        supplier_summary: { ...DEFAULT_DASHBOARD_DATA.supplier_summary, ...(source.supplier_summary || {}) },
        alerts: Array.isArray(source.alerts) ? source.alerts : [],
        ai: {
            ...DEFAULT_DASHBOARD_DATA.ai,
            ...aiSource,
            signals: { ...DEFAULT_DASHBOARD_DATA.ai.signals, ...(aiSource.signals || {}) },
            recommendations: Array.isArray(aiSource.recommendations) ? aiSource.recommendations : [],
            watchlist: Array.isArray(aiSource.watchlist) ? aiSource.watchlist : [],
        },
        last_updated: source.last_updated || null,
    };
}

function renderDashboard(payload) {
    dashboardData = normalizeDashboardData(payload);
    supplierCache = Array.isArray(dashboardData.suppliers) ? dashboardData.suppliers : [];

    renderKpis(dashboardData.kpis);
    renderSupplierSummary(dashboardData.supplier_summary);
    renderAlerts(dashboardData.alerts);
    renderAIInsights(dashboardData.ai);
    renderSupplierTable(filterSuppliers(activeSupplierQuery));
    updateChart(dashboardData.trend);
    updateLastUpdated(dashboardData.last_updated);
}

function initializeNavigation() {
    const sidebarItems = document.querySelectorAll(".nav-list li[data-section]");

    sidebarItems.forEach((item) => {
        item.addEventListener("click", () => {
            const sectionId = item.dataset.section;
            showSection(sectionId);
            updatePageHeader(sectionId);
            sidebarItems.forEach((navItem) => navItem.classList.remove("active"));
            item.classList.add("active");
        });
    });

    updatePageHeader("overview");
}

function updatePageHeader(sectionId) {
    const metadata = SECTION_METADATA[sectionId] || SECTION_METADATA.overview;
    const titleEl = document.getElementById("pageTitle");
    const subtitleEl = document.getElementById("pageSubtitle");
    if (titleEl) titleEl.textContent = metadata.title;
    if (subtitleEl) subtitleEl.textContent = metadata.subtitle;
}

function showSection(sectionId) {
    document.querySelectorAll(".section").forEach((section) => section.classList.remove("active"));
    const active = document.getElementById(sectionId);
    if (active) active.classList.add("active");
}

function initializeModuleActions() {
    const refreshBtn = document.getElementById("refreshBtn");
    if (refreshBtn) refreshBtn.addEventListener("click", () => loadDashboardData());

    document.querySelectorAll(".js-export-suppliers").forEach((btn) => {
        btn.addEventListener("click", exportSuppliersCsv);
    });
}

function initializeAIActions() {
    document.querySelectorAll(".js-ai-refresh").forEach((btn) => {
        btn.addEventListener("click", () => requestAIInsights());
    });

    document.querySelectorAll(".js-ai-question").forEach((btn) => {
        btn.addEventListener("click", () => {
            const question = btn.getAttribute("data-question") || "";
            const input = document.getElementById("aiQuestionInput");
            if (input) input.value = question;
            requestAIInsights(question);
        });
    });

    const form = document.getElementById("aiQuestionForm");
    if (form) {
        form.addEventListener("submit", (e) => {
            e.preventDefault();
            const input = document.getElementById("aiQuestionInput");
            requestAIInsights(input ? input.value.trim() : "");
        });
    }
}

function initializeChart() {
    const canvas = document.getElementById("chart");
    if (!canvas || typeof Chart === "undefined") return;

    const values = dashboardData.trend.length ? dashboardData.trend : [0];
    const labels = values.map((_, i) => `Wk ${i + 1}`);

    chartInstance = new Chart(canvas, {
        type: "line",
        data: {
            labels,
            datasets: [
                {
                    label: "OTD %",
                    data: values,
                    borderColor: "#3b82f6",
                    backgroundColor: "rgba(59,130,246,0.15)",
                    tension: 0.35,
                    fill: true,
                    pointRadius: 3,
                    pointBackgroundColor: "#3b82f6",
                },
                {
                    label: "Target 90%",
                    data: new Array(values.length).fill(TARGET_OTD),
                    borderColor: "#f59e0b",
                    borderDash: [6, 6],
                    pointRadius: 0,
                    borderWidth: 2,
                },
            ],
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: { labels: { color: "#cbd5e1" } },
                tooltip: { backgroundColor: "#0f172a", titleColor: "#fff", bodyColor: "#e2e8f0", borderColor: "#334155", borderWidth: 1 },
            },
            scales: {
                x: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(148,163,184,0.08)" } },
                y: { suggestedMin: 0, suggestedMax: 100, ticks: { color: "#94a3b8" }, grid: { color: "rgba(148,163,184,0.08)" } },
            },
        },
    });
}

function initializeSimulationChart() {
    const canvas = document.getElementById("simulationChart");
    if (!canvas || typeof Chart === "undefined") return;

    const initial = getSimulationChartData({ delay: 50, duration: 30, otd_impact: 20, stock_risk: 1.5, cost_impact: 1200, risk_score: 40 });

    simulationChartInstance = new Chart(canvas, {
        type: "bar",
        data: {
            labels: initial.labels,
            datasets: [{
                label: "Impact score",
                data: initial.values,
                backgroundColor: ["#60a5fa","#34d399","#fbbf24","#fb7185","#c084fc"],
                borderColor:     ["#60a5fa","#34d399","#fbbf24","#fb7185","#c084fc"],
                borderWidth: 1,
                borderRadius: 10,
            }],
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: { labels: { color: "#cbd5e1" } },
                tooltip: { backgroundColor: "#0f172a", titleColor: "#fff", bodyColor: "#e2e8f0", borderColor: "#334155", borderWidth: 1 },
            },
            scales: {
                x: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(148,163,184,0.08)" } },
                y: { beginAtZero: true, suggestedMax: 100, ticks: { color: "#94a3b8" }, grid: { color: "rgba(148,163,184,0.08)" } },
            },
        },
    });
}

function getSimulationChartData(payload) {
    const delay     = clampNumber(Number(payload.delay || 0), 0, 100);
    const duration  = clampNumber(Number(payload.duration || 0), 1, 90);
    const otdImpact = clampNumber(Number(payload.otd_impact || 0) * 2.5, 0, 100);
    const stockRisk = clampNumber(Number(payload.stock_risk || 0) * 11.1, 0, 100);
    const costImpact= clampNumber(Number(payload.cost_impact || 0) / 75, 0, 100);
    return {
        labels: ["Delay","Duration","OTD loss","Stock risk","Cost pressure"],
        values: [Math.round(delay), Math.round((duration/90)*100), Number(otdImpact.toFixed(1)), Number(stockRisk.toFixed(1)), Number(costImpact.toFixed(1))],
    };
}

function clampNumber(value, min, max) {
    return Math.min(max, Math.max(min, value));
}

function updateSimulationChart(payload) {
    if (!simulationChartInstance) return;
    const d = getSimulationChartData(payload || {});
    simulationChartInstance.data.labels = d.labels;
    simulationChartInstance.data.datasets[0].data = d.values;
    simulationChartInstance.update();
}

// ── FIX: single updateChart function (original had a duplicate that crashed JS) ──
function updateChart(trendValues) {
    if (!chartInstance) return;
    const values = Array.isArray(trendValues) && trendValues.length ? trendValues : [0];
    chartInstance.data.labels = values.map((_, i) => `Wk ${i + 1}`);
    chartInstance.data.datasets[0].data = values;
    chartInstance.data.datasets[1].data = new Array(values.length).fill(TARGET_OTD);
    chartInstance.update();
}

function renderKpis(kpis) {
    setTextContent("totalOrders", Number(kpis.total_orders || 0));
    setTextContent("avgOtd",      `${Number(kpis.avg_otd || 0).toFixed(1)}%`);
    setTextContent("stockouts",   Number(kpis.stockouts || 0));
    setTextContent("avgRisk",     `${Number(kpis.avg_risk || 0).toFixed(1)}/100`);
}

function renderSupplierSummary(summary) {
    setTextContent("supplierCount",     Number(summary.total_suppliers || 0));
    setTextContent("highRiskSuppliers", Number(summary.high_risk_suppliers || 0));
    setTextContent("avgSupplierOtd",    `${Number(summary.avg_supplier_otd || 0).toFixed(1)}%`);
    setTextContent("countryCount",      Number(summary.countries_covered || 0));
    setTextContent("insightSupplierCount", Number(summary.total_suppliers || 0));
    setTextContent("insightHighRisk",      Number(summary.high_risk_suppliers || 0));
    setTextContent("insightAvgOtd",        `${Number(summary.avg_supplier_otd || 0).toFixed(1)}%`);
    setTextContent("insightCountries",     Number(summary.countries_covered || 0));
}

function renderAlerts(alerts) {
    const feed = document.getElementById("alertFeed");
    const list = document.getElementById("insightAlertList");
    if (feed) feed.innerHTML = renderAlertCards(alerts);
    if (list) list.innerHTML = renderInsightAlerts(alerts);
}

function renderAIInsights(ai) {
    const payload = ai || {};
    const watchlist      = Array.isArray(payload.watchlist)      ? payload.watchlist      : [];
    const recommendations= Array.isArray(payload.recommendations) ? payload.recommendations : [];
    const signals        = payload.signals || {};

    setTextContent("aiHeadline",        payload.headline || "AI copilot");
    setTextContent("aiSummary",         payload.summary  || "No AI summary available.");
    setTextContent("aiAnswer",          payload.answer   || "Ask a question to get an AI response.");
    setTextContent("aiConfidence",      `${Number(payload.confidence || 0)}%`);
    setTextContent("aiTrendDirection",  String(signals.trend_direction || "UNKNOWN").toUpperCase());
    setTextContent("aiWatchlistCount",  watchlist.length);

    const watchlistEl = document.getElementById("aiWatchlist");
    if (watchlistEl) watchlistEl.innerHTML = renderWatchlistItems(watchlist);

    const recsEl = document.getElementById("aiRecommendations");
    if (recsEl) recsEl.innerHTML = renderRecommendationPills(recommendations);

    const responseEl = document.getElementById("aiResponse");
    if (responseEl) responseEl.textContent = payload.answer || "Ask a question to get an AI response.";
}

function renderAlertCards(alerts) {
    const items = Array.isArray(alerts) ? alerts : [];
    if (!items.length) return `<article class="alert-card alert-info"><div class="alert-meta"><span>status</span><span>info</span></div><h4>No active alerts</h4><p>No major risks right now.</p></article>`;
    return items.map((a) => {
        const sev = String(a.severity || "info").toLowerCase();
        return `<article class="alert-card alert-${escapeHtml(sev)}"><div class="alert-meta"><span>${escapeHtml(a.category||"general")}</span><span>${escapeHtml(sev)}</span></div><h4>${escapeHtml(a.title)}</h4><p>${escapeHtml(a.message)}</p></article>`;
    }).join("");
}

function renderInsightAlerts(alerts) {
    const items = Array.isArray(alerts) ? alerts : [];
    if (!items.length) return `<div class="insight-alert-item alert-info"><strong>All clear</strong><span>No active risk alerts.</span></div>`;
    return items.map((a) => {
        const sev = String(a.severity || "info").toLowerCase();
        return `<div class="insight-alert-item alert-${escapeHtml(sev)}"><strong>${escapeHtml(a.title)}</strong><span>${escapeHtml(a.message)}</span></div>`;
    }).join("");
}

function renderWatchlistItems(watchlist) {
    const items = Array.isArray(watchlist) ? watchlist : [];
    if (!items.length) return `<article class="watchlist-item watchlist-empty"><strong>No watchlist items</strong><p>Load suppliers to generate AI priorities.</p></article>`;
    return items.map((s) => {
        const rl = String(s.risk_level || "LOW").toUpperCase();
        return `<article class="watchlist-item"><div class="watchlist-header"><strong>${escapeHtml(s.name)}</strong><span class="status-badge ${getRiskClass(rl)}">${escapeHtml(rl)}</span></div><p>${escapeHtml(s.country)} · ${escapeHtml(Number(s.otd||0).toFixed(1))}% OTD</p><span>${escapeHtml(s.reason)}</span></article>`;
    }).join("");
}

function renderRecommendationPills(recommendations) {
    const items = Array.isArray(recommendations) ? recommendations : [];
    if (!items.length) return `<div class="recommendation-pill" style="padding:8px 14px;border-radius:999px;background:rgba(59,130,246,0.12);border:1px solid rgba(96,165,250,0.2);color:#bfdbfe;font-size:0.88rem">No AI recommendations yet.</div>`;
    return items.map((r) => `<div class="recommendation-pill" style="padding:8px 14px;border-radius:999px;background:rgba(59,130,246,0.12);border:1px solid rgba(96,165,250,0.2);color:#bfdbfe;font-size:0.88rem">${escapeHtml(r)}</div>`).join("");
}

function updateLastUpdated(value) {
    const formatted = formatTimestamp(value);
    setTextContent("lastUpdated",    formatted || "Updated just now");
    setTextContent("dashboardStamp", formatted || "Updated just now");
}

function formatTimestamp(value) {
    if (!value) return null;
    const d = new Date(value);
    if (isNaN(d.getTime())) return String(value);
    return new Intl.DateTimeFormat("en-US", { month:"short", day:"numeric", year:"numeric", hour:"numeric", minute:"2-digit" }).format(d);
}

async function loadDashboardData() {
    const btn = document.getElementById("refreshBtn");
    setButtonBusy(btn, true, "Refreshing...");
    try {
        const res = await fetch("/api/dashboard", { headers: { Accept: "application/json" } });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const payload = await res.json();
        if (!payload.ok) throw new Error(payload.error || "API error");
        renderDashboard(payload);
    } catch (err) {
        console.error("Unable to load dashboard data:", err);
    } finally {
        setButtonBusy(btn, false, "Refresh data");
    }
}

async function requestAIInsights(question = "") {
    const btns = document.querySelectorAll(".js-ai-refresh");
    const responseEl = document.getElementById("aiResponse");
    btns.forEach((b) => { b.disabled = true; b.textContent = "Thinking..."; });
    if (responseEl) responseEl.textContent = "Thinking...";
    try {
        const res = await fetch("/api/ai/insights", {
            method: "POST",
            headers: { "Content-Type": "application/json", Accept: "application/json" },
            body: JSON.stringify({ question }),
        });
        const payload = await res.json();
        if (!res.ok || !payload.ok) throw new Error(payload.error || "AI error");
        renderAIInsights(payload.ai);
    } catch (err) {
        console.error("AI insights error:", err);
        if (responseEl) responseEl.textContent = "AI insights are temporarily unavailable.";
    } finally {
        btns.forEach((b) => { b.disabled = false; b.textContent = "Refresh AI brief"; });
    }
}

function setButtonBusy(btn, busy, label) {
    if (!btn) return;
    btn.disabled = busy;
    btn.textContent = label;
}

function initializeSupplierSearch() {
    const input = document.getElementById("search");
    if (!input) return;
    input.addEventListener("input", () => {
        activeSupplierQuery = input.value.trim().toLowerCase();
        renderSupplierTable(filterSuppliers(activeSupplierQuery));
    });
}

function filterSuppliers(query) {
    if (!query) return supplierCache;
    return supplierCache.filter((s) => {
        return String(s.name||"").toLowerCase().includes(query) ||
               String(s.country||"").toLowerCase().includes(query) ||
               String(s.risk_level||"").toLowerCase().includes(query);
    });
}

function initializeSupplierForm() {
    const form = document.getElementById("supplierForm");
    if (!form) return;
    form.addEventListener("submit", (e) => { e.preventDefault(); addSupplier(); });
}

async function addSupplier() {
    const nameEl    = document.getElementById("supplierName");
    const countryEl = document.getElementById("supplierCountry");
    const otdEl     = document.getElementById("supplierOtd");
    const riskEl    = document.getElementById("supplierRisk");
    const msgEl     = document.getElementById("supplierFormMessage");
    if (!nameEl || !countryEl || !otdEl || !riskEl || !msgEl) return;

    msgEl.textContent = "Saving supplier...";
    msgEl.className   = "form-message is-info";

    try {
        const res = await fetch("/api/suppliers", {
            method: "POST",
            headers: { "Content-Type": "application/json", Accept: "application/json" },
            body: JSON.stringify({ name: nameEl.value.trim(), country: countryEl.value.trim(), otd: Number(otdEl.value), risk_level: riskEl.value }),
        });
        const result = await res.json();
        if (!res.ok || !result.ok) {
            const errors = result.errors ? Object.values(result.errors).join(" ") : result.error || "Unable to add supplier.";
            throw new Error(errors);
        }
        msgEl.textContent = "Supplier added successfully.";
        msgEl.className   = "form-message is-success";
        nameEl.value = ""; countryEl.value = ""; otdEl.value = "100"; riskEl.value = "LOW";
        await loadDashboardData();
    } catch (err) {
        msgEl.textContent = err.message || "Unable to add supplier.";
        msgEl.className   = "form-message is-error";
    }
}

async function deleteSupplier(id) {
    if (!id || !window.confirm("Delete this supplier?")) return;
    try {
        const res = await fetch(`/api/suppliers/${id}`, { method: "DELETE", headers: { Accept: "application/json" } });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        await loadDashboardData();
    } catch (err) {
        console.error("Delete failed:", err);
    }
}

function renderSupplierTable(suppliers) {
    const tbody = document.getElementById("supplierTable");
    if (!tbody) return;
    if (!suppliers.length) {
        tbody.innerHTML = `<tr><td colspan="5">No suppliers found.</td></tr>`;
        return;
    }
    tbody.innerHTML = suppliers.map((s) => {
        const rl = String(s.risk_level || "LOW").toUpperCase();
        return `<tr>
            <td>${escapeHtml(s.name)}</td>
            <td>${escapeHtml(s.country)}</td>
            <td>${Number(s.otd||0).toFixed(1)}%</td>
            <td><span class="status-badge ${getRiskClass(rl)}">${escapeHtml(rl)}</span></td>
            <td class="table-actions"><button class="table-action" type="button" data-delete-supplier="${s.id}">Delete</button></td>
        </tr>`;
    }).join("");

    tbody.querySelectorAll("[data-delete-supplier]").forEach((btn) => {
        btn.addEventListener("click", () => deleteSupplier(Number(btn.getAttribute("data-delete-supplier"))));
    });
}

function getRiskClass(rl) {
    if (rl === "HIGH")   return "risk-high";
    if (rl === "MEDIUM") return "risk-medium";
    return "risk-low";
}

function initializeSimulation() {
    const btn = document.getElementById("simulateBtn");
    if (btn) btn.addEventListener("click", runSimulation);
}

async function runSimulation() {
    const delayEl    = document.getElementById("delayInput");
    const durationEl = document.getElementById("durationInput");
    const resultEl   = document.getElementById("simulationResult");
    if (!delayEl || !durationEl || !resultEl) return;

    resultEl.innerHTML = `<div class="simulation-loading">Running simulation...</div>`;

    try {
        const res = await fetch("/api/simulate", {
            method: "POST",
            headers: { "Content-Type": "application/json", Accept: "application/json" },
            body: JSON.stringify({ delay: Number(delayEl.value), duration: Number(durationEl.value) }),
        });
        const payload = await res.json();
        if (!res.ok || !payload.ok) throw new Error(payload.error || "Simulation failed");

        updateSimulationChart(payload);
        const sev = String(payload.severity || "LOW").toLowerCase();
        resultEl.innerHTML = `
            <div class="simulation-card severity-${sev}">
                <div class="simulation-header">
                    <strong>Severity: ${escapeHtml(payload.severity)}</strong>
                    <span>Risk score ${escapeHtml(String(payload.risk_score))}/100</span>
                </div>
                <div class="simulation-grid">
                    <div><span>Delay</span><strong>${escapeHtml(String(payload.delay))}%</strong></div>
                    <div><span>Duration</span><strong>${escapeHtml(String(payload.duration))} days</strong></div>
                    <div><span>OTD impact</span><strong>${escapeHtml(String(payload.otd_impact))}%</strong></div>
                    <div><span>Stock risk</span><strong>${escapeHtml(String(payload.stock_risk))}</strong></div>
                    <div><span>Cost impact</span><strong>$${escapeHtml(String(payload.cost_impact))}</strong></div>
                </div>
            </div>`;
    } catch (err) {
        resultEl.innerHTML = `<div class="simulation-error">Unable to run simulation right now.</div>`;
    }
}

function exportSuppliersCsv() {
    const rows = Array.isArray(supplierCache) ? supplierCache : [];
    const headers = ["Name","Country","OTD","Risk Level","Created At"];
    const csv = [headers.join(","), ...rows.map((s) => [csvCell(s.name), csvCell(s.country), csvCell(Number(s.otd||0).toFixed(1)), csvCell(s.risk_level), csvCell(s.created_at)].join(","))].join("\n");
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const url  = URL.createObjectURL(blob);
    const a    = document.createElement("a");
    a.href = url; a.download = `chainwatch-suppliers-${new Date().toISOString().slice(0,10)}.csv`;
    a.style.display = "none";
    document.body.appendChild(a); a.click(); a.remove();
    URL.revokeObjectURL(url);
}

function csvCell(v) { return `"${String(v ?? "").replace(/"/g, '""')}"`; }

function setTextContent(id, value) {
    const el = document.getElementById(id);
    if (el) el.textContent = String(value);
}

function escapeHtml(value) {
    const el = document.createElement("span");
    el.textContent = String(value ?? "");
    return el.innerHTML;
}