const API_BASE = "http://127.0.0.1:8000";


const $ = (id) => document.getElementById(id);
const state = {
  history: JSON.parse(localStorage.getItem("aivish_history") || "[]"),
  queries: 0,
  conversation: [],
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
    ? state.history
        .slice(0, 15)
        .map(
          (query) =>
            `<li data-query="${escapeHtml(query)}">${escapeHtml(query)}</li>`,
        )
        .join("")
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
  state.history = [
    query,
    ...state.history.filter((item) => item !== query),
  ].slice(0, 30);
  localStorage.setItem("aivish_history", JSON.stringify(state.history));
  renderHistory();
}


function clearConversation() {
  state.conversation = [];


  const messages = $("chatMessages");
  if (messages) {
    messages.innerHTML = "";
  }


  const followUpInput = $("followUpInput");
  if (followUpInput) {
    followUpInput.value = "";
  }


  const chatPanel = $("chatPanel");
  if (chatPanel) {
    chatPanel.classList.add("hidden");
  }
}


function startNewSearch() {
  $("searchInput").value = "";
  $("resultsArea").innerHTML = "";
  $("loading").classList.add("hidden");
  $("statusMessage").textContent = "";
  $("statusMessage").className = "status-message";
  clearConversation();
  $("searchInput").focus();
}


function priorityClass(priority) {
  const value = String(priority || "").toLowerCase();
  if (
    value.includes("1") ||
    value.includes("critical") ||
    value.includes("high")
  ) {
    return "high";
  }
  if (value.includes("2") || value.includes("medium")) {
    return "medium";
  }
  return "";
}


function renderDocumentChunks(document, documentIndex) {
  const chunks = document.chunks || [];


  if (chunks.length) {
    return chunks
      .map(
        (chunk, chunkIndex) =>
          `<article class="chunk-item"><div class="chunk-item-header">Passage ${escapeHtml(chunk.chunk_index ?? chunkIndex)}</div><p>${escapeHtml(chunk.preview || chunk.content || "")}</p></article>`,
      )
      .join("");
  }


  // Supports the existing flat API response without changing the backend.
  return `<article class="chunk-item"><div class="chunk-item-header">Passage ${escapeHtml(document.chunk_index)}</div><p>${escapeHtml(document.preview)}</p></article>`;
}


function renderDocumentSources(documents) {
  const grouped = new Map();


  documents.forEach((document) => {
    const sourceFile = document.source_file || "Unknown document";
    const relativePath = document.relative_path || sourceFile;
    const key = `${sourceFile}|${relativePath}`;


    if (!grouped.has(key)) {
      grouped.set(key, {
        source_file: sourceFile,
        relative_path: relativePath,
        documents: [],
      });
    }


    grouped.get(key).documents.push(document);
  });


  return Array.from(grouped.values())
    .map((document, documentIndex) => {
      const sourceDocuments = document.documents;
      const chunkCount = document.chunk_count || sourceDocuments.length;
      const dropdownId = `document-chunks-${documentIndex}`;
      const preview = sourceDocuments
        .map((item) => item.preview || "")
        .filter(Boolean)
        .join("\n\n")
        .slice(0, 800);


      return `<article class="source-card document-card"><div class="source-topline"><span class="source-id">📄 ${escapeHtml(document.source_file)}</span><span class="priority">${escapeHtml(chunkCount)} relevant passage(s)</span></div><small>Path: ${escapeHtml(document.relative_path)}</small><p>${escapeHtml(preview)}</p><details class="chunks-dropdown" id="${dropdownId}"><summary>Read retrieved chunks</summary><div class="chunk-list">${sourceDocuments.map((item, itemIndex) => renderDocumentChunks(item, itemIndex)).join("")}</div></details></article>`;
    })//Dropdown for each document source, implemented to hide the chunks and make it more user-friendly
    .join("");
}


function renderResults(data) {
  const area = $("resultsArea");
  let html = `<article class="answer-card"><h2>🧠 AIVISH Answer</h2><p>${escapeHtml(data.answer || "No answer generated.")}</p></article>`;


  if (data.incidents?.length) {
    html += `<h3 class="result-heading">ServiceNow incidents</h3>`;
    html += data.incidents
      .map(
        (incident) =>
          `<article class="source-card"><div class="source-topline"><span class="source-id">${escapeHtml(incident.number)}</span><span class="priority ${priorityClass(incident.priority)}">${escapeHtml(incident.priority || "N/A")}</span></div><h3>${escapeHtml(incident.short_description)}</h3><p>${escapeHtml((incident.description || "").slice(0, 300))}</p><small>State: ${escapeHtml(incident.state || "N/A")} · Assigned: ${escapeHtml(incident.assigned_to || "Unassigned")} · Opened: ${escapeHtml(incident.opened_at || "N/A")}</small></article>`,
      )
      .join("");
  }


  if (data.documents?.length) {
    const documentCount = new Set(
      data.documents.map(
        (document) =>
          `${document.source_file || "Unknown document"}|${document.relative_path || document.source_file || ""}`,
      ),
    ).size;

    html += `<details class="aem-dropdown"><summary>AEM documentation (${documentCount} source(s))</summary><section class="aem-dropdown-content">${renderDocumentSources(data.documents)}</section></details>`;
  }


  area.innerHTML = html;
}


function renderChatMessage(role, content, metadata = {}) {
  const messages = $("chatMessages");
  if (!messages) return;


  const message = document.createElement("article");
  message.className = `chat-message ${role}`;


  const label = role === "user" ? "You" : "AIVISH";
  const labelElement = document.createElement("div");
  labelElement.className = "chat-message-label";
  labelElement.textContent = label;


  const contentElement = document.createElement("div");
  contentElement.className = "chat-message-content";
  contentElement.textContent = content ?? "";


  message.appendChild(labelElement);
  message.appendChild(contentElement);


  if (metadata.evidenceCount !== undefined) {
    const evidenceElement = document.createElement("div");
    evidenceElement.className = "chat-message-meta";
    evidenceElement.textContent = `${metadata.evidenceCount} evidence source(s) used`;
    message.appendChild(evidenceElement);
  }


  messages.appendChild(message);
  message.scrollIntoView({
    behavior: "smooth",
    block: "nearest",
  });
}


function showChatPanel() {
  const chatPanel = $("chatPanel");
  if (chatPanel) {
    chatPanel.classList.remove("hidden");
  }
}


function appendConversation(role, content) {
  state.conversation.push({ role, content });
  state.conversation = state.conversation.slice(-10);
}


async function requestAnswer(question) {
  const response = await fetch(`${API_BASE}/query`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      query: question,
      top_k: 8,
      conversation: state.conversation.slice(-10),
    }),
  });


  const data = await response.json();
  if (!response.ok) {
    throw new Error(data.detail || `HTTP ${response.status}`);
  }


  return data;
}


function updateSourceMetrics(data) {
  if (data.mcp?.evidence_count) {
    $("documentMetric").textContent = "ServiceNow + AEM + MCP";
  }
}


async function runQuery() {
  const query = $("searchInput").value.trim();
  if (!query) return;


  clearConversation();
  showChatPanel();
  renderChatMessage("user", query);
  appendConversation("user", query);


  $("loading").classList.remove("hidden");
  $("resultsArea").innerHTML = "";
  addHistory(query);
  state.queries += 1;
  $("queryCount").textContent = state.queries;


  try {
    const data = await requestAnswer(query);
    renderResults(data);
    renderChatMessage("assistant", data.answer || "No answer generated.", {
      evidenceCount: data.mcp?.evidence_count || 0,
    });
    appendConversation("assistant", data.answer || "");
    updateSourceMetrics(data);
    showStatus("Answer generated successfully.", "success");
  } catch (error) {
    showStatus(`Query failed: ${error.message}`, "error");
    renderChatMessage(
      "assistant",
      "I could not complete the request. Please check the backend and try again.",
    );
  } finally {
    $("loading").classList.add("hidden");
  }
}


async function submitFollowUp(event) {
  event.preventDefault();


  const input = $("followUpInput");
  const button = $("followUpSubmit");
  const question = input.value.trim();


  if (!question || button.disabled) return;


  renderChatMessage("user", question);
  appendConversation("user", question);
  input.value = "";
  input.disabled = true;
  button.disabled = true;
  button.textContent = "Mining...";
  $("loading").classList.remove("hidden");


  try {
    const data = await requestAnswer(question);
    renderResults(data);
    renderChatMessage("assistant", data.answer || "No answer generated.", {
      evidenceCount: data.mcp?.evidence_count || 0,
    });
    appendConversation("assistant", data.answer || "");
    updateSourceMetrics(data);
    state.queries += 1;
    $("queryCount").textContent = state.queries;
    showStatus("Follow-up answer generated successfully.", "success");
  } catch (error) {
    showStatus(`Follow-up failed: ${error.message}`, "error");
    renderChatMessage(
      "assistant",
      "I could not complete the follow-up. Please check the backend and try again.",
    );
  } finally {
    $("loading").classList.add("hidden");
    input.disabled = false;
    button.disabled = false;
    button.textContent = "Ask";
    input.focus();
  }
}


async function syncServiceNow() {
  const limit = Number($("syncLimit").value) || 200;
  const daysBack = Number($("daysBack").value) || 90;
  showStatus("Syncing ServiceNow incidents...", "info");


  try {
    const response = await fetch(`${API_BASE}/sync`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ limit, days_back: daysBack }),
    });


    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.detail || `HTTP ${response.status}`);
    }


    showStatus(`Synced ${data.synced} ServiceNow incidents.`, "success");
    await loadHealth();
  } catch (error) {
    showStatus(`ServiceNow sync failed: ${error.message}`, "error");
  }
}


async function uploadIncidents() {
  const file = $("incidentFile").files[0];
  if (!file) {
    showStatus("Choose an Excel incident file first.", "error");
    return;
  }

  const formData = new FormData();
  formData.append("file", file);
  showStatus("Uploading and indexing team incidents...", "info");

  try {
    const response = await fetch(`${API_BASE}/upload_incidents`, {
      method: "POST",
      body: formData,
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.detail || `HTTP ${response.status}`);
    }
    showStatus(`Indexed ${data.synced} team incidents.`, "success");
    await loadHealth();
  } catch (error) {
    showStatus(`Incident upload failed: ${error.message}`, "error");
  }
}


async function ingestDocuments() {
  const folder = $("docsFolder").value.trim() || "aem_docs";
  showStatus("Ingesting AEM documents...", "info");


  try {
    const response = await fetch(`${API_BASE}/ingest_docs`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ folder }),
    });


    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.detail || `HTTP ${response.status}`);
    }


    showStatus(
      `Ingested ${data.ingested_files} files and ${data.chunks} chunks.`,
      "success",
    );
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


    const mcpServers = data.mcp_enabled_servers || [];
    const mcpCount = $("mcpServerCount");
    if (mcpCount) {
      mcpCount.textContent = mcpServers.length;
    }


    const metric = $("documentMetric");
    if (metric && mcpServers.length > 0) {
      metric.textContent = "ServiceNow + AEM + MCP";
    }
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
  if (event.key === "Enter") {
    event.preventDefault();
    runQuery();
  }
});
$("syncBtn").addEventListener("click", syncServiceNow);
$("uploadIncidentsBtn").addEventListener("click", uploadIncidents);
$("ingestBtn").addEventListener("click", ingestDocuments);
$("healthBtn").addEventListener("click", loadHealth);


if ($("followUpForm")) {
  $("followUpForm").addEventListener("submit", submitFollowUp);
}


if ($("clearChatBtn")) {
  $("clearChatBtn").addEventListener("click", clearConversation);
}


document.querySelectorAll(".chip").forEach((chip) => {
  chip.addEventListener("click", () => {
    $("searchInput").value = chip.dataset.query;
    runQuery();
  });
});


renderHistory();
loadHealth();