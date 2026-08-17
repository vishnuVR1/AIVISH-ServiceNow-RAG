const state = {
  conversationId: crypto.randomUUID ? crypto.randomUUID() : String(Date.now()),
  history: [],
  conversations: JSON.parse(localStorage.getItem('aivish-conversations') || '[]'),
  busy: false,
};

const messages = document.querySelector('#messages');
const emptyState = document.querySelector('#emptyState');
const form = document.querySelector('#chatForm');
const input = document.querySelector('#messageInput');
const sendButton = document.querySelector('#sendButton');
const historyList = document.querySelector('#historyList');

function escapeHtml(value) {
  return value.replace(/[&<>'"]/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[ch]));
}

function addMessage(role, text, details = null) {
  document.querySelector('#emptyState')?.remove();
  const row = document.createElement('article');
  row.className = `message ${role}`;
  const bubble = document.createElement('div');
  bubble.className = 'bubble';
  bubble.innerHTML = escapeHtml(text);
  if (details) bubble.innerHTML += renderDetails(details);
  row.appendChild(bubble);
  messages.appendChild(row);
  row.scrollIntoView({ behavior: 'smooth', block: 'end' });
  return bubble;
}

function renderDetails(details) {
  const sources = (details.sources || []).map(source => `
    <div class="source-card">
      ${source.url ? `<a href="${escapeHtml(source.url)}" target="_blank" rel="noopener">${escapeHtml(source.title)}</a>` : `<strong>${escapeHtml(source.title)}</strong>`}
      ${source.section ? `<div>${escapeHtml(source.section)}</div>` : ''}
      ${source.excerpt ? `<div class="source-excerpt">${escapeHtml(source.excerpt)}</div>` : ''}
    </div>`).join('');
  const related = (details.related_questions || []).map(q => `<button type="button" data-question="${escapeHtml(q)}">${escapeHtml(q)}</button>`).join('');
  return `<div class="meta">Confidence: ${escapeHtml(details.confidence || 'unknown')}</div>
    ${sources ? `<div class="sources"><strong>Sources</strong>${sources}</div>` : '<div class="meta">No matching approved source was returned.</div>'}
    <div class="feedback"><button type="button" data-rating="helpful">Helpful</button><button type="button" data-rating="not_helpful">Not helpful</button></div>
    ${related ? `<div class="related">${related}</div>` : ''}`;
}

function saveConversation() {
  const firstQuestion = state.history.find(item => item.role === 'user')?.content || 'New search';
  const record = { id: state.conversationId, title: firstQuestion.slice(0, 48), history: state.history, updatedAt: Date.now() };
  state.conversations = [record, ...state.conversations.filter(item => item.id !== record.id)].slice(0, 20);
  localStorage.setItem('aivish-conversations', JSON.stringify(state.conversations));
  renderHistory();
}

function renderHistory() {
  historyList.innerHTML = state.conversations.map(item => `<button class="history-item" data-conversation="${item.id}">${escapeHtml(item.title)}</button>`).join('');
}

function newSearch() {
  state.conversationId = crypto.randomUUID ? crypto.randomUUID() : String(Date.now());
  state.history = [];
  messages.innerHTML = '<div class="empty-state" id="emptyState"><h1>Ask AIVISH</h1><p>Ask about AEM procedures, ServiceNow incidents, publishing, authoring, or troubleshooting.</p></div>';
  input.focus();
}

async function ask(question) {
  if (!question || state.busy) return;
  state.busy = true;
  sendButton.disabled = true;
  addMessage('user', question);
  state.history.push({ role: 'user', content: question });
  const loading = addMessage('assistant', 'Searching AEM and ServiceNow sources…');
  input.value = '';
  try {
    const response = await fetch('/api/chat', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ message: question, history: state.history.slice(-8) }) });
    if (!response.ok) throw new Error('Request failed');
    const result = await response.json();
    loading.parentElement.remove();
    addMessage('assistant', result.answer, result);
    state.history.push({ role: 'assistant', content: result.answer });
    saveConversation();
  } catch (error) {
    loading.textContent = 'I could not complete the search. Check that the FastAPI server and Ollama are running, then try again.';
  } finally {
    state.busy = false;
    sendButton.disabled = false;
    input.focus();
  }
}

form.addEventListener('submit', event => { event.preventDefault(); ask(input.value.trim()); });
document.querySelector('#newSearch').addEventListener('click', newSearch);
document.querySelector('#menuButton').addEventListener('click', () => document.querySelector('#sidebar').classList.toggle('open'));
input.addEventListener('keydown', event => { if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); form.requestSubmit(); } });
document.addEventListener('click', async event => {
  const question = event.target.closest('[data-question]')?.dataset.question;
  if (question) ask(question);
  const rating = event.target.closest('[data-rating]')?.dataset.rating;
  if (rating) { event.target.disabled = true; await fetch('/api/feedback', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ conversation_id: state.conversationId, rating }) }); }
  const id = event.target.closest('[data-conversation]')?.dataset.conversation;
  if (id) { const item = state.conversations.find(entry => entry.id === id); if (item) { state.conversationId = item.id; state.history = item.history; messages.innerHTML = ''; item.history.forEach(message => addMessage(message.role, message.content)); } }
});
renderHistory();
