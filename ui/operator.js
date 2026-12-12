(() => {
  'use strict';
  const $ = s => document.querySelector(s);
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined && text !== null) n.textContent = String(text); return n; };
  const state = { selected: null, conversations: [], calls: [] };
  for (const id of ['operatorToken', 'approvalToken', 'approverName']) {
    const saved = sessionStorage.getItem(`picolo_operator_${id}`); if (saved) $(`#${id}`).value = saved;
  }
  async function request(path, options = {}) {
    const headers = new Headers(options.headers || {});
    const operatorToken = $('#operatorToken').value.trim();
    if (operatorToken) headers.set('X-Operator-Token', operatorToken);
    const approvalToken = $('#approvalToken').value;
    const approver = $('#approverName').value.trim();
    if (approvalToken) headers.set('X-Approval-Token', approvalToken);
    if (approver) headers.set('X-Approver', approver);
    const response = await fetch(path, { ...options, headers });
    let data = {}; try { data = await response.json(); } catch { /* no body */ }
    if (!response.ok) throw new Error(data.detail || `Request failed (${response.status})`);
    return data;
  }
  function showError(message) { $('#opError').textContent = message; $('#opError').classList.remove('hidden'); }
  function clearError() { $('#opError').textContent = ''; $('#opError').classList.add('hidden'); }
  function contextRow(box, label, value) { const row = el('div', 'context-row'); row.append(el('span', '', label), el('span', '', value ?? '—')); box.append(row); }
  function statusPill(status) { const tag = el('span', `pill ${status || ''}`, status || 'open'); return tag; }

  async function connect() {
    clearError();
    for (const id of ['operatorToken', 'approvalToken', 'approverName']) sessionStorage.setItem(`picolo_operator_${id}`, $(`#${id}`).value);
    try {
      const [conversations, calls] = await Promise.all([request('/operator/conversations'), request('/operator/calls')]);
      state.conversations = conversations; state.calls = calls;
      $('#connectionStatus').textContent = 'Connected · mock systems';
      renderInbox(); renderCalls(); await loadApprovals();
      if (state.selected && conversations.some(item => item.id === state.selected)) await openConversation(state.selected);
    } catch (error) { $('#connectionStatus').textContent = 'Connection failed'; showError(error.message); }
  }

  function renderInbox() {
    const list = $('#conversationList'); list.replaceChildren();
    if (!state.conversations.length) { list.append(el('p', 'quiet', 'No conversations yet. Start a chat from the storefront.')); return; }
    state.conversations.forEach(item => {
      const button = el('button', `conversation-row${state.selected === item.id ? ' selected' : ''}`); button.type = 'button';
      const heading = el('strong'); heading.append(el('span', '', item.email), statusPill(item.status));
      button.append(heading, el('small', '', `Order #${item.order_id || '—'} · ${new Date(item.updated_at).toLocaleString()}`));
      button.addEventListener('click', () => openConversation(item.id)); list.append(button);
    });
  }

  async function openConversation(id) {
    clearError(); state.selected = id; renderInbox();
    try {
      const data = await request(`/operator/conversations/${encodeURIComponent(id)}`);
      $('#emptyDetail').classList.add('hidden'); $('#detail').classList.remove('hidden');
      $('#detailTitle').textContent = data.conversation.email || 'Guest conversation';
      $('#detailSub').textContent = `Order #${data.conversation.order_id || '—'} · Conversation ${data.conversation.id}`;
      const status = $('#detailStatus'); status.textContent = data.conversation.status; status.className = `pill ${data.conversation.status || ''}`;
      renderMessages(data.messages); renderContext(data); renderTrace(data.trace || []); renderCalls();
    } catch (error) { showError(error.message); }
  }

  function renderMessages(messages) {
    const box = $('#detailMessages'); box.replaceChildren();
    if (!messages.length) { box.append(el('p', 'quiet', 'No messages yet.')); return; }
    messages.forEach(message => {
      const bubble = el('div', `message${message.role === 'user' ? ' user' : ''}`, message.body);
      bubble.append(el('time', 'message-time', `${message.role} · ${new Date(message.created_at).toLocaleString()}`)); box.append(bubble);
      if (message.action) { const card = el('div', 'action'); card.append(el('strong', '', message.action.label), el('div', '', message.action.detail || '')); box.append(card); }
    });
  }

  function renderContext(data) {
    const box = $('#customerContext'); box.replaceChildren();
    contextRow(box, 'Email', data.conversation.email);
    contextRow(box, 'Customer ID', data.conversation.customer_id || 'Guest / not verified');
    contextRow(box, 'Order', data.order ? `#${data.order.id} · $${data.order.total_price}` : 'No verified order');
    if (data.order) {
      contextRow(box, 'Fulfillment', `${data.order.fulfillment_status} · ${data.order.tracking_status || 'unknown'}`);
      (data.order.line_items || []).forEach(item => { const row = el('div', 'line-item'); const img = el('img'); img.src = item.image; img.alt = ''; row.append(img, el('span', '', `${item.name} × ${item.quantity}`)); box.append(row); });
    }
    if (data.ticket) contextRow(box, 'Ticket state', data.ticket.status);
    const run = data.conversation.latest_run || {};
    if (run.identity_verified !== undefined) contextRow(box, 'Identity', run.identity_verified ? 'Verified' : 'Mismatch / not verified');
    if (run.action) { contextRow(box, 'Action state', run.action.label); if (run.action.detail) contextRow(box, 'Action detail', run.action.detail); }
    const agent = data.agent_state;
    if (agent) {
      contextRow(box, 'Identity check', agent.identity?.reason || 'Not recorded');
      contextRow(box, 'Policy rules', (agent.policy_result?.rule_ids || []).join(', ') || '—');
      contextRow(box, 'Policy reasons', (agent.policy_result?.reasons || []).join(' · ') || '—');
      contextRow(box, 'Decision', agent.decision?.resolution || '—');
      contextRow(box, 'Rationale', agent.decision?.rationale || '—');
      contextRow(box, 'Guardrail', agent.guardrail?.passed ? 'Passed' : agent.guardrail?.blocked_reason || 'Not recorded');
      contextRow(box, 'Proposed action', agent.decision?.recommended_action || agent.decision?.resolution || '—');
      contextRow(box, 'Executed action', agent.action_result?.action_taken || 'No action recorded');
      if (agent.action_result?.api_response) contextRow(box, 'Action result', JSON.stringify(agent.action_result.api_response));
      contextRow(box, 'Reply lint', agent.reply?.linter_passed === true ? 'Passed' : agent.reply?.linter_passed === false ? 'Failed' : 'Not recorded');
    }
  }

  function renderTrace(trace) {
    const box = $('#executionTrace'); box.replaceChildren();
    if (!trace.length) { box.append(el('p', 'quiet', 'The agent has not run for this conversation yet.')); return; }
    trace.forEach(entry => {
      const row = el('article', 'trace-row'); const head = el('div', 'trace-head');
      head.append(el('strong', '', entry.node), el('span', '', `${entry.latency_ms ?? '—'} ms`),
        el('span', '', `${entry.model || 'code'} · ${entry.tokens || 0} tokens`));
      row.append(head);
      const text = [`Input: ${entry.input_summary || '—'}`, `Output: ${entry.output_summary || '—'}`,
        `Branch: ${entry.branch_taken || '—'}`, `Rules: ${(entry.rule_fired || []).join(', ') || '—'}`,
        entry.error ? `Error: ${entry.error}` : ''].filter(Boolean).join('\n');
      row.append(el('div', 'trace-detail', text)); box.append(row);
    });
  }

  function renderCalls() {
    const box = $('#callLog'); box.replaceChildren();
    const conversation = state.conversations.find(item => item.id === state.selected);
    const ticketId = conversation ? (conversation.ticket_id || null) : null;
    const filtered = ticketId ? state.calls.filter(call => call.path.includes(String(ticketId))) : state.calls;
    if (!filtered.length) { box.append(el('p', 'quiet', 'No mock write calls recorded for this conversation.')); return; }
    filtered.forEach(call => {
      const row = el('div', 'call-row'); row.append(el('strong', '', `${call.method} ${call.path}`));
      row.append(document.createTextNode(` · key=${call.idempotency_key || 'none'} · ${call.timestamp}\n${JSON.stringify(call.body)}`)); box.append(row);
    });
  }

  async function loadApprovals() {
    const list = $('#approvalList'); list.replaceChildren();
    try {
      const approvals = await request('/approvals'); $('#approvalCount').textContent = String(approvals.length);
      if (!approvals.length) { list.append(el('p', 'quiet', 'No pending approvals.')); return; }
      approvals.forEach(item => {
        const card = el('article', 'approval-card'); card.append(el('strong', '', `Ticket ${item.ticket_id} · ${item.resolution}`),
          el('p', '', item.summary), el('p', '', item.recommended_action));
        const actions = el('div', 'approval-actions');
        ['approve', 'reject'].forEach(action => {
          const button = el('button', `button${action === 'reject' ? ' reject' : ''}`, action[0].toUpperCase() + action.slice(1));
          button.type = 'button'; button.addEventListener('click', async () => {
            button.disabled = true; clearError();
            try { await request(`/approvals/${encodeURIComponent(item.approval_id)}/${action}`, { method: 'POST' }); await connect(); }
            catch (error) { showError(error.message); button.disabled = false; }
          }); actions.append(button);
        }); card.append(actions); list.append(card);
      });
    } catch (error) { list.append(el('p', 'quiet', error.message)); }
  }

  $('#connect').addEventListener('click', connect); $('#refresh').addEventListener('click', connect);
})();
