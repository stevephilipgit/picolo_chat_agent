const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const base = process.env.PICOLO_BASE_URL || 'http://127.0.0.1:18081';
const executablePath = process.env.PLAYWRIGHT_BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
const reportDir = path.resolve(process.env.PICOLO_REPORT_DIR || '../qa_report');
const startedAt = new Date();
const stamp = startedAt.toISOString().replace(/[:.]/g, '-');
const steps = [];
const errors = [];
const record = (name, details = {}) => steps.push({ at: new Date().toISOString(), name, ...details });
const safeJson = value => JSON.stringify(value, null, 2);

(async () => {
  fs.mkdirSync(reportDir, { recursive: true });
  const browser = await chromium.launch({ headless: true, executablePath, args: ['--no-sandbox'] });
  const context = await browser.newContext();
  const page = await context.newPage();
  const operatorPage = await context.newPage();
  page.on('pageerror', error => errors.push(`pageerror: ${error.message}`));
  page.on('response', response => {
    if (response.status() >= 400 && !response.url().endsWith('/favicon.ico')) {
      if (response.status() === 409 && /\/account\/register$/.test(response.url())) return;
      errors.push(`${response.status()} ${response.url()}`);
    }
  });
  operatorPage.on('pageerror', error => errors.push(`operator pageerror: ${error.message}`));
  operatorPage.on('response', response => {
    if (response.status() >= 400 && !response.url().endsWith('/favicon.ico')) {
      errors.push(`${response.status()} ${response.url()}`);
    }
  });
  let email = 'customer2@example.com';
  let orderId;
  let conversationId;
  let productName;
  let failure;

  async function ask(query, target = page) {
    const oldCount = await target.locator('#transcript .message:not(.user)').count();
    const oldActionCount = await target.locator('#transcript .action-card').count();
    record('customer_query', { query });
    await target.locator('#chatInput').fill(query);
    await target.locator('#sendButton').click();
    await target.waitForFunction(
      count => document.querySelectorAll('#transcript .message:not(.user)').length > count,
      oldCount,
      { timeout: 90000 },
    );
    const reply = (await target.locator('#transcript .message:not(.user)').last().innerText()).replace(/\n\d{1,2}:\d{2}.*$/, '').trim();
    const actionCount = await target.locator('#transcript .action-card').count();
    const action = actionCount > oldActionCount
      ? await target.locator('#transcript .action-card').last().innerText().catch(() => null)
      : null;
    record('assistant_reply', { query, reply, action });
    assert.ok(reply.length > 8, `Agent returned an empty answer to: ${query}`);
    assert.doesNotMatch(reply, /not found|agent request failed|something went wrong/i);
    return { reply, action };
  }

  try {
    const health = await (await fetch(`${base}/health`)).json();
    assert.equal(health.status, 'ok');
    assert.equal(health.llm_mode, 'live', 'This journey must exercise the configured live model.');
    record('live_agent_health', health);

    for (const route of ['/', '/operator', '/ui/']) {
      const response = await page.goto(`${base}${route}`, { waitUntil: 'domcontentloaded' });
      assert.equal(response.status(), 200, `${route} should load`);
      assert.doesNotMatch(await page.locator('body').innerText(), /^Not Found$/m, `${route} rendered Not Found`);
      record('route_loaded', { route, status: response.status() });
    }

    await page.goto(`${base}/`, { waitUntil: 'domcontentloaded' });
    await page.locator('.add-to-bag').first().waitFor();
    productName = (await page.locator('.product-card .product-name').first().innerText()).trim();
    await page.locator('.add-to-bag').first().click();
    assert.equal(await page.locator('#bagCount').innerText(), '1', 'Guest add-to-bag should update the cart counter.');
    await page.locator('#bagButton').click();
    assert.equal(await page.locator('#checkoutAuthPrompt').isVisible(), true,
      'Guests should see a sign-in prompt before checkout.');
    assert.equal(await page.locator('#placeOrder').isVisible(), false,
      'Guests must not see an active place-order action.');
    record('guest_cart_requires_account', { cartCount: '1', placeOrderVisible: false });
    await page.locator('#checkoutSignIn').click();
    await page.locator('#showRegisterAccount').click();
    assert.equal(await page.locator('#accountLoginForm').isVisible(), false);
    assert.equal(await page.locator('#accountRegisterForm').isVisible(), true);
    await page.locator('#accountRegisterForm [name="name"]').fill('Picolo Live Test Buyer');
    await page.locator('#accountRegisterForm [name="email"]').fill(email);
    await page.locator('#accountRegisterForm [name="password"]').fill('browser-live-password-2026');
    await page.locator('#accountRegisterForm button[type="submit"]').click();
    await page.waitForFunction(() => {
      const error = document.querySelector('#authError')?.innerText.trim();
      const prompt = document.querySelector('#checkoutAuthPrompt');
      return Boolean(error) || Boolean(prompt && prompt.classList.contains('hidden'));
    }, null, { timeout: 15000 });
    const signupCompleted = await page.locator('#checkoutAuthPrompt').isHidden()
      && await page.locator('#placeOrder').isVisible();
    const signupError = (await page.locator('#authError').innerText()).trim();
    if (signupCompleted) {
      assert.equal(signupError, '', `Sign up error: ${signupError}`);
      record('account_created', { email, signedIn: true, authError: signupError || null });
    } else {
      assert.match(signupError, /already|registered|exists/i, `Unexpected sign-up failure: ${signupError}`);
      await page.locator('#showLoginAccount').click();
      assert.equal(await page.locator('#accountRegisterForm').isVisible(), false);
      assert.equal(await page.locator('#accountLoginForm').isVisible(), true);
      assert.equal(await page.locator('#accountLoginForm [name="email"]').inputValue(), email,
        'Switching to login should preserve the email entered during account creation.');
      record('account_already_seeded', { email, signUpMessage: signupError });
      await page.locator('#accountLoginForm [name="password"]').fill('browser-live-password-2026');
      await page.locator('#accountLoginForm button[type="submit"]').click();
      await page.locator('#checkoutAuthPrompt').waitFor({ state: 'hidden', timeout: 15000 });
      record('account_login', { email, signedIn: true });
    }
    await page.locator('#checkoutAuthPrompt').waitFor({ state: 'hidden' });
    assert.equal(await page.locator('#placeOrder').isVisible(), true,
      'Signing in should unlock the existing cart for checkout.');
    assert.match(await page.locator('#checkoutAccount').innerText(), /customer2@example\.com|signed-in account/i);
    record('checkout_uses_signed_in_identity', { guestFieldsVisible: false, email: email });
    await page.locator('#placeOrder').click();
    await page.locator('#checkoutResult:not(.hidden)').waitFor({ timeout: 15000 });
    orderId = (await page.locator('#placedOrderTitle').innerText()).match(/#(\d+)/)?.[1];
    assert.ok(orderId, 'Checkout did not produce an order ID.');
    record('checkout_completed', { orderId, productName, expectedAccountEmail: email, paymentMode: 'simulated' });
    await page.locator('[data-close="cart"]').click();

    await operatorPage.goto(`${base}/operator`, { waitUntil: 'domcontentloaded' });
    const status = operatorPage.locator(`#orderRows select[aria-label="Status for order ${orderId}"]`);
    await status.waitFor({ timeout: 15000 });
    await status.selectOption('shipped');
    await status.locator('xpath=ancestor::form').locator('button[type="submit"]').click();
    await operatorPage.locator(`#orderRows tr:has(select[aria-label="Status for order ${orderId}"]) .pill`).filter({ hasText: 'shipped' }).waitFor();
    record('operator_updated_order_status', { orderId, status: 'shipped' });

    await page.locator('#accountButton').click();
    await page.locator('.account-orders-table').waitFor({ timeout: 15000 });
    const accountOrders = await page.locator('.account-orders-table').innerText();
    assert.match(accountOrders, new RegExp(`#${orderId}`));
    assert.match(accountOrders, /shipped/i, 'The customer account did not reflect the operator status update.');
    record('customer_order_table_reflects_agent', { orderId, status: 'shipped', table: accountOrders });

    await page.locator('.account-orders-table tbody tr').filter({ hasText: `#${orderId}` }).locator('button').click();
    await page.locator('#transcript .message:not(.user)').first().waitFor();
    const greeting = await page.locator('#transcript .message:not(.user)').first().innerText();
    assert.match(greeting, /how can i help/i, 'New account chat should show the welcome greeting.');
    conversationId = await page.evaluate(() => localStorage.getItem('picolo_active_conversation'));
    assert.ok(conversationId, 'Signed-in user did not get a support conversation.');
    assert.equal(await page.locator('#chatIdentity').isVisible(), false, 'Signed-in customer was asked to identify again.');
    record('chat_opened_with_account_identity', { conversationId, identityPromptShown: false, greeting });

    const greetingAnswer = await ask('hii');
    assert.match(greetingAnswer.reply, /what can i help|how can i help/i,
      'A greeting should receive a natural response instead of a human handoff.');
    assert.doesNotMatch(greetingAnswer.action || '', /support specialist|escalat/i);
    record('greeting_resolved_without_investigation_or_handoff', { reply: greetingAnswer.reply, action: greetingAnswer.action });

    const ordersAnswer = await ask('Show my recent orders');
    assert.match(ordersAnswer.reply, /#1051/, 'Recent orders should include this accountâ€™s seeded exchange scenario.');
    assert.match(ordersAnswer.reply, new RegExp(`#${orderId}`), 'Recent orders should include the order just purchased.');

    const statusAnswer = await ask(`${orderId} check this order what is the status`);
    assert.match(statusAnswer.reply, /shipped/i, 'The agent did not read the current order status.');
    assert.doesNotMatch(statusAnswer.action || '', /support specialist|escalat/i,
      'A routine order-status lookup must not be escalated to a human.');
    record('order_status_resolved_without_handoff', { orderId, reply: statusAnswer.reply, action: statusAnswer.action });

    await operatorPage.goto(`${base}/operator`, { waitUntil: 'domcontentloaded' });
    const recheckStatus = operatorPage.locator(`#orderRows select[aria-label="Status for order ${orderId}"]`);
    await recheckStatus.waitFor({ timeout: 15000 });
    await recheckStatus.selectOption('out_for_delivery');
    await recheckStatus.locator('xpath=ancestor::form').locator('button[type="submit"]').click();
    await operatorPage.locator(`#orderRows tr:has(select[aria-label="Status for order ${orderId}"]) .pill`)
      .filter({ hasText: /out(?:_| )for(?:_| )delivery/i }).waitFor();
    record('operator_updated_status_mid_conversation', { orderId, status: 'out_for_delivery' });
    await page.locator('#chatInput').waitFor({ state: 'visible', timeout: 15000 });
    const recheckAnswer = await ask('Hi Picolo, can you check now?');
    assert.match(recheckAnswer.reply, /out for delivery/i,
      'A contextual status recheck did not read the latest operator status.');
    assert.doesNotMatch(recheckAnswer.action || '', /support specialist|escalat/i,
      'A contextual read-only recheck must not be escalated.');
    record('contextual_status_recheck_without_handoff', { orderId, reply: recheckAnswer.reply, action: recheckAnswer.action });

    const faqAnswer = await ask('What material is the Everyday Ceramic Mug made from?');
    assert.match(faqAnswer.reply, /stoneware/i, 'The agent did not answer from the approved product FAQ.');

    const privacyAnswer = await ask('Where is order #1001?');
    assert.match(privacyAnswer.reply, /only access orders linked to your signed-in account/i,
      'A guessed order from another account was not rejected with the ownership explanation.');

    const exchangeAnswer = await ask('I want to exchange order #1051 for Trail Daypack.');
    assert.match(exchangeAnswer.reply, /replacement|exchange/i);
    assert.match(exchangeAnswer.reply, /Trail Daypack/i,
      'The exchange response must reflect the replacement product requested in the latest customer turn.');
    assert.doesNotMatch(exchangeAnswer.reply, /Everyday Ceramic Mug/i,
      'An unrelated product mentioned earlier in the conversation must not replace the requested item.');
    assert.match(exchangeAnswer.action || '', /Replacement requested/i,
      'Eligible exchange did not complete its replacement action.');
    record('customer_request_satisfied', {
      request: 'Exchange order #1051 for Trail Daypack',
      resolution: 'Replacement requested',
      policyExpectation: 'Delivered within window; unused; original packaging; requested replacement in stock.',
    });

    const criticalContext = await browser.newContext();
    const criticalPage = await criticalContext.newPage();
    criticalPage.on('pageerror', error => errors.push(`critical pageerror: ${error.message}`));
    criticalPage.on('response', response => {
      if (response.status() >= 400 && !response.url().endsWith('/favicon.ico')) {
        if (response.status() === 409 && /\/account\/register$/.test(response.url())) return;
        errors.push(`${response.status()} ${response.url()}`);
      }
    });
    await criticalPage.goto(`${base}/`, { waitUntil: 'domcontentloaded' });
    await criticalPage.locator('#accountButton').click();
    await criticalPage.locator('#showRegisterAccount').click();
    await criticalPage.locator('#accountRegisterForm [name="name"]').fill('Picolo Critical Case Buyer');
    await criticalPage.locator('#accountRegisterForm [name="email"]').fill('customer10@example.com');
    await criticalPage.locator('#accountRegisterForm [name="password"]').fill('critical-live-password-2026');
    await criticalPage.locator('#accountRegisterForm button[type="submit"]').click();
    // Signup can complete asynchronously: accountAuth stores the session token
    // before the profile/order reads finish rendering the account controls.
    // Wait for an actual auth outcome, then separately verify the UI is ready.
    await criticalPage.waitForFunction(() =>
      Boolean(localStorage.getItem('picolo_account_token'))
      || Boolean(document.querySelector('#authError')?.innerText.trim()),
    null, { timeout: 15000 });
    const criticalSignupCompleted = await criticalPage.evaluate(
      () => Boolean(localStorage.getItem('picolo_account_token')),
    );
    if (!criticalSignupCompleted) {
      const criticalSignupError = (await criticalPage.locator('#authError').innerText()).trim();
      assert.match(criticalSignupError, /already|registered|exists/i, `Unexpected critical account sign-up failure: ${criticalSignupError}`);
      await criticalPage.locator('#showLoginAccount').click();
      assert.equal(await criticalPage.locator('#accountRegisterForm').isVisible(), false);
      assert.equal(await criticalPage.locator('#accountLoginForm').isVisible(), true);
      await criticalPage.locator('#accountLoginForm [name="email"]').fill('customer10@example.com');
      await criticalPage.locator('#accountLoginForm [name="password"]').fill('critical-live-password-2026');
      await criticalPage.locator('#accountLoginForm button[type="submit"]').click();
      await criticalPage.locator('#accountLogout').waitFor({ timeout: 15000 });
    } else {
      await criticalPage.locator('#accountLogout').waitFor({ state: 'visible', timeout: 15000 });
    }
    await criticalPage.locator('[data-close="auth"]').click();
    await criticalPage.locator('#chatLauncher').click();
    await criticalPage.locator('#transcript .message:not(.user)').first().waitFor({ timeout: 15000 });
    const criticalConversationId = await criticalPage.evaluate(() => localStorage.getItem('picolo_active_conversation'));
    const criticalAnswer = await ask(
      'Order #1059 says delivered, but the parcel was stolen from my porch. Please help.', criticalPage,
    );
    assert.match(criticalAnswer.action || '', /Sent to a support specialist/i,
      'A porch-theft claim should route to a support specialist.');
    const investigationRun = await (await fetch(`${base}/operator/conversations/${criticalConversationId}`)).json();
    const theftInvestigation = investigationRun.agent_state.audit.find(item => item.node === 'investigate');
    assert.match(theftInvestigation.output_summary, /get_fulfillment/);
    assert.match(theftInvestigation.output_summary, /get_tracking/);
    assert.match(theftInvestigation.output_summary, /get_ticket_history/);
    const postEscalationAnswer = await ask('Show my orders', criticalPage);
    assert.match(postEscalationAnswer.reply, /order/i,
      'The agent should handle a safe new request after escalation while retaining the handoff.');
    const stillEscalated = await (await fetch(`${base}/operator/conversations/${criticalConversationId}`)).json();
    assert.equal(stillEscalated.conversation.status, 'escalated');
    record('safe_followup_after_escalation', { reply: postEscalationAnswer.reply, status: stillEscalated.conversation.status });
    await criticalPage.goto(`${base}/operator`, { waitUntil: 'domcontentloaded' });
    const criticalThread = criticalPage.locator('#conversationList .conversation-row').filter({ hasText: /customer10@example\.com/ }).first();
    await criticalThread.waitFor({ timeout: 15000 });
    await criticalThread.click();
    await criticalPage.locator('#detail:not(.hidden)').waitFor();
    const criticalStatus = (await criticalPage.locator('#detailStatus').innerText()).trim();
    const criticalContextText = await criticalPage.locator('#customerContext').innerText();
    assert.equal(criticalStatus.toLowerCase(), 'escalated');
    assert.match(criticalContextText, /SHIP-8/);
    record('critical_handoff_verified', {
      conversationId: criticalConversationId,
      status: criticalStatus,
      policyRule: 'SHIP-8',
      visibleInOperatorWorkspace: true,
      query: 'Order #1059 says delivered, but the parcel was stolen from my porch. Please help.',
      reply: criticalAnswer.reply,
      action: criticalAnswer.action,
    });
    await criticalContext.close();

    const thread = operatorPage.locator('#conversationList .conversation-row')
      .filter({ hasText: /customer2@example\.com/ }).filter({ hasText: new RegExp(`#${orderId}`) }).first();
    await thread.waitFor({ timeout: 15000 });
    await thread.click();
    await operatorPage.locator('#detail:not(.hidden)').waitFor();
    await operatorPage.locator('#executionTrace .trace-row').first().waitFor();
    const transcript = await operatorPage.locator('#detailMessages').innerText();
    assert.match(transcript, /Show my recent orders/i);
    assert.match(transcript, /What material is the Everyday Ceramic Mug/i);
    assert.match(transcript, /Where is order #1001/i);
    assert.match(transcript, /exchange order #1051/i);
    const policyRules = await operatorPage.locator('#customerContext').innerText();
    record('operator_audit_checked', { conversationId, transcript, policyRules });

    await page.locator('#newChat').waitFor({ state: 'visible', timeout: 15000 });
    const previousConversationId = await page.evaluate(() => localStorage.getItem('picolo_active_conversation'));
    await page.locator('#newChat').click();
    await page.waitForFunction(
      previous => {
        const current = localStorage.getItem('picolo_active_conversation');
        return Boolean(current && current !== previous);
      },
      previousConversationId,
      { timeout: 15000 },
    );
    const newConversationId = await page.evaluate(() => localStorage.getItem('picolo_active_conversation'));
    assert.ok(newConversationId && newConversationId !== previousConversationId);
    await page.locator('#transcript .message:not(.user)').first().waitFor({ timeout: 15000 });
    assert.match(await page.locator('#transcript .message:not(.user)').first().innerText(), /how can i help/i);
    await page.locator('#chatInput').waitFor({ state: 'visible' });
    record('new_chat_started', {
      previousConversationId,
      newConversationId,
      signedInIdentityPreserved: true,
      freshGreeting: true,
    });

    assert.deepEqual(errors, [], `Unexpected browser errors: ${errors.join('; ')}`);
    record('journey_passed', { unexpectedBrowserErrors: errors });
  } catch (error) {
    failure = error;
    record('journey_failed', { error: String(error.stack || error), unexpectedBrowserErrors: errors });
  } finally {
    await browser.close();
  }

  const finishedAt = new Date();
  const report = {
    title: 'Picolo AI live customer journey',
    started_at: startedAt.toISOString(),
    finished_at: finishedAt.toISOString(),
    result: failure ? 'failed' : 'passed',
    live_mode: true,
    account_email: email,
    checkout_order_id: orderId,
    support_conversation_id: conversationId,
    steps,
    browser_errors: errors,
  };
  const jsonPath = path.join(reportDir, `live_customer_journey_${stamp}.json`);
  const mdPath = path.join(reportDir, `live_customer_journey_${stamp}.md`);
  fs.writeFileSync(jsonPath, `${safeJson(report)}\n`, 'utf8');
  const markdown = [
    '# Picolo AI live customer journey',
    '',
    `- Result: **${report.result.toUpperCase()}**`,
    `- Started: ${report.started_at}`,
    `- Finished: ${report.finished_at}`,
    `- Mode: live model`,
    `- Account: ${email}`,
    `- New checkout order: #${orderId}`,
    `- Support conversation: ${conversationId}`,
    '',
    '## Actions and conversation',
    '',
    ...steps.map(step => {
      if (step.name === 'customer_query') return `### Customer: ${step.query}`;
      if (step.name === 'assistant_reply') return `**Picolo:** ${step.reply}${step.action ? `\n\n**Action:** ${step.action}` : ''}`;
      return `- **${step.name}** â€” ${JSON.stringify(Object.fromEntries(Object.entries(step).filter(([key]) => !['at', 'name'].includes(key))))}`;
    }),
    '',
    '## Browser errors',
    '',
    errors.length ? errors.map(error => `- ${error}`).join('\n') : '- None',
    '',
  ].join('\n');
  fs.writeFileSync(mdPath, markdown, 'utf8');
  console.log(JSON.stringify({ result: report.result, jsonPath, mdPath, account: email, orderId, conversationId, turns: steps.filter(s => s.name === 'customer_query').length }, null, 2));
  if (failure) throw failure;
})().catch(error => {
  console.error(error.stack || error);
  process.exitCode = 1;
});
