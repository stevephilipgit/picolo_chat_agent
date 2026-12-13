(() => {
  'use strict';
  const $ = s => document.querySelector(s);
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined && text !== null) n.textContent = String(text); return n; };
  const state = { selected: null, conversations: [], calls: [], refreshing: false, operatorName: '', inboxFilter: 'all', search: '' };
  async function request(path, options = {}) {
    const headers = new Headers(options.headers || {});
    if (options.body && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
    const response = await fetch(path, { ...options, headers });
    let data = {}; try { data = await response.json(); } catch { /* no body */ }
    if (!response.ok) throw new Error(data.detail || `Request failed (${response.status})`);
    return data;
  }
  function showError(message) { $('#opError').textContent = message; $('#opError').classList.remove('hidden'); }
  function clearError() { $('#opError').textContent = ''; $('#opError').classList.add('hidden'); }
  function contextRow(box, label, value) { const row = el('div', 'context-row'); row.append(el('span', '', label), el('span', '', value ?? '—')); box.append(row); }
  function statusLabel(status) {
    return ({ human_owned: 'Human-owned', completed: 'Resolved', blocked: 'Resolved', rejected: 'Rejected' })[status]
      || (status || 'Open').replaceAll('_', ' ');
  }
  function statusPill(status) { return el('span', `pill ${status || ''}`, statusLabel(status)); }

  async function connect() {
    if (state.refreshing) return;
    state.refreshing = true;
    clearError();
    try {
      const [session, conversations, calls] = await Promise.all([
        request('/operator/session'), request('/operator/conversations'), request('/operator/calls'),
      ]);
      state.operatorName = session.operator_name;
      state.conversations = conversations; state.calls = calls;
      $('#connectionStatus').textContent = 'Connected · mock systems';
      renderInbox(); renderEscalations(); renderCalls(); await loadApprovals();
      if (state.selected && conversations.some(item => item.id === state.selected)) await openConversation(state.selected);
    } catch (error) { $('#connectionStatus').textContent = 'Connection failed'; showError(error.message); }
    finally { state.refreshing = false; }
  }

  function renderInbox() {
    const list = $('#conversationList'); list.replaceChildren();
    const groups = {
      all: () => true,
      open: item => item.status === 'open',
      escalated: item => item.status === 'escalated',
      human_owned: item => item.status === 'human_owned',
      resolved: item => ['completed', 'blocked', 'rejected', 'resolved'].includes(item.status),
    };
    const counts = {
      countAll: state.conversations.length,
      countOpen: state.conversations.filter(groups.open).length,
      countEscalated: state.conversations.filter(groups.escalated).length,
      countHumanOwned: state.conversations.filter(groups.human_owned).length,
      countResolved: state.conversations.filter(groups.resolved).length,
    };
    Object.entries(counts).forEach(([id, value]) => { $(`#${id}`).textContent = String(value); });
    const query = state.search.trim().toLocaleLowerCase();
    const visible = state.conversations.filter(item => {
      if (!groups[state.inboxFilter](item)) return false;
      const haystack = [item.email, item.customer_id, item.order_id, item.ticket_id,
        item.latest_customer_message, item.last_message, item.status, item.human_owner].join(' ').toLocaleLowerCase();
      return !query || haystack.includes(query);
    });
    if (!state.conversations.length) { list.append(el('p', 'inbox-empty', 'No conversations yet. Start a chat from the storefront.')); return; }
    if (!visible.length) { list.append(el('p', 'inbox-empty', query ? 'No conversations match your search.' : 'No conversations in this view.')); return; }
    visible.forEach(item => {
      const button = el('button', `conversation-row${state.selected === item.id ? ' selected' : ''}`); button.type = 'button';
      if (state.selected === item.id) button.setAttribute('aria-current', 'true');
      const heading = el('strong', 'conversation-heading'); heading.append(el('span', 'conversation-customer', item.email || 'Guest customer'), statusPill(item.status));
      const summary = item.latest_customer_message || item.last_message || 'No message yet';
      const meta = `Ticket #${item.ticket_id} · Order #${item.order_id || '—'}`;
      button.append(heading, el('span', 'conversation-preview', summary), el('small', '', `${meta} · ${new Date(item.updated_at).toLocaleString()}`));
      button.addEventListener('click', () => openConversation(item.id)); list.append(button);
    });
  }

  function renderEscalations() {
    const rows = $('#escalationRows'); rows.replaceChildren();
    const handoffs = state.conversations.filter(item => ['escalated', 'human_owned'].includes(item.status));
    const awaiting = handoffs.filter(item => item.status === 'escalated').length;
    const owned = handoffs.length - awaiting;
    $('#escalationCount').textContent = `${awaiting} awaiting review · ${owned} owned`;
    if (!handoffs.length) {
      const row = el('tr'); row.append(el('td', 'quiet', 'No escalations are waiting for human review.')); row.firstChild.colSpan = 5; rows.append(row); return;
    }
    handoffs.forEach(item => {
      const row = el('tr', `escalation-row ${item.status}`); row.tabIndex = 0; row.setAttribute('role', 'button');
      const ticket = el('td'); ticket.append(el('strong', '', `#${item.ticket_id}`));
      const customer = el('td'); customer.append(el('span', '', item.email || 'Guest'), el('small', '', `Order #${item.order_id || '—'}`));
      const latest = el('td', 'latest-message', item.latest_customer_message || item.last_message || 'No message');
      const status = el('td'); status.append(statusPill(item.status));
      if (item.human_owner) status.append(el('small', 'owner-label', `Owner: ${item.human_owner}`));
      const updated = el('td', 'quiet', new Date(item.updated_at).toLocaleString());
      row.append(ticket, customer, latest, status, updated);
      row.addEventListener('click', () => openConversation(item.id));
      row.addEventListener('keydown', event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); openConversation(item.id); } });
      rows.append(row);
    });
  }

  async function openConversation(id) {
    clearError(); state.selected = id; renderInbox();
    $('#detail').classList.add('hidden'); $('#emptyDetail').classList.remove('hidden');
    $('#emptyDetail h2').textContent = 'Loading conversation';
    $('#emptyDetail p').textContent = 'Fetching the latest messages and verified customer context.';
    $('#customerContext').replaceChildren(el('p', 'quiet', 'Loading verified customer and order details…'));
    try {
      const data = await request(`/operator/conversations/${encodeURIComponent(id)}`);
      state.detail = data;
      $('#emptyDetail').classList.add('hidden'); $('#detail').classList.remove('hidden');
      $('#detailTitle').textContent = data.conversation.email || 'Guest conversation';
      $('#detailSub').textContent = `Order #${data.conversation.order_id || '—'} · Conversation ${data.conversation.id}`;
      const status = $('#detailStatus'); status.textContent = data.conversation.status; status.className = `pill ${data.conversation.status || ''}`;
      renderHumanControls(data.conversation);
      renderMessages(data.messages); renderContext(data); renderTrace(data.trace || []); renderCalls();
    } catch (error) {
      $('#emptyDetail h2').textContent = 'Conversation could not be loaded';
      $('#emptyDetail p').textContent = 'Refresh the inbox and try again.';
      $('#customerContext').replaceChildren(el('p', 'quiet', 'Customer context is unavailable until the conversation loads.'));
      showError(error.message);
    }
  }

  function renderHumanControls(conversation) {
    const status = conversation.status;
    const owner = conversation.human_owner || '';
    const name = state.operatorName;
    const canReply = status === 'human_owned' && owner && owner.toLocaleLowerCase() === name.toLocaleLowerCase();
    $('#takeoverButton').classList.toggle('hidden', status !== 'escalated');
    $('#humanReplyPanel').classList.toggle('hidden', status !== 'human_owned');
    $('#humanOwnerLabel').textContent = owner ? `Owned by ${owner}` : 'Reply as support';
    $('#humanReplyHint').textContent = canReply
      ? 'You own this conversation. New customer messages will wait here for your response.'
      : `This conversation is owned by ${owner || 'another operator'}. Enter the same operator name to reply.`;
    $('#humanReplyForm').classList.toggle('hidden', !canReply);
  }

  function renderMessages(messages) {
    const box = $('#detailMessages'); box.replaceChildren();
    if (!messages.length) { box.append(el('p', 'quiet', 'No messages yet.')); return; }
    messages.forEach(message => {
      const role = message.role === 'user' ? 'Customer' : message.role === 'operator' ? 'Human agent' : 'Picolo AI';
      const bubble = el('article', `message${message.role === 'user' ? ' user' : message.role === 'operator' ? ' human' : ' ai'}`);
      bubble.append(el('span', 'message-role', role), el('p', 'message-body', message.body));
      bubble.append(el('time', 'message-time', new Date(message.created_at).toLocaleString())); box.append(bubble);
      if (message.action) { const card = el('div', 'action'); card.append(el('strong', '', message.action.label), el('div', '', message.action.detail || '')); box.append(card); }
    });
  }

  function renderContext(data) {
    const box = $('#customerContext'); box.replaceChildren();
    contextRow(box, 'Email', data.conversation.email);
    if (data.conversation.human_owner) contextRow(box, 'Human owner', data.conversation.human_owner);
    contextRow(box, 'Customer ID', data.conversation.customer_id || 'Guest / not verified');
    contextRow(box, 'Order', data.order ? `#${data.order.id} · $${data.order.total_price}` : 'No verified order');
    if (data.order) {
      contextRow(box, 'Fulfillment', `${data.order.fulfillment_status} · ${data.order.tracking_status || 'unknown'}`);
      (data.order.line_items || []).forEach(item => { const row = el('div', 'line-item'); const img = el('img'); img.src = item.image; img.alt = ''; row.append(img, el('span', '', `${item.name} × ${item.quantity}`)); box.append(row); });
    }
    if (data.ticket) contextRow(box, 'Ticket state', data.ticket.status);
    const run = data.conversation.latest_run || {};
    if (run.open_escalation) {
      contextRow(box, 'Open handoff', run.open_escalation.action?.label || 'Sent to a support specialist');
      if (run.open_escalation.action?.detail) contextRow(box, 'Handoff detail', run.open_escalation.action.detail);
      const escalation = data.open_escalation_state;
      if (escalation) {
        contextRow(box, 'Handoff policy rules', (escalation.policy_result?.rule_ids || []).join(', ') || '—');
        contextRow(box, 'Handoff evidence summary', escalation.decision?.escalation_summary || escalation.policy_result?.reasons?.join(' · ') || '—');
      }
    }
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
    const escalationTrace = state.detail?.open_escalation_trace || [];
    if (escalationTrace.length) box.append(el('h3', 'trace-section-title', 'Original human handoff'));
    escalationTrace.forEach(entry => renderTraceEntry(box, entry));
    if (trace.length && escalationTrace.length) box.append(el('h3', 'trace-section-title', 'Latest customer follow-up'));
    trace.forEach(entry => renderTraceEntry(box, entry));
    function renderTraceEntry(target, entry) {
      const row = el('article', 'trace-row'); const head = el('div', 'trace-head');
      head.append(el('strong', '', entry.node), el('span', '', `${entry.latency_ms ?? '—'} ms`),
        el('span', '', `${entry.model || 'code'} · ${entry.tokens || 0} tokens`));
      row.append(head);
      const text = [`Input: ${entry.input_summary || '—'}`, `Output: ${entry.output_summary || '—'}`,
        `Branch: ${entry.branch_taken || '—'}`, `Rules: ${(entry.rule_fired || []).join(', ') || '—'}`,
        entry.error ? `Error: ${entry.error}` : ''].filter(Boolean).join('\n');
      row.append(el('div', 'trace-detail', text)); target.append(row);
    }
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

  async function takeOver() {
    if (!state.selected) return;
    const button = $('#takeoverButton'); button.disabled = true; clearError();
    try {
      await request(`/operator/conversations/${encodeURIComponent(state.selected)}/takeover`, { method: 'POST' });
      await connect();
    } catch (error) { showError(error.message); }
    finally { button.disabled = false; }
  }

  async function sendHumanReply(event) {
    event.preventDefault();
    if (!state.selected) return;
    const body = $('#humanReplyText').value.trim();
    if (!body) return;
    const button = $('#humanReplySend'); button.disabled = true; clearError();
    try {
      await request(`/operator/conversations/${encodeURIComponent(state.selected)}/messages`, {
        method: 'POST', body: JSON.stringify({ body, client_message_id: crypto.randomUUID() }),
      });
      $('#humanReplyText').value = '';
      await connect();
    } catch (error) { showError(error.message); }
    finally { button.disabled = false; }
  }

  async function resetSandbox() {
    if (!window.confirm('Clear all local conversations, approvals, runs, mock orders and call history?')) return;
    const button = $('#resetSandbox'); button.disabled = true; clearError();
    try {
      await request('/sandbox/reset', { method: 'POST' });
      state.selected = null;
      for (const key of Object.keys(localStorage)) {
        if (key === 'picolo_active_conversation' || key.startsWith('picolo_conversation_token_')) localStorage.removeItem(key);
      }
      $('#emptyDetail').classList.remove('hidden'); $('#detail').classList.add('hidden');
      $('#emptyDetail h2').textContent = 'Choose a conversation';
      $('#emptyDetail p').textContent = 'Review the customer transcript, evidence and action history, then take over an escalation to reply.';
      $('#customerContext').replaceChildren(el('p', 'quiet', 'Select a conversation to view verified customer and order details.'));
      await connect();
    } catch (error) { showError(error.message); }
    finally { button.disabled = false; }
  }

  $('#connect').addEventListener('click', connect); $('#refresh').addEventListener('click', connect);
  $('#conversationSearch').addEventListener('input', event => { state.search = event.currentTarget.value; renderInbox(); });
  document.querySelectorAll('[data-inbox-filter]').forEach(button => button.addEventListener('click', () => {
    state.inboxFilter = button.dataset.inboxFilter;
    document.querySelectorAll('[data-inbox-filter]').forEach(item => {
      const active = item === button;
      item.classList.toggle('active', active); item.setAttribute('aria-pressed', String(active));
    });
    renderInbox();
  }));
  $('#resetSandbox').addEventListener('click', resetSandbox);
  $('#takeoverButton').addEventListener('click', takeOver);
  $('#humanReplyForm').addEventListener('submit', sendHumanReply);
  connect();
})();
