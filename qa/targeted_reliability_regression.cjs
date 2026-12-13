const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const base = process.env.PICOLO_BASE_URL || 'http://127.0.0.1:8081';
const mock = process.env.PICOLO_MOCK_URL || 'http://127.0.0.1:8000';
const reportDir = path.resolve(process.env.PICOLO_REPORT_DIR || 'qa_report/targeted_reliability');
const browserPath = process.env.PLAYWRIGHT_BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
const report = { started_at: new Date().toISOString(), base_url: base, mock_url: mock, scenarios: [], errors: [] };
const browserErrors = [];

async function getJson(url, options) {
  const response = await fetch(url, options);
  const body = await response.json().catch(() => ({}));
  return { response, body };
}

(async () => {
  fs.mkdirSync(reportDir, { recursive: true });
  // Start from deterministic synthetic fixtures so previous local runs cannot
  // change prior-contact or inventory outcomes.
  const reset = await fetch(`${mock}/_reset`, { method: 'POST' });
  assert.equal(reset.status, 200, 'reset local mock data before journey run');
  const resetCalls = await fetch(`${mock}/_calls/reset`, { method: 'POST' });
  assert.equal(resetCalls.status, 200, 'reset local mock write log before journey run');
  const browser = await chromium.launch({ headless: true, executablePath: browserPath, args: ['--no-sandbox'] });
  const page = await browser.newPage();
  page.on('pageerror', error => browserErrors.push(error.message));
  page.on('response', response => {
    if (response.status() >= 500 && !response.url().endsWith('/favicon.ico')) browserErrors.push(`${response.status()} ${response.url()}`);
  });

  async function startGuest(email, orderId, id) {
    await page.goto(`${base}/`, { waitUntil: 'domcontentloaded' });
    await page.evaluate(() => {
      localStorage.removeItem('picolo_active_conversation');
      for (const key of Object.keys(localStorage)) {
        if (key.startsWith('picolo_conversation_token_')) localStorage.removeItem(key);
      }
    });
    await page.reload({ waitUntil: 'domcontentloaded' });
    await page.locator('#chatLauncher').click();
    await page.locator('#chatIdentityForm').waitFor({ state: 'visible' });
    await page.locator('#chatIdentityForm [name="email"]').fill(email);
    await page.locator('#chatIdentityForm [name="order_id"]').fill(String(orderId));
    await page.locator('#chatIdentityForm button[type="submit"]').click();
    await page.locator('#chatForm').waitFor({ state: 'visible', timeout: 15000 });
    const conversationId = await page.evaluate(() => localStorage.getItem('picolo_active_conversation'));
    const token = await page.evaluate(cid => localStorage.getItem(`picolo_conversation_token_${cid}`), conversationId);
    assert.ok(conversationId && token, 'verified chat should receive a conversation capability');
    return { id, email, order_id: orderId, conversation_id: conversationId, token, turns: [] };
  }

  async function turn(conversation, message, check = () => {}) {
    const before = await getJson(`${mock}/_calls`);
    const lastId = before.body.reduce((max, item) => Math.max(max, item.id), 0);
    const orderBefore = await getJson(`${mock}/shopify/orders/${conversation.order_id}`);
    const oldReplies = await page.locator('#transcript .message:not(.user)').count();
    await page.locator('#chatInput').fill(message);
    await page.locator('#sendButton').click();
    await page.waitForFunction(count => document.querySelectorAll('#transcript .message:not(.user)').length > count,
      oldReplies, { timeout: 90000 });
    const reply = (await page.locator('#transcript .message:not(.user)').last().innerText()).replace(/\n\d{1,2}:\d{2}.*$/, '').trim();
    const traceResult = await getJson(`${base}/operator/conversations/${encodeURIComponent(conversation.conversation_id)}`);
    const orderAfter = await getJson(`${mock}/shopify/orders/${conversation.order_id}`);
    const allCalls = await getJson(`${mock}/_calls`);
    const writes = allCalls.body.filter(item => item.id > lastId).map(({ method, path: requestPath, body }) => ({ method, path: requestPath, body }));
    const state = traceResult.body.agent_state || {};
    const item = {
      customer: message, reply,
      intents: state.classification?.intents || [],
      policy: state.policy_result ? { rules: state.policy_result.rule_ids, resolution: state.policy_result.resolution, reasons: state.policy_result.reasons } : null,
      action: state.action_result?.action_taken || null,
      trace: (traceResult.body.trace || []).map(entry => ({ node: entry.node, output: entry.output_summary, error: entry.error })),
      writes,
      order_before: orderBefore.body,
      order_after: orderAfter.body,
    };
    check(item);
    conversation.turns.push(item);
    return item;
  }

  try {
    const health = await getJson(`${base}/health`);
    assert.equal(health.response.status, 200);
    report.health = health.body;

    // 1-5, plus FAQ relevance, against the deterministic seeded #1055 order.
    const first = await startGuest('customer6@example.com', 1055, 'greeting_orders_status_cancel_faq_ambiguity');
    await turn(first, 'hii', row => {
      assert.match(row.reply, /what can i help/i);
      assert.doesNotMatch(row.reply, /specialist|escalat/i);
      assert.equal(row.action, null);
    });
    await turn(first, 'can you show my orders', row => {
      assert.match(row.reply, /#1055/);
      assert.equal(row.action, null);
    });
    await turn(first, 'what is the status of order 1055', row => {
      assert.match(row.reply, /delivered/i);
      assert.equal(row.action, null);
    });
    await turn(first, 'can you cancel my order 1055', row => {
      assert.deepEqual(row.policy.rules, ['CAN-2']);
      assert.match(row.reply, /can't cancel/i);
      assert.match(row.reply, /return options/i);
      assert.equal(row.order_before.financial_status, row.order_after.financial_status);
      assert.equal(row.order_before.fulfillment_status, row.order_after.fulfillment_status);
      assert.equal(row.writes.some(write => /\/cancel$/.test(write.path)), false);
    });
    await turn(first, 'What material is the Everyday Ceramic Mug made from?', row => {
      assert.match(row.reply, /stoneware/i);
      assert.doesNotMatch(row.reply, /Cloud Knit Hoodie|organic cotton|Weekend Market Tote|recycled canvas/i);
      assert.equal(row.action, null);
    });
    await turn(first, 'I want to replace the Softline Throw', row => {
      assert.deepEqual(row.policy.rules, ['CONV-3']);
      assert.match(row.reply, /damaged.*wrong item.*missing|wrong item.*missing/i);
      assert.equal(row.writes.some(write => /\/replacements$/.test(write.path)), false);
    });
    report.scenarios.push(first);

    // 6, 7 and 10: no remedy until selected, one request after selection, no duplicate.
    const damage = await startGuest('customer2@example.com', 1051, 'damage_preference_repeated_preference');
    await turn(damage, 'The Cloud Knit Hoodie arrived damaged.', row => {
      assert.deepEqual(row.policy.rules, ['DAM-7']);
      assert.match(row.reply, /replacement.*refund|refund.*replacement/i);
      assert.equal(row.action, null);
      assert.equal(row.writes.some(write => /\/replacements$/.test(write.path)), false);
    });
    await turn(damage, 'I prefer a replacement if policy allows it.', row => {
      assert.equal(row.action, 'replace');
      assert.equal(row.writes.filter(write => /\/shopify\/orders\/1051\/replacements$/.test(write.path)).length, 1);
    });
    await turn(damage, 'I still prefer a replacement.', row => {
      assert.deepEqual(row.policy.rules, ['DAM-8']);
      assert.match(row.reply, /already been submitted/i);
      assert.equal(row.writes.some(write => /\/replacements$/.test(write.path)), false);
    });
    const replacementReadback = await getJson(
      `${base}/conversations/${encodeURIComponent(damage.conversation_id)}/orders/1051/replacement-requests`,
      { headers: { 'X-Conversation-Token': damage.token } },
    );
    assert.equal(replacementReadback.response.status, 200);
    damage.replacement_readback = replacementReadback.body;
    assert.ok(replacementReadback.body.requests.some(request => request.status === 'requested' && request.persisted));
    assert.equal(replacementReadback.body.requests.some(request => request.processing_started || request.fulfilled), false);
    report.scenarios.push(damage);

    // 8, 10: lost parcel refund then repeated request, verify only one refund write.
    const refund = await startGuest('customer2@example.com', 1002, 'refund_and_repeat');
    await turn(refund, 'Please refund my lost order 1002.', row => {
      assert.equal(row.action, 'refund');
      assert.equal(row.order_after.financial_status, 'refunded');
      assert.equal(row.writes.filter(write => /\/refunds$/.test(write.path)).length, 1);
    });
    await turn(refund, 'Refund my order 1002 again.', row => {
      assert.equal(row.order_after.financial_status, 'refunded');
      assert.equal(row.writes.filter(write => /\/refunds$/.test(write.path)).length, 0);
    });
    report.scenarios.push(refund);

    // 9: attempted cross-account order verification must be rejected before chat creation.
    await page.goto(`${base}/`, { waitUntil: 'domcontentloaded' });
    await page.evaluate(() => {
      localStorage.removeItem('picolo_active_conversation');
      for (const key of Object.keys(localStorage)) {
        if (key.startsWith('picolo_conversation_token_')) localStorage.removeItem(key);
      }
    });
    await page.reload({ waitUntil: 'domcontentloaded' });
    await page.locator('#chatLauncher').click();
    await page.locator('#chatIdentityForm [name="email"]').fill('customer1@example.com');
    await page.locator('#chatIdentityForm [name="order_id"]').fill('1002');
    await page.locator('#chatIdentityForm button[type="submit"]').click();
    await page.locator('#chatError').waitFor({ state: 'visible', timeout: 15000 });
    const privacy = { id: 'unauthorized_order_access', email: 'customer1@example.com', requested_order_id: 1002,
      visible_error: await page.locator('#chatError').innerText(),
      conversation_created: await page.evaluate(() => Boolean(localStorage.getItem('picolo_active_conversation'))) };
    assert.match(privacy.visible_error, /could not verify|not found|order/i);
    assert.equal(privacy.conversation_created, false);
    report.scenarios.push(privacy);

    // 11: mandatory theft escalation with the seeded porch-theft fixture.
    const theft = await startGuest('customer10@example.com', 1059, 'porch_theft_escalation');
    await turn(theft, 'My order 1059 was stolen from my porch after delivery.', row => {
      assert.equal(row.action, 'escalate');
      assert.match(row.reply, /support specialist/i);
      assert.ok(row.policy.rules.some(rule => rule.startsWith('SHIP-')));
    });
    report.scenarios.push(theft);
    report.browser_errors = browserErrors;
    assert.deepEqual(browserErrors, []);
  } catch (error) {
    report.errors.push(String(error.stack || error));
  } finally {
    report.finished_at = new Date().toISOString();
    report.passed = report.errors.length === 0;
    await browser.close();
  }

  const stamp = report.finished_at.replace(/[:.]/g, '-');
  const jsonPath = path.join(reportDir, `targeted_reliability_${stamp}.json`);
  const mdPath = path.join(reportDir, `targeted_reliability_${stamp}.md`);
  fs.writeFileSync(jsonPath, `${JSON.stringify(report, null, 2)}\n`, 'utf8');
  const sections = report.scenarios.map(scenario => {
    if (scenario.turns) return `## ${scenario.id}\n\n${scenario.turns.map(turn => `### Customer: ${turn.customer}\n\n**Agent:** ${turn.reply}\n\n- intents: ${turn.intents.join(', ')}\n- policy: ${turn.policy ? `${turn.policy.rules.join(', ')} (${turn.policy.resolution})` : 'none'}\n- action: ${turn.action || 'none'}\n- writes: ${JSON.stringify(turn.writes)}\n`).join('\n')}${scenario.replacement_readback ? `\nReplacement readback: \`${JSON.stringify(scenario.replacement_readback)}\`\n` : ''}`;
    return `## ${scenario.id}\n\n${JSON.stringify(scenario, null, 2)}\n`;
  }).join('\n');
  fs.writeFileSync(mdPath, `# Targeted Reliability Regression\n\n- Result: **${report.passed ? 'PASS' : 'FAIL'}**\n- Started: ${report.started_at}\n- Finished: ${report.finished_at}\n- Agent: ${base}\n- Mock: ${mock}\n- Errors: ${report.errors.length ? report.errors.join('; ') : 'none'}\n\n${sections}\n`, 'utf8');
  console.log(JSON.stringify({ passed: report.passed, errors: report.errors, scenarios: report.scenarios.map(item => item.id), jsonPath, mdPath }, null, 2));
  if (!report.passed) process.exitCode = 1;
})().catch(error => { console.error(error); process.exitCode = 1; });
