(() => {
  'use strict';
  const $ = (s, root = document) => root.querySelector(s);
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = String(text); return n; };
  const state = { products: [], category: 'All', conversationId: localStorage.getItem('picolo_active_conversation'),
    token: null, customer: null, status: null, pendingRetry: null, polling: null, selectedProduct: null,
    cart: [], checkoutRequestId: null, placedOrder: null, checkoutAuthPending: false,
    accountToken: localStorage.getItem('picolo_account_token'), account: null, accountLoadSeq: 0 };
  const tokenKey = id => `picolo_conversation_token_${id}`;
  const toast = message => { const box = $('#toast'); box.textContent = message; box.classList.remove('hidden'); setTimeout(() => box.classList.add('hidden'), 2600); };

  function setAuthMode(mode) {
    const register = mode === 'register';
    const sourceEmail = $(register ? '#accountLoginForm [name="email"]' : '#accountRegisterForm [name="email"]');
    const targetEmail = $(register ? '#accountRegisterForm [name="email"]' : '#accountLoginForm [name="email"]');
    if (sourceEmail.value.trim()) targetEmail.value = sourceEmail.value;
    $('#accountLoginForm').classList.toggle('hidden', register);
    $('#accountRegisterForm').classList.toggle('hidden', !register);
    $('#showLoginAccount').classList.toggle('active', !register);
    $('#showRegisterAccount').classList.toggle('active', register);
    $('#showLoginAccount').setAttribute('aria-selected', String(!register));
    $('#showRegisterAccount').setAttribute('aria-selected', String(register));
    $('#authError').textContent = '';
  }

  function showCheckoutAccount() {
    state.checkoutAuthPending = true;
    $('#accountPanel').classList.add('hidden');
    $('#authPanel').classList.remove('hidden');
    setAuthMode('login');
    $('#authError').textContent = 'Log in or create an account to continue with your bag.';
    $('#accountLoginForm [name="email"]').focus();
  }

  async function api(path, options = {}, token = state.token) {
    const headers = new Headers(options.headers || {});
    if (options.body && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
    if (token) headers.set('X-Conversation-Token', token);
    if (state.accountToken) headers.set('Authorization', `Bearer ${state.accountToken}`);
    const response = await fetch(path, { ...options, headers });
    let body = {};
    try { body = await response.json(); } catch { /* response may be empty */ }
    if (response.status === 401 && state.accountToken
        && (path.startsWith('/account/') || path === '/conversations')) {
      state.accountToken = null; state.account = null;
      localStorage.removeItem('picolo_account_token'); renderCart();
      $('#authModeSwitch').classList.remove('hidden'); setAuthMode('login');
      $('#accountLogout').classList.add('hidden'); $('#accountOrders').replaceChildren();
      $('#authError').textContent = 'Your sign-in session expired. Log in again; your account and password are unchanged.';
      $('#authPanel').classList.remove('hidden');
    }
    if (!response.ok) throw new Error(body.detail || `The request could not be completed (${response.status}).`);
    return body;
  }

  function money(cents) { return new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' }).format((cents || 0) / 100); }

  function renderCart() {
    $('#bagCount').textContent = String(state.cart.reduce((sum, item) => sum + item.quantity, 0));
    const signedIn = Boolean(state.accountToken);
    $('#checkoutAuthPrompt').classList.toggle('hidden', signedIn);
    $('#placeOrder').classList.toggle('hidden', !signedIn);
    $('#checkoutAccount').classList.toggle('hidden', !signedIn);
    $('#checkoutAccount').textContent = signedIn
      ? `Ordering as ${state.account?.email || 'your signed-in account'}. Your order will be saved to your account.` : '';
    const contents = $('#cartContents'); contents.replaceChildren();
    $('#checkoutError').textContent = '';
    if (!state.cart.length) {
      contents.append(el('p', 'quiet', state.placedOrder ? 'Your bag is empty.' : 'Your bag is empty. Add a product to get started.'));
      $('#checkoutForm').classList.add('hidden');
      return;
    }
    state.placedOrder = null; $('#checkoutResult').classList.add('hidden'); $('#checkoutForm').classList.remove('hidden');
    let total = 0;
    state.cart.forEach(item => {
      total += item.product.price_cents * item.quantity;
      const row = el('article', 'cart-item');
      const image = el('img'); image.src = item.product.image; image.alt = '';
      const detail = el('div', 'cart-item-detail'); detail.append(el('strong', '', item.product.name),
        el('span', 'quiet', `${money(item.product.price_cents)} each`));
      const controls = el('div', 'cart-controls');
      const minus = el('button', 'quantity-button', '−'); minus.type = 'button';
      minus.setAttribute('aria-label', `Remove one ${item.product.name}`);
      minus.addEventListener('click', () => changeQuantity(item.product.id, -1));
      const quantity = el('span', '', String(item.quantity));
      const plus = el('button', 'quantity-button', '+'); plus.type = 'button';
      plus.setAttribute('aria-label', `Add one ${item.product.name}`);
      plus.addEventListener('click', () => changeQuantity(item.product.id, 1));
      controls.append(minus, quantity, plus); row.append(image, detail, controls); contents.append(row);
    });
    contents.append(el('div', 'cart-total', `Total · ${money(total)}`));
  }

  function changeQuantity(productId, delta) {
    const item = state.cart.find(entry => entry.product.id === productId);
    if (!item) return;
    item.quantity = Math.min(5, item.quantity + delta);
    if (item.quantity <= 0) state.cart = state.cart.filter(entry => entry !== item);
    renderCart();
  }

  function addToCart(product) {
    const existing = state.cart.find(item => item.product.id === product.id);
    if (existing) existing.quantity = Math.min(5, existing.quantity + 1);
    else state.cart.push({ product, quantity: 1 });
    state.placedOrder = null; renderCart();
    toast(`${product.name} added to your bag.`);
  }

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
        const add = el('button', 'button outline add-to-bag', 'Add to bag'); add.type = 'button';
        add.addEventListener('click', () => addToCart(product));
        card.append(imageBox, meta, el('p', 'product-colour', `Colour · ${product.color}`), add); target.append(card);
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

  async function placeOrder(event) {
    event.preventDefault();
    if (!state.cart.length) return;
    if (!state.accountToken) {
      $('#checkoutError').textContent = 'Log in or create an account before placing your order.';
      showCheckoutAccount();
      return;
    }
    const button = $('#placeOrder'); button.disabled = true; $('#checkoutError').textContent = '';
    state.checkoutRequestId ||= crypto.randomUUID();
    try {
      if (!state.account?.email) state.account = await api('/account/profile', {}, null);
      const customerEmail = state.account.email;
      const customerName = [state.account.first_name, state.account.last_name].filter(Boolean).join(' ') || customerEmail;
      const result = await api('/checkout', { method: 'POST', headers: { 'Idempotency-Key': state.checkoutRequestId },
        body: JSON.stringify({ customer_name: customerName,
          email: customerEmail,
          items: state.cart.map(item => ({ product_id: item.product.id, quantity: item.quantity })) }) }, null);
      state.placedOrder = result.order; state.cart = []; state.checkoutRequestId = null; renderCart();
      $('#checkoutForm').classList.add('hidden'); $('#checkoutResult').classList.remove('hidden');
      $('#placedOrderTitle').textContent = `Order #${result.order.id} placed`;
      $('#placedOrderDetail').textContent = `${money(result.order.total_price_cents)} · payment simulated · ${result.order.line_items.map(item => `${item.name} × ${item.quantity}`).join(', ')}`;
      $('#bagCount').textContent = '0';
      if (state.accountToken) await loadAccountOrders();
    } catch (error) { $('#checkoutError').textContent = error.message; }
    finally { button.disabled = false; }
  }

  async function askAboutPlacedOrder() {
    if (!state.placedOrder) return;
    const order = state.placedOrder;
    try {
      await createConversation(state.accountToken ? { order_id: order.id } : { email: order.email, order_id: order.id });
      $('#cartPanel').classList.add('hidden'); openChat();
      $('#chatInput').placeholder = `Ask Picolo about order #${order.id}`;
      $('#chatInput').focus();
    } catch (error) { $('#checkoutError').textContent = error.message; }
  }

  async function openChat() {
    $('#chatPanel').classList.remove('hidden'); $('#chatLauncher').setAttribute('aria-expanded', 'true');
    if (state.conversationId && !state.token) await restoreConversation();
    if (!state.conversationId && state.accountToken) {
      $('#chatIdentity').classList.add('hidden');
      try { await createConversation({}); }
      catch (error) { showChatError(error.message); }
    } else if (!state.conversationId) $('#chatIdentity').classList.remove('hidden');
    $('#chatClose').focus();
  }

  async function startNewChat() {
    state.conversationId = null; state.token = null; state.customer = null; state.status = null;
    localStorage.removeItem('picolo_active_conversation');
    $('#newChat').classList.add('hidden');
    $('#chatOrderContext').classList.add('hidden');
    $('#transcript').replaceChildren(); $('#transcript').classList.add('hidden');
    $('#chatForm').classList.add('hidden'); $('#chatError').classList.add('hidden');
    $('#chatIdentity').classList.toggle('hidden', Boolean(state.accountToken));
    $('#chatIdentityForm').reset();
    if (!state.accountToken) return;
    try { await createConversation({}); }
    catch (error) { showChatError(error.message); }
  }

  function closeChat() { $('#chatPanel').classList.add('hidden'); $('#chatLauncher').setAttribute('aria-expanded', 'false'); $('#chatLauncher').focus(); }

  function saveConversation(record, token, customer) {
    state.conversationId = record.id; state.token = token; state.customer = customer || null; state.status = record.status;
    localStorage.setItem('picolo_active_conversation', record.id);
    localStorage.setItem(tokenKey(record.id), token);
    $('#newChat').classList.remove('hidden');
    if (customer) $('#accountLabel').textContent = customer.first_name || 'My account';
  }

  function showOrderContext(order) {
    const box = $('#chatOrderContext'); box.replaceChildren();
    if (!order) { box.classList.add('hidden'); return; }
    box.append(el('strong', '', `Looking at order #${order.id}`));
    const lineNames = (order.line_items || []).map(item => `${item.name} x ${item.quantity}`).join(', ');
    const cancelled = order.cancelled || order.status === 'cancelled';
    const status = cancelled ? 'cancelled' : `${order.fulfillment_status || 'Order'} / ${order.tracking_status || 'status available'}`;
    box.append(el('span', '', `${status}${lineNames ? ` - ${lineNames}` : ''}`));
    box.classList.remove('hidden');
  }

  async function createConversation(payload) {
    const result = await api('/conversations', { method: 'POST', body: JSON.stringify(payload) }, null);
    Object.entries(result.access_tokens || {}).forEach(([id, token]) => localStorage.setItem(tokenKey(id), token));
    saveConversation(result.conversation, result.access_token, result.customer);
    showOrderContext(result.order_context);
    $('#chatIdentity').classList.add('hidden');
    $('#transcript').classList.remove('hidden'); $('#chatForm').classList.remove('hidden');
    renderTranscript(result.conversation.messages || []);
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
      $('#newChat').classList.remove('hidden');
      $('#chatIdentity').classList.add('hidden');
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

  async function loadAccountOrders() {
    const box = $('#accountOrders'); box.replaceChildren();
    if (!state.accountToken) return;
    const requestId = ++state.accountLoadSeq;
    try {
      const [profile, orders] = await Promise.all([api('/account/profile', {}, null), api('/account/orders', {}, null)]);
      if (requestId !== state.accountLoadSeq || !state.accountToken) return;
      state.account = profile;
      renderCart();
      $('#accountLabel').textContent = profile.first_name || 'My account';
      $('#authModeSwitch').classList.add('hidden');
      $('#accountLoginForm').classList.add('hidden'); $('#accountRegisterForm').classList.add('hidden');
      $('#accountLogout').classList.remove('hidden');
      box.append(el('h3', '', `${profile.first_name || 'Your'} orders`));
      if (!orders.length) box.append(el('p', 'quiet', 'No orders yet. Your next order will appear here.'));
      if (orders.length) {
        const wrap = el('div', 'account-orders-wrap'); const table = document.createElement('table'); table.className = 'account-orders-table';
        const head = document.createElement('thead'); const header = document.createElement('tr');
        ['Order ID', 'Product', 'Quantity', 'Cost', 'Status', 'Support'].forEach(label => { const th = document.createElement('th'); th.textContent = label; header.append(th); });
        head.append(header); table.append(head); const body = document.createElement('tbody');
        orders.forEach(order => {
          const status = String(order.status || order.tracking_status || order.fulfillment_status || 'processing').replaceAll('_', ' ');
          (order.line_items || []).forEach((item, index) => {
            const row = document.createElement('tr');
            [index === 0 ? `#${order.id}` : '', item.name, item.quantity, money(item.price_cents * item.quantity), status].forEach(value => { const td = document.createElement('td'); td.textContent = String(value); row.append(td); });
            const supportCell = document.createElement('td');
            if (index === 0) {
              const support = el('button', 'text-link', 'Ask Picolo'); support.type = 'button';
              support.addEventListener('click', async () => {
                try { await createConversation({ order_id: order.id }); $('#authPanel').classList.add('hidden'); await openChat(); }
                catch (error) { $('#authError').textContent = error.message; }
              });
              supportCell.append(support);
            }
            row.append(supportCell); body.append(row);
          });
        });
        table.append(body); wrap.append(table); box.append(wrap);
      }
    } catch (error) {
      if (requestId !== state.accountLoadSeq) return;
      $('#authError').textContent = error.message;
      if (error.message.includes('session') || error.message.includes('log in')) {
        state.accountToken = null; localStorage.removeItem('picolo_account_token');
      }
    }
  }

  async function accountAuth(event, mode) {
    event.preventDefault(); const values = new FormData(event.currentTarget);
    const payload = { email: String(values.get('email')).trim(), password: String(values.get('password')) };
    if (mode === 'register') payload.name = String(values.get('name')).trim();
    $('#authError').textContent = '';
    try {
      const result = await api(`/account/${mode}`, { method: 'POST', body: JSON.stringify(payload) }, null);
      state.accountToken = result.access_token; state.account = result.customer;
      localStorage.setItem('picolo_account_token', state.accountToken);
      await loadAccountOrders();
      if (state.checkoutAuthPending) {
        state.checkoutAuthPending = false;
        $('#authPanel').classList.add('hidden');
        $('#cartPanel').classList.remove('hidden');
        $('#placeOrder').focus();
      }
    } catch (error) { $('#authError').textContent = error.message; }
  }

  async function resumeConversation(id) {
    const token = localStorage.getItem(tokenKey(id));
    if (!token) { toast('Please verify this order again to reopen its support history.'); return; }
    state.conversationId = id; state.token = token; localStorage.setItem('picolo_active_conversation', id);
    openChat(); await restoreConversation();
  }

  $('#chatLauncher').addEventListener('click', openChat);
  $('#bagButton').addEventListener('click', () => { renderCart(); $('#cartPanel').classList.remove('hidden'); });
  $('#checkoutSignIn').addEventListener('click', showCheckoutAccount);
  $('#checkoutForm').addEventListener('submit', placeOrder);
  $('#askAboutOrder').addEventListener('click', askAboutPlacedOrder);
  $('#addDetailToBag').addEventListener('click', () => {
    if (state.selectedProduct) addToCart(state.selectedProduct);
    $('#productDialog').classList.add('hidden');
  });
  $('#supportButton').addEventListener('click', openChat); $('#storyChat').addEventListener('click', openChat);
  $('#chatClose').addEventListener('click', closeChat);
  $('#newChat').addEventListener('click', startNewChat);
  $('#chatOrders').addEventListener('click', () => {
    if (state.accountToken) { $('#authPanel').classList.remove('hidden'); loadAccountOrders(); }
    else { $('#accountPanel').classList.remove('hidden'); loadWorkspace(); }
  });
  $('#accountButton').addEventListener('click', () => { $('#authPanel').classList.remove('hidden'); loadAccountOrders(); });
  $('#ordersLink').addEventListener('click', () => {
    if (state.accountToken) { $('#authPanel').classList.remove('hidden'); loadAccountOrders(); }
    else { $('#accountPanel').classList.remove('hidden'); loadWorkspace(); }
  });
  $('#guestForm').addEventListener('submit', event => { event.preventDefault(); verifyGuest(event.currentTarget); });
  $('#accountLoginForm').addEventListener('submit', event => accountAuth(event, 'login'));
  $('#accountRegisterForm').addEventListener('submit', event => accountAuth(event, 'register'));
  $('#showLoginAccount').addEventListener('click', () => setAuthMode('login'));
  $('#showRegisterAccount').addEventListener('click', () => setAuthMode('register'));
  $('#accountLogout').addEventListener('click', () => {
    state.accountToken = null; state.account = null; localStorage.removeItem('picolo_account_token'); renderCart();
    $('#authModeSwitch').classList.remove('hidden'); setAuthMode('login');
    $('#accountLogout').classList.add('hidden'); $('#accountOrders').replaceChildren(); $('#accountLabel').textContent = 'Your account';
  });
  $('#chatIdentityForm').addEventListener('submit', async event => {
    event.preventDefault(); const values = new FormData(event.currentTarget); $('#chatError').classList.add('hidden');
    try { await createConversation({ email: String(values.get('email')).trim(), order_id: Number(values.get('order_id')) }); }
    catch (error) { showChatError(error.message); }
  });
  $('#chatForm').addEventListener('submit', event => { event.preventDefault(); sendMessage(); });
  $('#retryMessage').addEventListener('click', () => { if (state.pendingRetry) sendMessage(state.pendingRetry.body, state.pendingRetry.requestId); });
  $('#chatInput').addEventListener('keydown', event => { if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); $('#chatForm').requestSubmit(); } });
  $('#askProduct').addEventListener('click', () => { const name = state.selectedProduct?.name || 'that product'; $('#productDialog').classList.add('hidden'); openChat(); $('#chatInput').value = `Could you tell me more about ${name}?`; $('#chatInput').focus(); });
  document.querySelectorAll('[data-close="product"]').forEach(button => button.addEventListener('click', () => $('#productDialog').classList.add('hidden')));
  document.querySelectorAll('[data-close="account"]').forEach(button => button.addEventListener('click', () => $('#accountPanel').classList.add('hidden')));
  document.querySelectorAll('[data-close="auth"]').forEach(button => button.addEventListener('click', () => $('#authPanel').classList.add('hidden')));
  document.querySelectorAll('[data-close="cart"]').forEach(button => button.addEventListener('click', () => $('#cartPanel').classList.add('hidden')));
  $('#productDialog').addEventListener('click', event => { if (event.target === $('#productDialog')) $('#productDialog').classList.add('hidden'); });

  loadCatalog(); if (state.accountToken) loadAccountOrders();
  restoreConversation().then(restored => { if (restored) openChat(); else if (!state.accountToken) $('#chatIdentity').classList.remove('hidden'); });
})();
