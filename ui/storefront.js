(() => {
  'use strict';
  const $ = (s, root = document) => root.querySelector(s);
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = String(text); return n; };
  const state = { products: [], category: 'All', conversationId: localStorage.getItem('picolo_active_conversation'),
    token: null, customer: null, status: null, pendingRetry: null, polling: null, selectedProduct: null };
  const tokenKey = id => `picolo_conversation_token_${id}`;
  const toast = message => { const box = $('#toast'); box.textContent = message; box.classList.remove('hidden'); setTimeout(() => box.classList.add('hidden'), 2600); };

  async function api(path, options = {}, token = state.token) {
    const headers = new Headers(options.headers || {});
    if (options.body && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
    if (token) headers.set('X-Conversation-Token', token);
    const response = await fetch(path, { ...options, headers });
    let body = {};
    try { body = await response.json(); } catch { /* response may be empty */ }
    if (!response.ok) throw new Error(body.detail || `The request could not be completed (${response.status}).`);
    return body;
  }

  function money(cents) { return new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' }).format((cents || 0) / 100); }

  async function loadCatalog() {
    const target = $('#catalog');
    try {
      state.products = await api('/catalog');
      const categories = ['All', ...new Set(state.products.map(p => p.category))];
      const row = $('#categories'); row.replaceChildren();
      categories.forEach(category => {
        const button = el('button', `category-button${category === state.category ? ' active' : ''}`, category);
        button.type = 'button'; button.addEventListener('click', () => { state.category = category; loadCatalog(); }); row.append(button);
      });
      const products = state.category === 'All' ? state.products : state.products.filter(p => p.category === state.category);
      target.replaceChildren();
      products.forEach(product => {
        const card = el('article', 'product-card');
        const imageBox = el('div', 'product-image'); imageBox.tabIndex = 0; imageBox.setAttribute('role', 'button');
        imageBox.setAttribute('aria-label', `View ${product.name}`);
        const img = el('img'); img.src = product.image; img.alt = `${product.name} in ${product.color}`; img.loading = 'lazy';
        const view = el('button', 'quick-view', 'View details'); view.type = 'button';
        imageBox.append(img, view); imageBox.addEventListener('click', () => showProduct(product));
        imageBox.addEventListener('keydown', event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); showProduct(product); } });
        const meta = el('div', 'product-meta'); const name = el('div');
        name.append(el('p', 'product-name', product.name), el('p', 'product-category', product.category));
        meta.append(name, el('span', 'product-price', money(product.price_cents)));
        card.append(imageBox, meta, el('p', 'product-colour', `Colour · ${product.color}`)); target.append(card);
      });
    } catch (error) { target.replaceChildren(el('p', 'quiet', `The collection could not load. ${error.message}`)); }
  }

  function showProduct(product) {
    state.selectedProduct = product;
    $('#detailImage').src = product.image; $('#detailImage').alt = product.name;
    $('#detailName').textContent = product.name; $('#detailCategory').textContent = product.category.toUpperCase();
    $('#detailPrice').textContent = money(product.price_cents); $('#detailDescription').textContent = product.description;
    $('#productDialog').classList.remove('hidden'); $('#askProduct').focus();
  }

  function openChat() {
    $('#chatPanel').classList.remove('hidden'); $('#chatLauncher').setAttribute('aria-expanded', 'true');
    if (!state.conversationId) $('#chatIdentity').classList.remove('hidden');
    $('#chatClose').focus();
  }
  function closeChat() { $('#chatPanel').classList.add('hidden'); $('#chatLauncher').setAttribute('aria-expanded', 'false'); $('#chatLauncher').focus(); }

  function saveConversation(record, token, customer) {
    state.conversationId = record.id; state.token = token; state.customer = customer || null; state.status = record.status;
    localStorage.setItem('picolo_active_conversation', record.id);
    localStorage.setItem(tokenKey(record.id), token);
    if (customer) $('#accountLabel').textContent = customer.first_name || 'My account';
  }

  function showOrderContext(order) {
    const box = $('#chatOrderContext'); box.replaceChildren();
    if (!order) { box.classList.add('hidden'); return; }
    box.append(el('strong', '', `Looking at order #${order.id}`));
    const lineNames = (order.line_items || []).map(item => `${item.name} × ${item.quantity}`).join(', ');
    box.append(el('span', '', `${order.fulfillment_status || 'Order'} · ${order.tracking_status || 'status available'}${lineNames ? ` · ${lineNames}` : ''}`));
    box.classList.remove('hidden');
  }

  async function createConversation(payload) {
    const result = await api('/conversations', { method: 'POST', body: JSON.stringify(payload) }, null);
    Object.entries(result.access_tokens || {}).forEach(([id, token]) => localStorage.setItem(tokenKey(id), token));
    saveConversation(result.conversation, result.access_token, result.customer);
    showOrderContext(result.order_context);
    $('#demoPrompts').classList.add('hidden'); $('#chatIdentity').classList.add('hidden');
    $('#transcript').classList.remove('hidden'); $('#chatForm').classList.remove('hidden');
    $('#transcript').replaceChildren();
    return result.conversation;
  }

  function actionCard(action) {
    if (!action) return null;
    const card = el('div', `action-card ${action.status || ''}`);
    card.append(el('strong', '', action.label || 'Request status'));
    if (action.detail) card.append(el('p', '', action.detail));
    return card;
  }

  function renderTranscript(messages) {
    const transcript = $('#transcript'); transcript.replaceChildren();
    messages.forEach(message => {
      const bubble = el('div', `message${message.role === 'user' ? ' user' : ''}`, message.body);
      bubble.append(el('time', 'message-time', new Date(message.created_at).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })));
      transcript.append(bubble);
      const card = actionCard(message.action); if (card) transcript.append(card);
    });
    transcript.scrollTop = transcript.scrollHeight;
  }

  async function restoreConversation() {
    if (!state.conversationId) return false;
    state.token = localStorage.getItem(tokenKey(state.conversationId));
    if (!state.token) { localStorage.removeItem('picolo_active_conversation'); state.conversationId = null; return false; }
    try {
      const conversation = await api(`/conversations/${encodeURIComponent(state.conversationId)}`);
      $('#demoPrompts').classList.add('hidden'); $('#chatIdentity').classList.add('hidden');
      $('#transcript').classList.remove('hidden'); $('#chatForm').classList.remove('hidden');
      state.status = conversation.status; renderTranscript(conversation.messages); beginPolling(conversation.status);
      if (conversation.customer_id) {
        const workspace = await api(`/customers/${conversation.customer_id}/workspace?conversation_id=${encodeURIComponent(state.conversationId)}`);
        showOrderContext(workspace.orders.find(order => order.id === conversation.order_id));
      }
      return true;
    } catch {
      localStorage.removeItem('picolo_active_conversation'); localStorage.removeItem(tokenKey(state.conversationId));
      state.conversationId = null; state.token = null; return false;
    }
  }

  async function refreshConversation() {
    if (!state.conversationId || !state.token) return;
    try {
      const conversation = await api(`/conversations/${encodeURIComponent(state.conversationId)}`);
      state.status = conversation.status; renderTranscript(conversation.messages); beginPolling(conversation.status);
    } catch { /* retain the visible transcript while transiently offline */ }
  }

  function beginPolling(status) {
    if (state.polling) clearInterval(state.polling);
    if (['pending', 'escalated', 'human_owned'].includes(status)) state.polling = setInterval(refreshConversation, 4000);
  }

  async function startDemo(ticketId, text) {
    openChat(); $('#chatError').classList.add('hidden');
    try {
      await createConversation({ demo_ticket_id: Number(ticketId) });
      await sendMessage(text);
    } catch (error) { showChatError(error.message); }
  }

  function showChatError(message) {
    $('#chatErrorText').textContent = message; $('#chatError').classList.remove('hidden');
  }

  async function sendMessage(text, requestId = crypto.randomUUID()) {
    if (!state.conversationId || !state.token) { $('#chatIdentity').classList.remove('hidden'); return; }
    const body = String(text || $('#chatInput').value).trim();
    if (!body) return;
    state.pendingRetry = { body, requestId };
    $('#chatError').classList.add('hidden'); $('#sendButton').disabled = true;
    $('#chatForm').classList.add('sending');
    const progress = ['escalated', 'human_owned'].includes(state.status)
      ? 'Sending your message to your support specialist...' : 'Picolo is checking your order...';
    const temporary = el('div', 'typing', progress); $('#transcript').append(temporary);
    try {
      await api(`/conversations/${encodeURIComponent(state.conversationId)}/messages`, {
        method: 'POST', body: JSON.stringify({ body, client_message_id: requestId }),
      });
      state.pendingRetry = null; $('#chatInput').value = ''; await refreshConversation();
    } catch (error) {
      temporary.remove(); showChatError(error.message);
    } finally { $('#sendButton').disabled = false; $('#chatForm').classList.remove('sending'); }
  }

  async function verifyGuest(form) {
    const values = new FormData(form);
    const email = String(values.get('email') || '').trim(); const orderId = Number(values.get('order_id'));
    $('#accountError').textContent = '';
    try {
      await createConversation({ email, order_id: orderId });
      $('#accountPanel').classList.remove('hidden'); await loadWorkspace(); toast('Your order was verified.');
    } catch (error) { $('#accountError').textContent = error.message; }
  }

  async function loadWorkspace() {
    if (!state.conversationId || !state.token) { $('#workspace').classList.add('hidden'); return; }
    try {
      const current = await api(`/conversations/${encodeURIComponent(state.conversationId)}`);
      if (!current.customer_id) { $('#workspace').replaceChildren(el('p', 'quiet', 'This guest conversation has no verified customer profile.')); $('#workspace').classList.remove('hidden'); return; }
      const data = await api(`/customers/${current.customer_id}/workspace?conversation_id=${encodeURIComponent(state.conversationId)}`);
      const box = $('#workspace'); box.replaceChildren(el('h3', '', `Hi, ${data.customer.first_name}`), el('p', 'quiet', `${data.orders.length} recent orders · your conversations are saved here.`));
      data.orders.slice(0, 5).forEach(order => {
        const card = el('article', 'workspace-order'); card.append(el('h4', '', `Order #${order.id} · ${money(order.total_price_cents)}`));
        card.append(el('p', '', `${order.fulfillment_status} · ${order.tracking_status || 'status unavailable'}`));
        (order.line_items || []).forEach(item => { const line = el('div', 'workspace-item'); const image = el('img'); image.src = item.image; image.alt = ''; line.append(image, el('span', '', `${item.name} × ${item.quantity}`)); card.append(line); }); box.append(card);
      });
      const prior = el('div'); prior.append(el('h3', '', 'Support conversations'));
      data.conversations.forEach(item => { const button = el('button', 'text-link', `Order #${item.order_id || '—'} · ${item.status} · Continue`); button.type = 'button'; button.addEventListener('click', () => resumeConversation(item.id)); prior.append(button); });
      box.append(prior); box.classList.remove('hidden');
    } catch (error) { $('#accountError').textContent = error.message; }
  }

  async function resumeConversation(id) {
    const token = localStorage.getItem(tokenKey(id));
    if (!token) { toast('Please verify this order again to reopen its support history.'); return; }
    state.conversationId = id; state.token = token; localStorage.setItem('picolo_active_conversation', id);
    openChat(); await restoreConversation();
  }

  $('#chatLauncher').addEventListener('click', openChat);
  $('#supportButton').addEventListener('click', openChat); $('#storyChat').addEventListener('click', openChat);
  $('#chatClose').addEventListener('click', closeChat);
  $('#chatOrders').addEventListener('click', () => { $('#accountPanel').classList.remove('hidden'); loadWorkspace(); });
  $('#accountButton').addEventListener('click', () => { $('#accountPanel').classList.remove('hidden'); loadWorkspace(); });
  $('#ordersLink').addEventListener('click', () => { $('#accountPanel').classList.remove('hidden'); loadWorkspace(); });
  $('#guestForm').addEventListener('submit', event => { event.preventDefault(); verifyGuest(event.currentTarget); });
  $('#chatIdentityForm').addEventListener('submit', async event => {
    event.preventDefault(); const values = new FormData(event.currentTarget); $('#chatError').classList.add('hidden');
    try { await createConversation({ email: String(values.get('email')).trim(), order_id: Number(values.get('order_id')) }); }
    catch (error) { showChatError(error.message); }
  });
  $('#chatForm').addEventListener('submit', event => { event.preventDefault(); sendMessage(); });
  $('#retryMessage').addEventListener('click', () => { if (state.pendingRetry) sendMessage(state.pendingRetry.body, state.pendingRetry.requestId); });
  document.querySelectorAll('[data-demo]').forEach(button => button.addEventListener('click', () => {
    const prompts = { '5902': 'My order was delivered two days ago. Could you help me with a refund?',
      '5901': 'Please cancel my unfulfilled order. What can you do?',
      '5903': 'I need a refund for my order. Can you help me check it?' };
    startDemo(button.dataset.demo, prompts[button.dataset.demo]);
  }));
  $('#chatInput').addEventListener('keydown', event => { if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); $('#chatForm').requestSubmit(); } });
  $('#askProduct').addEventListener('click', () => { const name = state.selectedProduct?.name || 'that product'; $('#productDialog').classList.add('hidden'); openChat(); $('#chatInput').value = `Could you tell me more about ${name}?`; $('#chatInput').focus(); });
  document.querySelectorAll('[data-close="product"]').forEach(button => button.addEventListener('click', () => $('#productDialog').classList.add('hidden')));
  document.querySelectorAll('[data-close="account"]').forEach(button => button.addEventListener('click', () => $('#accountPanel').classList.add('hidden')));
  $('#productDialog').addEventListener('click', event => { if (event.target === $('#productDialog')) $('#productDialog').classList.add('hidden'); });

  loadCatalog(); restoreConversation().then(restored => { if (restored) openChat(); else $('#chatIdentity').classList.remove('hidden'); });
})();
