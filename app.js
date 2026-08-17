const API_BASE = "http://127.0.0.1:8000";

const $ = (id) => document.getElementById(id);
const state = {
  history: JSON.parse(localStorage.getItem("aivish_history") || "[]"),
  queries: 0,
};

function escapeHtml(value) {
  const div = document.createElement("div");
  div.textContent = value ?? "";
  return div.innerHTML;
}

function showStatus(message, type = "info") {
  const element = $("statusMessage");
  element.textContent = message;
  element.className = `status-message ${type}`;
}

function setPanel(open) {
  $("sidePanel").classList.toggle("open", open);
  $("overlay").classList.toggle("show", open);
}

function renderHistory() {
  const list = $("historyList");
  list.innerHTML = state.history.length
    ? state.history.slice(0, 15).map((query) => `<li data-query="${escapeHtml(query)}">${escapeHtml(query)}</li>`).join("")
    : `<li class="empty-hint">No search history yet.</li>`;

  list.querySelectorAll("li[data-query]").forEach((item) => {
    item.addEventListener("click", () => {
      $("searchInput").value = item.dataset.query;
      setPanel(false);
      runQuery();
    });
  });
}

function addHistory(query) {
  state.history = [query, ...state.history.filter((item) => item !== query)].slice(0, 30);
  localStorage.setItem("aivish_history", JSON.stringify(state.history));
  renderHistory();
}

function startNewSearch() {
  $("searchInput").value = "";
  $("resultsArea").innerHTML = "";
  $("loading").classList.add("hidden");
  $("statusMessage").textContent = "";
  $("statusMessage").className = "status-message";
  $("searchInput").focus();
}

function priorityClass(priority) {
  const value = String(priority || "").toLowerCase();
  if (value.includes("1") || value.includes("critical") || value.includes("high")) return "high";
  if (value.includes("2") || value.includes("medium")) return "medium";
  return "";
}

function renderResults(data) {
  const area = $("resultsArea");
  let html = `
    <article class="answer-card">
      <h2>🧠 AIVISH Answer</h2>
      <p>${escapeHtml(data.answer || "No answer generated.")}</p>
    </article>`;

  if (data.incidents?.length) {
    html += `<h3 class="result-heading">ServiceNow incidents</h3>`;
    html += data.incidents.map((incident) => `
      <article class="source-card">
        <div class="source-topline">
          <span class="source-id">${escapeHtml(incident.number)}</span>
          <span class="priority ${priorityClass(incident.priority)}">${escapeHtml(incident.priority || "N/A")}</span>
        </div>
        <h3>${escapeHtml(incident.short_description)}</h3>
        <p>${escapeHtml((incident.description || "").slice(0, 300))}</p>
        <small>State: ${escapeHtml(incident.state || "N/A")} · Assigned: ${escapeHtml(incident.assigned_to || "Unassigned")} · Opened: ${escapeHtml(incident.opened_at || "N/A")}</small>
      </article>`).join("");
  }

  if (data.documents?.length) {
    html += `<h3 class="result-heading">AEM documentation</h3>`;
    html += data.documents.map((document) => `
      <article class="source-card document-card">
        <div class="source-topline">
          <span class="source-id">📄 ${escapeHtml(document.source_file)}</span>
          <span class="priority">Chunk ${escapeHtml(document.chunk_index)}</span>
        </div>
        <p>${escapeHtml(document.preview)}</p>
      </article>`).join("");
  }

  area.innerHTML = html;
}

async function runQuery() {
  const query = $("searchInput").value.trim();
  if (!query) return;

  $("loading").classList.remove("hidden");
  $("resultsArea").innerHTML = "";
  addHistory(query);
  state.queries += 1;
  $("queryCount").textContent = state.queries;

  try {
    const response = await fetch(`${API_BASE}/query`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, top_k: 8 }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
    renderResults(data);
    showStatus("Answer generated successfully.", "success");
  } catch (error) {
    showStatus(`Query failed: ${error.message}`, "error");
  } finally {
    $("loading").classList.add("hidden");
  }
}

async function syncServiceNow() {
  const limit = Number($("syncLimit").value) || 200;
  const daysBack = Number($("daysBack").value) || 90;
  showStatus("Syncing ServiceNow incidents...", "info");

  try {
    const response = await fetch(`${API_BASE}/sync`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ limit, days_back: daysBack }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
    showStatus(`Synced ${data.synced} ServiceNow incidents.`, "success");
    await loadHealth();
  } catch (error) {
    showStatus(`ServiceNow sync failed: ${error.message}`, "error");
  }
}

async function ingestDocuments() {
  const folder = $("docsFolder").value.trim() || "aem_docs";
  showStatus("Ingesting AEM documents...", "info");

  try {
    const response = await fetch(`${API_BASE}/ingest_docs`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ folder }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
    showStatus(`Ingested ${data.ingested_files} files and ${data.chunks} chunks.`, "success");
    await loadHealth();
  } catch (error) {
    showStatus(`Document ingestion failed: ${error.message}`, "error");
  }
}

async function loadHealth() {
  try {
    const response = await fetch(`${API_BASE}/health`);
    const data = await response.json();
    $("incidentCount").textContent = data.incidents_indexed ?? 0;
    $("documentCount").textContent = data.documents_indexed ?? 0;
    $("backendStatus").textContent = data.status === "ok" ? "Online" : "Unavailable";
  } catch {
    $("backendStatus").textContent = "Offline";
  }
}

$("hamburgerBtn").addEventListener("click", () => setPanel(true));
$("closePanelBtn").addEventListener("click", () => setPanel(false));
$("overlay").addEventListener("click", () => setPanel(false));
$("newSearchBtn").addEventListener("click", startNewSearch);
$("searchBtn").addEventListener("click", runQuery);
$("searchInput").addEventListener("keydown", (event) => {
  if (event.key === "Enter") runQuery();
});
$("syncBtn").addEventListener("click", syncServiceNow);
$("ingestBtn").addEventListener("click", ingestDocuments);
$("healthBtn").addEventListener("click", loadHealth);

document.querySelectorAll(".chip").forEach((chip) => {
  chip.addEventListener("click", () => {
    $("searchInput").value = chip.dataset.query;
    runQuery();
  });
});

renderHistory();
loadHealth();